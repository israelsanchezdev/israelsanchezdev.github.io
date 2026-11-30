import feedparser
import requests
import html
import json
import re
import os
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

FEEDS = [
    {"url": "https://www.theverge.com/ai-artificial-intelligence/rss/index.xml", "source": "The Verge"},
    {"url": "https://venturebeat.com/category/ai/feed/",                          "source": "VentureBeat"},
    {"url": "https://www.wired.com/feed/tag/ai/latest/rss",                       "source": "Wired"},
    {"url": "https://www.technologyreview.com/topic/artificial-intelligence/feed/","source": "MIT Tech Review"},
    {"url": "https://techcrunch.com/category/artificial-intelligence/feed/",       "source": "TechCrunch"},
    {"url": "https://feeds.arstechnica.com/arstechnica/technology-lab",            "source": "Ars Technica"},
    {"url": "https://www.cisa.gov/news-events/cybersecurity-advisories/feed",      "source": "CISA"},
    {"url": "https://krebsonsecurity.com/feed/",                                   "source": "Krebs on Security"},
    {"url": "https://www.darkreading.com/rss.xml",                                 "source": "Dark Reading"},
    {"url": "https://isc.sans.edu/rssfeed_full.xml",                               "source": "SANS ISC"},
    {"url": "https://www.bellingcat.com/feed/",                                    "source": "Bellingcat"},
    {"url": "https://cyberscoop.com/feed/",                                        "source": "CyberScoop"},
    {"url": "https://partnershiponai.org/feed/",                                   "source": "Partnership on AI"},
    {"url": "https://incidentdatabase.ai/rss.xml",                                 "source": "AI Incident DB"},
]

# A trailing * means "this word and anything that continues it" (hack* -> hacker, hacking).
# Everything else must match as a whole word, so "ai" no longer matches "said" or "email".
AI_TERMS = [
    "ai", "a.i.", "artificial intelligence", "machine learning", "llm*", "large language model*",
    "chatgpt", "openai", "anthropic", "deepmind", "gemini", "claude", "gpt*", "llama", "grok",
    "copilot", "deepseek", "generative", "genai", "neural network*", "rlhf", "transformer model*",
    "diffusion model*", "chatbot*", "deepfake*", "deep fake*", "synthetic media",
    "autonomous weapon*", "facial recognition", "ai-generated", "ai-powered", "ai-driven",
    "agentic", "ai agent*", "frontier model*", "foundation model*", "prompt injection*",
]

CRIT_KW  = ["zero-day*", "0-day*", "breach*", "exploited", "actively exploited", "cve-*",
            "jailbreak*", "data leak*", "ransomware", "stole", "stolen", "compromised"]
HIGH_KW  = ["vulnerabilit*", "exploit*", "dangerous", "harmful", "deceptive", "injection*",
            "bypass*", "threat*", "misuse*", "malware", "hack*", "attack*", "scam*", "fraud*"]
MED_KW   = ["regulat*", "legislat*", "ban", "bans", "banned", "investigat*", "warning*",
            "lawsuit*", "sued", "fine", "fined", "executive order*", "compliance", "probe*"]
SEC_KW   = ["jailbreak*", "exploit*", "vulnerabilit*", "cve-*", "attack*", "injection*", "bypass*",
            "hack*", "breach*", "malware", "adversarial", "ransomware", "zero-day*", "0-day*",
            "phishing", "cyber*", "stole", "stolen", "credential*"]
SAF_KW   = ["alignment", "safety", "harmful", "misuse*", "dangerous", "deceptive", "agi",
            "guardrail*", "red team*", "red-team*", "hallucinat*", "deepfake*", "disinformation",
            "misinformation", "child safety", "self-harm", "suicide"]
POL_KW   = ["regulat*", "law", "laws", "lawmaker*", "policy", "policies", "government*", "eu ai act",
            "ftc", "congress", "senate", "executive order*", "legislat*", "ban", "bans", "court*",
            "lawsuit*", "sued", "copyright"]
MODEL_KW = ["release*", "launch*", "unveil*", "announc*", "new model*", "rolls out", "debut*",
            "open-source*", "open source", "open-weight*", "benchmark*"]

