"""Fixed sector taxonomy plus a keyword classifier used when no API key is set."""
import re

SECTORS = {
    "Fintech": r"fintech|payment|lending|loan|credit|neobank|insurtech|insurance|wealth|invest(ing|ment) app|upi|nbfc|stock|trading|crypto|web3|blockchain|bank",
    "AI & Deeptech": r"\bai\b|artificial intelligence|machine learning|\bllm|genai|generative|deep ?tech|robotic|semiconductor|chip|quantum|computer vision|drone|autonomous|space ?tech|satellite",
    "SaaS & Enterprise Tech": r"saas|b2b software|enterprise|crm|erp|workflow|cybersecurity|security platform|devops|developer|cloud|api|hr ?tech|martech|sales platform|analytics platform",
    "D2C & Consumer Brands": r"d2c|direct-to-consumer|brand|apparel|fashion|beauty|skincare|cosmetic|personal care|jewel|footwear|snack|beverage|food brand|nutrition|pet ?care|petfood",
    "E-commerce & Quick Commerce": r"e-?commerce|marketplace|quick commerce|q-?commerce|social commerce|reseller|online store|retail tech",
    "Healthtech & Biotech": r"health|medical|medtech|hospital|clinic|diagnostic|pharma|biotech|genomic|wellness|mental health|fitness|telemedicine|elder ?care",
    "Edtech": r"edtech|education|learning|upskill|school|student|tutor|exam|test prep|course",
    "Climate & Cleantech": r"climate|clean ?tech|solar|renewable|\bev\b|electric vehicle|battery|charging|carbon|sustainab|recycl|waste|green hydrogen|energy",
    "Mobility & Automotive": r"mobility|automotive|vehicle|ride|fleet|two-wheeler|car |bike|transport",
    "Logistics & Supply Chain": r"logistic|supply chain|warehous|freight|shipping|delivery|last-mile|trucking|cold chain",
    "Agritech & Foodtech": r"agri|farm|crop|dairy|fisher|food ?tech|cloud kitchen|restaurant|grocery|fresh produce",
    "Media, Gaming & Content": r"gaming|game|esports|media|content|creator|ott|streaming|music|entertainment|social media|community app|trivia|puzzle|dating",
    "Real Estate & Proptech": r"real estate|proptech|property|housing|rental|co-?living|co-?working|construction|interior|home decor",
    "Manufacturing & Industrial": r"manufactur|industrial|factory|defen[cs]e|aerospace|electronics|hardware|textile|chemical|packaging|machinery",
    "Travel & Hospitality": r"travel|hospitality|hotel|tourism|booking|trip",
    "HR & Workforce": r"recruit|hiring|staffing|talent|payroll|gig work|blue-collar|jobs platform",
    "Other": r"$^",
}

ROUNDS = [
    "Angel", "Pre-Seed", "Seed", "Pre-Series A", "Series A", "Pre-Series B", "Series B", "Pre-Series C", "Series C",
    "Series D", "Series E+", "Pre-IPO", "Bridge", "Debt", "Grant", "Strategic", "Undisclosed",
]

_COMPILED = {k: re.compile(r"\b(?:" + v + ")", re.I) for k, v in SECTORS.items()}


def classify(text):
    """Pick the sector whose keywords appear most often in `text`."""
    scores = {k: len(rx.findall(text)) for k, rx in _COMPILED.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] else "Other"


# Round mentions, most specific first. Each pattern is tried on a sentence and its span is
# blanked out once matched, so "pre-Series A" never also counts as "Series A".
_ROUND_PATTERNS = [
    ("Pre-IPO", r"pre[- ]?ipo"),
    ("Seed", r"\bseries seed\b"),
    ("Pre-Seed", r"pre[- ]?seed"),
    ("Pre-Series", r"pre[- ]series[- ]?(?P<l>[a-c])\b"),
    ("Series", r"series[- ](?P<l>[a-j])(?:\d|\+|\b)"),
    ("Bridge", r"\bbridge (?:round|funding|financing|investment|capital)"),
    ("Grant", r"\bgrants? (?:funding|of|from|under|worth|support|money)|\b(?:received|receives|secured|secures|awarded|wins|won|bags|gets|got) (?:a |an |the )?(?:[\w-]+ ){0,3}grants?\b|"
              r"grant[- ]in[- ]aid|seed fund scheme|non-dilutive (?:funding|capital|grant)|\bbig grant\b"),
    ("Seed", r"\bseed(?:[- ]stage|[- ]plus|\+)?[- ](?:round|funding|investment|capital|financing|extension|cheque|check|raise)"
             r"|\bseed round\b|\b(?:in|its|a|the|maiden|first|fresh) seed\b(?! (?:fund\b|investors?\b|stage investors?))"),
    ("Angel", r"\bangel (?:round|funding|investment round|financing)"),
    ("Debt", r"venture debt|debt (?:round|funding|financing|capital|facility|investment)|\bin debt\b|"
             r"non[- ]convertible debentures?|\bncds?\b|term loan|credit (?:line|facility)|working capital (?:loan|facility)"),
    ("Strategic", r"strategic (?:round|investment|funding|financing)"),
]
_ROUND_RX = [(lab, re.compile(rx, re.I)) for lab, rx in _ROUND_PATTERNS]
# sentence talks about an older or a future round, not the one being announced
_PAST_RX = re.compile(
    r"\b(?:earlier|previously|prior|had raised|had secured|last (?:year|month|raised)|so far|to date|till date|in total|"
    r"total funding|cumulative|in (?:its|a) previous|its last|preceding|follows? (?:its|a|the)|following (?:its|a|the)|"
    r"after (?:its|a|the) .{0,40}round|back in|\b20(?:1\d|2[0-5])\b|follows? [\w’']+['’]s)|"
    r"^(?:in|earlier in|back in) (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|"
    r"\b(?:plans? to|planning to|looking to|aims? to|will|would|intends? to|expects? to) (?:raise|close|launch)|"
    r"\bnext (?:round|fundraise)", re.I)
