"""Crawl, extract, dedupe and publish the funding dataset.

    python -m scraper.run --days 90     # first run / backfill
    python -m scraper.run               # weekly incremental (since last run, 7-day overlap)
"""
import argparse
import hashlib
import json
import logging
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import insights
from .article import parse_article
from .extract import make_extractor
from .http import PoliteClient
from .sitemaps import parse_dt
from .sources import VieStories, YourStory

log = logging.getLogger("tracker")
DATA = Path(__file__).resolve().parent.parent / "docs" / "data"
IST = timezone(timedelta(hours=5, minutes=30))


def load(name, default):
    p = DATA / name
    return json.loads(p.read_text()) if p.exists() else default


def save(name, obj):
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / name).write_text(json.dumps(obj, indent=1, ensure_ascii=False, default=str) + "\n")


def norm_company(name):
    name = re.sub(r"\(.*?\)", "", name.lower())
    name = re.sub(r"\b(pvt|private|ltd|limited|inc|technologies|technology|labs|india|\.com|\.ai)\b", "", name)
    return re.sub(r"[^a-z0-9]", "", name)


def iso_week(date_str):
    y, w, _ = datetime.fromisoformat(date_str).isocalendar()
    return f"{y}-W{w:02d}"


def fetch_cached(client, url, cache_dir):
    """GET an article, reusing a local copy when --cache-dir is set (lets re-extraction skip refetching)."""
    if not cache_dir:
        return client.get(url)
    path = Path(cache_dir) / (hashlib.sha1(url.encode()).hexdigest() + ".html")
    if path.exists():
        return path.read_text()
    html = client.get(url)
    if html:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html)
    return html


def crawl_source(source, start, end, processed, max_pages, cache_dir=None):
    """Discover candidates and fetch+parse the ones not processed before."""
    cands = source.discover(start, end, max_pages=max_pages)
    log.info("%s: %d candidate URLs via %s", source.name, len(cands), dict(source.channels))
    arts = []
    for url, meta in sorted(cands.items()):
        if url in processed:
            continue
        html = fetch_cached(source.client, url, cache_dir)
        if not html:
            arts.append({"url": url, "error": "fetch_failed", "lastmod": meta["lastmod"]})
            continue
        art = parse_article(html, url)
        art["title"] = art["title"] or meta["title"] or ""
        published = parse_dt(art["published"]) or meta["lastmod"]
        art["published"] = published.isoformat() if published else None
        arts.append(art)
    return arts


def build_deal(art, x, site):
    date = parse_dt(art["published"]).astimezone(IST).date().isoformat()
    return {
        "id": hashlib.sha1(f"{norm_company(x['company'])}|{x['round']}|{date[:7]}".encode()).hexdigest()[:12],
        "date": date,
        "company": x["company"].strip(),
        "company_brief": x.get("company_brief", "").strip(),
        "sector": x["sector"],
        "sub_sector": x.get("sub_sector", ""),
        "round": x["round"],
        "amount_text": x.get("amount_text") or "Undisclosed",
        "amount_usd_mn": x.get("amount_usd_mn"),
        "amount_inr_cr": x.get("amount_inr_cr"),
        "lead_investors": x.get("lead_investors") or [],
        "investors": x.get("investors") or [],
        "city": x.get("city", ""),
        "use_of_funds": x.get("use_of_funds", ""),
        "headline": art["title"],
        "sources": [{"site": site, "url": art["url"]}],
        "extraction": x.get("extraction", ""),
    }


def merge(deals, new):
    """Same company + same round within 45 days = same deal reported twice."""
    key = norm_company(new["company"])
    nd = datetime.fromisoformat(new["date"])
    for d in deals:
        if norm_company(d["company"]) != key:
            continue
        same_round = d["round"] == new["round"] or "Undisclosed" in (d["round"], new["round"])
        if same_round and abs((datetime.fromisoformat(d["date"]) - nd).days) <= 45:
            for s in new["sources"]:
                if s["url"] not in {x["url"] for x in d["sources"]}:
                    d["sources"].append(s)
            for k, v in new.items():
                if k not in ("sources", "id", "date") and v and (not d.get(k) or d.get(k) in ("Undisclosed", "Other")):
                    d[k] = v
            d["date"] = min(d["date"], new["date"])
            return False
    deals.append(new)
    return True


MAX_LOOKBACK_DAYS = 366