COMPANIES = {
    "OpenAI":    ["openai", "chatgpt", "gpt*", "sora", "sam altman"],
    "Anthropic": ["anthropic", "claude", "dario amodei"],
    "Google":    ["google", "deepmind", "gemini", "alphabet"],
    "Meta":      ["meta", "llama", "zuckerberg"],
    "Microsoft": ["microsoft", "copilot", "azure"],
    "xAI":       ["xai", "grok", "elon musk", "musk"],
    "Nvidia":    ["nvidia"],
    "Apple":     ["apple"],
    "Amazon":    ["amazon", "aws"],
    "Mistral":   ["mistral"],
    "DeepSeek":  ["deepseek"],
}

# Official/primary-source outlets weigh more than social posts when ranking.
SOURCE_WEIGHT = {"CISA": 6, "AI Incident DB": 4, "SANS ISC": 3, "Krebs on Security": 3, "Bellingcat": 3}
SEV_ORDER  = ["crit", "high", "med", "low", "info"]
SEV_POINTS = {"crit": 50, "high": 40, "med": 30, "low": 20, "info": 10}

MAX_AGE_DAYS = 3
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; AI-Monitor/1.0; +https://israelsanchezdev.github.io/ai.html)"}

STOPWORDS = set("""a an and are as at be by for from has have how in into is it its of on or that the
their this to was were what when which who why will with after about over new says said say could
would can may more than just not now out up you your our we they them his her he she been being
amid via vs ai""".split())


def term_regex(terms):
    parts = []
    for t in terms:
        if t.endswith("*"):
            parts.append(r"(?<![a-z0-9])" + re.escape(t[:-1]) + r"[a-z0-9-]*")
        else:
            parts.append(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])")
    return re.compile("|".join(parts))


RX_AI, RX_CRIT, RX_HIGH, RX_MED = map(term_regex, (AI_TERMS, CRIT_KW, HIGH_KW, MED_KW))
RX_SEC, RX_SAF, RX_POL, RX_MODEL = map(term_regex, (SEC_KW, SAF_KW, POL_KW, MODEL_KW))
RX_COMPANY = {name: term_regex(aliases) for name, aliases in COMPANIES.items()}


def clean(text):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


def is_ai(title, desc):
    return bool(RX_AI.search((title + " " + desc).lower()))


def classify(title, desc):
    t = (title + " " + desc).lower()
    if RX_SEC.search(t):     cat = "AI Security"
    elif RX_SAF.search(t):   cat = "AI Safety"
    elif RX_POL.search(t):   cat = "AI Policy"
    elif RX_MODEL.search(t): cat = "Model Releases"
    else:                    cat = "Industry"

    # Severity keywords count most in the headline; the summary can only raise it to "med".
    tl = title.lower()
    if RX_CRIT.search(tl):   sev = "crit"
    elif RX_HIGH.search(tl): sev = "high"
    elif RX_CRIT.search(t) or RX_HIGH.search(t) or RX_MED.search(t): sev = "med"
    elif cat in ("AI Security", "AI Safety"): sev = "low"
    else:                    sev = "info"
    return cat, sev


def companies_in(title, desc):
    t = (title + " " + desc).lower()
    return [name for name, rx in RX_COMPANY.items() if rx.search(t)]


def tokens(text):
    words = re.findall(r"[a-z0-9][a-z0-9'-]+", text.lower())
    return {w.strip("'-") for w in words if len(w) > 2 and w not in STOPWORDS}


def same_story(a, b):
    if a["link"] and a["link"] == b["link"]:
        return True
    ta, tb = a["_tok"], b["_tok"]
    shared = len(ta & tb)
    return shared >= 4 and shared / min(len(ta), len(tb)) >= 0.5


def parse_date(entry):
    for attr in ("published", "updated"):
        val = getattr(entry, attr, None)
        if val:
            try:
                d = parsedate_to_datetime(val)
                return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
            except Exception:
                try:
                    return datetime.fromisoformat(val.replace("Z", "+00:00"))
                except Exception:
                    pass
    return None