_CURRENT_RX = re.compile(r"\b(?:latest|current|this|ongoing|fresh|new) (?:round|funding|tranche)|\b(?:has|have) (?:raised|secured|bagged|closed)", re.I)
_MIXED_RX = re.compile(r"\b(?:equity|also|alongside|along with|in addition|additionally|separately|apart from)\b", re.I)
_RAISE_RX = re.compile(r"\b(?:rais|secur|bag|clos|receiv|mop|garner|nett?|pick|land|announc|get|got|led by|participat)", re.I)
_SENT_RX = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9“\"‘'(])")
EQUITY = {"Angel", "Pre-Seed", "Seed", "Pre-IPO"} | {r for r in ROUNDS if "Series" in r}


def _mentions(text):
    """Round labels mentioned in one sentence, in order."""
    out = []
    for lab, rx in _ROUND_RX:
        for m in rx.finditer(text):
            if lab in ("Series", "Pre-Series"):
                letter = m.group("l").upper()
                lab_ = (f"Series {letter}" if letter in "ABCD" else "Series E+") if lab == "Series" else f"Pre-Series {letter}"
            else:
                lab_ = lab
            out.append((m.start(), lab_))
        text = rx.sub(lambda m: " " * len(m.group(0)), text)
    return [lab for _, lab in sorted(out)]


_SELF_RX = re.compile(r"\b(?:the|this|its) (?:company|startup|firm|round|funding|platform|brand|business|investment|capital|tranche)\b|^(?:it|the round)\b", re.I)


def classify_round(title="", description="", body="", deal_text="", company=""):
    """Read the whole article and decide which round is being announced.

    Every sentence that names a round casts a vote. Votes count more in the headline, the summary,
    the sentence announcing the raise and the opening paragraphs, and are dropped for sentences
    about earlier or planned rounds ("had raised a seed round in 2024", "plans to raise a Series B").
    Mixed equity+debt raises resolve to the equity round.
    """
    scores, first_seen = {}, {}
    order = 0

    key = (company or "").split()[0].lower() if company else ""

    def vote(text, weight, check_tense=True, check_subject=False):
        nonlocal order
        labs = _mentions(text)
        if not labs:
            return
        if check_tense and _PAST_RX.search(text) and not _CURRENT_RX.search(text):
            weight *= 0.1
        # context paragraphs about other companies' rounds ("In Feb, C2i raised a Series A...")
        if check_subject and key and key not in text.lower() and not _SELF_RX.search(text) and _RAISE_RX.search(text):
            weight *= 0.2
        for lab in dict.fromkeys(labs):
            w = weight
            if lab == "Debt" and _MIXED_RX.search(text):  # "...in equity and $2M in venture debt", "also raised venture debt"
                w *= 0.1
            scores[lab] = scores.get(lab, 0) + w
            first_seen.setdefault(lab, order)
            order += 1

    vote(title, 6, check_tense=False)
    vote(deal_text, 4)
    vote(description, 3)
    sentences = [s for s in _SENT_RX.split(body or "") if s.strip()]
    for i, s in enumerate(sentences[:60]):
        w = 2.5 if i < 3 else 1.5 if i < 8 else 0.7
        if _RAISE_RX.search(s):
            w *= 1.5
        vote(s, w, check_subject=True)
    if not scores:
        return "Undisclosed"
    best = max(scores, key=lambda k: (scores[k], -first_seen[k]))
    if best in ("Debt", "Grant", "Strategic"):
        equity = [k for k in scores if k in EQUITY]
        if equity:
            alt = max(equity, key=lambda k: (scores[k], -first_seen[k]))
            if scores[alt] >= 0.5 * scores[best]:
                best = alt
    if best == "Bridge":  # "bridge round ahead of its Series B" is still a bridge
        return "Bridge"
    return best if scores[best] >= 1 else "Undisclosed"


def normalize_round(text):
    """Round named in a short phrase (a headline fragment); see classify_round for whole articles."""
    labs = _mentions(text or "")
    if not labs:
        return "Undisclosed"
    for lab in labs:
        if lab in EQUITY or lab == "Bridge":
            return lab
    return labs[0]