def parse_range(from_date, to_date, now):
    """Validate a custom YYYY-MM-DD range: within the last year, from <= to."""
    today = now.astimezone(IST).date()
    try:
        lo = datetime.fromisoformat(from_date).date() if from_date else today - timedelta(days=7)
        hi = datetime.fromisoformat(to_date).date() if to_date else today
    except ValueError:
        raise SystemExit("dates must be YYYY-MM-DD")
    hi = min(hi, today)
    if lo > hi:
        raise SystemExit(f"from date {lo} is after to date {hi}")
    if (today - lo).days > MAX_LOOKBACK_DAYS:
        raise SystemExit(f"from date {lo} is more than a year ago; the limit is {today - timedelta(days=MAX_LOOKBACK_DAYS)}")
    start = datetime.combine(lo, datetime.min.time(), IST).astimezone(timezone.utc)
    end = datetime.combine(hi, datetime.max.time(), IST).astimezone(timezone.utc)
    return start, min(end, now)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, help="look back N days (default: since last run, or 90 on first run)")
    ap.add_argument("--from-date", help="custom range start, YYYY-MM-DD (within the last year)")
    ap.add_argument("--to-date", help="custom range end, YYYY-MM-DD (default: today)")
    ap.add_argument("--max-pages", type=int, default=150, help="max listing pages per source")
    ap.add_argument("--sources", default="viestories,yourstory")
    ap.add_argument("--reprocess", action="store_true", help="ignore the processed-URL cache")
    ap.add_argument("--refresh-insights", action="store_true")
    ap.add_argument("--cache-dir", help="keep fetched article HTML here and reuse it on later runs")
    ap.add_argument("--workers", type=int, default=8, help="parallel AI extraction calls")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    state = load("state.json", {})
    deals = load("deals.json", [])
    sectors = load("sectors.json", {})
    coverage = load("coverage.json", {"weeks": {}, "runs": []})
    processed = load("processed.json", {})

    now = datetime.now(timezone.utc)
    end = now
    if args.from_date or args.to_date:
        start, end = parse_range(args.from_date, args.to_date, now)
    elif args.days:
        if not 1 <= args.days <= MAX_LOOKBACK_DAYS:
            raise SystemExit(f"--days must be between 1 and {MAX_LOOKBACK_DAYS}")
        start = end - timedelta(days=args.days)
    elif state.get("last_run_end"):
        start = datetime.fromisoformat(state["last_run_end"]) - timedelta(days=7)
    else:
        start = end - timedelta(days=90)
    log.info("window %s -> %s", start.date(), end.date())
    lo, hi = start.astimezone(IST).date().isoformat(), end.astimezone(IST).date().isoformat()
    skip = processed
    if args.reprocess:
        # rebuild the window from scratch so re-extracted fields replace the old ones
        deals = [d for d in deals if not lo <= d["date"] <= hi]
        coverage["weeks"] = {w: v for w, v in coverage["weeks"].items() if not iso_week(lo) <= w <= iso_week(hi)}
        skip = {}

    classes = {"viestories": VieStories, "yourstory": YourStory}
    sources = [classes[s](PoliteClient()) for s in args.sources.split(",")]
    with ThreadPoolExecutor(len(sources)) as pool:  # one polite crawler per host, in parallel
        results = list(pool.map(lambda s: crawl_source(s, start, end, skip, args.max_pages, args.cache_dir), sources))

    extract = make_extractor()
    run_stats = {"started": now.isoformat(), "window": [start.date().isoformat(), end.date().isoformat()],
                 "extraction": "ai" if extract.llm else "rules", "sources": {}}
    weeks = coverage["weeks"]
    added = 0
    for source, arts in zip(sources, results):
        st = defaultdict(int, candidates=len(source.candidates), new_urls=len(arts))
        st["channels"] = dict(source.channels)
        in_window = []
        for a in arts:
            if a.get("error"):
                st["fetch_failed"] += 1
                continue
            pub = parse_dt(a["published"])
            if not pub or not (start <= pub <= end):
                st["outside_window"] += 1
                continue
            in_window.append(a)
        with ThreadPoolExecutor(args.workers if extract.llm else 1) as pool:
            extracted = list(pool.map(extract, in_window))
        for a, x in zip(in_window, extracted):
            week = iso_week(parse_dt(a["published"]).astimezone(IST).date().isoformat())
            wk = weeks.setdefault(week, {}).setdefault(source.name, {"articles": 0, "deals": 0, "rejected": 0})
            wk["articles"] += 1
            if not x or not x.get("company"):
                reason = "unparsed"
            elif not x["is_funding_round"]:
                reason = "not_a_funding_round"
            elif not x["is_indian_company"]:
                reason = "not_indian"
            else:
                reason = None
            if reason:
                st[reason] += 1
                wk["rejected"] += 1
                processed[a["url"]] = reason
                continue
            wk["deals"] += 1
            st["deals"] += 1
            processed[a["url"]] = "deal"
            if merge(deals, build_deal(a, x, source.name)):
                added += 1
        st["http"] = source.client.stats
        run_stats["sources"][source.name] = dict(st)
        log.info("%s: %s", source.name, dict(st))

    deals.sort(key=lambda d: (d["date"], d["company"]), reverse=True)
    sectors = insights.refresh(sectors, deals, extract.llm, force=args.refresh_insights)
    fields = ["company_brief", "sub_sector", "amount_usd_mn", "lead_investors", "investors", "city", "use_of_funds"]
    window_deals = [d for d in deals if lo <= d["date"] <= hi]
    run_stats["fill_rates"] = {f: round(sum(1 for d in window_deals if d.get(f)) / max(len(window_deals), 1), 3) for f in fields}
    run_stats["fill_rates"]["round_known"] = round(sum(1 for d in window_deals if d["round"] != "Undisclosed") / max(len(window_deals), 1), 3)
    run_stats["fill_rates"]["sector_known"] = round(sum(1 for d in window_deals if d["sector"] != "Other") / max(len(window_deals), 1), 3)
    run_stats["new_deals"] = added
    run_stats["total_deals"] = len(deals)
    coverage["runs"] = (coverage["runs"] + [run_stats])[-60:]
    coverage["weeks"] = dict(sorted(weeks.items(), reverse=True))

    save("deals.json", deals)
    save("sectors.json", sectors)
    save("coverage.json", coverage)
    save("processed.json", processed)
    # a past custom range must not move the weekly cursor backwards
    last = max(state.get("last_run_end", ""), end.isoformat()) if end >= now - timedelta(days=1) else state.get("last_run_end", now.isoformat())
    save("state.json", {"last_run_end": last, "updated": now.isoformat()})
    log.info("done: %d new deals, %d total", added, len(deals))


if __name__ == "__main__":
    main()