def fetch_raw():
    raw = []
    for cfg in FEEDS:
        try:
            d = feedparser.parse(cfg["url"], request_headers=HEADERS)
            for entry in d.entries[:30]:
                pub = parse_date(entry)
                raw.append({
                    "title":  clean(entry.get("title", "")),
                    "desc":   clean(entry.get("summary", entry.get("description", "")))[:280],
                    "link":   entry.get("link", ""),
                    "date":   pub.isoformat() if pub else "",
                    "source": cfg["source"],
                })
        except Exception as e:
            print(f"Feed error ({cfg['source']}): {e}")

    try:
        subs = "artificial+MachineLearning+AIethics+OpenAI+singularity+ChatGPT+StableDiffusion"
        r = requests.get(f"https://www.reddit.com/r/{subs}.json?limit=50&sort=new&raw_json=1",
                         headers={"User-Agent": "AI-Monitor/1.0"}, timeout=15)
        if r.status_code == 200:
            for post in r.json().get("data", {}).get("children", []):
                p = post["data"]
                raw.append({
                    "title":  clean(p.get("title", "")),
                    "desc":   clean(p.get("selftext", ""))[:280],
                    "link":   "https://www.reddit.com" + p.get("permalink", ""),
                    "date":   datetime.fromtimestamp(p["created_utc"], tz=timezone.utc).isoformat(),
                    "source": f"Reddit r/{p['subreddit']}",
                })
        else:
            print(f"Reddit returned {r.status_code}")
    except Exception as e:
        print(f"Reddit error: {e}")
    return raw


def process(raw, now):
    items = []
    for it in raw:
        if not it["title"] or not is_ai(it["title"], it["desc"]):
            continue
        if it["date"]:
            age_h = (now - datetime.fromisoformat(it["date"])).total_seconds() / 3600
            if age_h > MAX_AGE_DAYS * 24:
                continue
        else:
            age_h = 24
        cat, sev = classify(it["title"], it["desc"])
        items.append({**it, "cat": cat, "sev": sev, "_age": age_h,
                      "_tok": tokens(it["title"] + " " + it["desc"][:160])})

    # Group coverage of the same story; the most severe, most authoritative copy leads.
    items.sort(key=lambda x: (SEV_ORDER.index(x["sev"]), -SOURCE_WEIGHT.get(x["source"], 0),
                              x["source"].startswith("Reddit")))
    clusters = []
    for it in items:
        for c in clusters:
            if any(same_story(it, m) for m in c):
                c.append(it)
                break
        else:
            clusters.append([it])

    out = []
    for c in clusters:
        lead = c[0]
        sources, seen_src = [], set()
        for m in c:
            if m["source"] not in seen_src:
                seen_src.add(m["source"])
                sources.append({"source": m["source"], "link": m["link"]})
        n = len(sources)
        sev = lead["sev"]
        if n >= 3 and sev != "crit":
            sev = SEV_ORDER[SEV_ORDER.index(sev) - 1]
        newest = min(m["_age"] for m in c)
        dates = [m["date"] for m in c if m["date"]]
        score = (SEV_POINTS[sev] + 8 * (n - 1) + max(SOURCE_WEIGHT.get(s["source"], 0) for s in sources)
                 + max(0.0, 12 * (1 - newest / (MAX_AGE_DAYS * 24)))
                 - (6 if all(s["source"].startswith("Reddit") for s in sources) else 0))
        comps = sorted({co for m in c for co in companies_in(m["title"], m["desc"])})
        out.append({
            "title":     lead["title"],
            "desc":      lead["desc"],
            "link":      lead["link"],
            "date":      max(dates) if dates else "",
            "source":    lead["source"],
            "sources":   sources,
            "cat":       lead["cat"],
            "sev":       sev,
            "score":     round(score, 1),
            "companies": comps,
        })

    out.sort(key=lambda x: -x["score"])
    return out


def company_summary(items):
    summary = []
    for name in COMPANIES:
        hits = [i for i in items if name in i["companies"]]
        if not hits:
            continue
        worst = min(hits, key=lambda i: SEV_ORDER.index(i["sev"]))["sev"]
        summary.append({"name": name, "count": len(hits), "worst": worst,
                        "top": max(hits, key=lambda i: i["score"])["title"]})
    summary.sort(key=lambda s: (SEV_ORDER.index(s["worst"]), -s["count"]))
    return summary


def main():
    now = datetime.now(timezone.utc)
    items = process(fetch_raw(), now)[:120]
    os.makedirs("data", exist_ok=True)
    with open("data/ai-news.json", "w", encoding="utf-8") as f:
        json.dump({"updated": now.isoformat(), "count": len(items),
                   "companies": company_summary(items), "items": items},
                  f, ensure_ascii=False, indent=2)
    print(f"Done: {len(items)} stories written to data/ai-news.json")


if __name__ == "__main__":
    main()
