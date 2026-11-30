import feedparser
import requests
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

AI_TERMS = [
    "ai", "artificial intelligence", "machine learning", "llm", "large language model",
    "chatgpt", "openai", "anthropic", "deepmind", "gemini", "claude", "gpt", "llama",
    "mistral", "generative ai", "neural network", "rlhf", "transformer", "diffusion model",
    "deepfake", "deep fake", "synthetic media", "disinformation", "autonomous weapon",
    "autonomous system", "facial recognition", "surveillance tech", "algorithmic",
    "ai-generated", "ai powered", "ai incident", "ai advisory", "ai vulnerability",
]

CRIT_KW  = ["critical", "breach", "exploit", "cve", "zero-day", "jailbreak", "attack campaign", "data leak", "hack"]
HIGH_KW  = ["vulnerability", "dangerous", "harmful", "deceptive", "injection", "bypass", "threat", "misuse", "safety concern"]
MED_KW   = ["regulation", "policy", "legislation", "ban", "investigation", "warning", "compliance", "executive order"]
MODEL_KW = ["release", "launched", "unveiled", "announced", "new model", "gpt-", "claude-", "gemini ", "llama ", "mistral "]
SEC_KW   = ["jailbreak", "exploit", "vulnerability", "cve", "attack", "injection", "bypass", "hack", "breach", "malware", "adversarial"]
SAF_KW   = ["alignment", "safety", "harmful", "misuse", "dangerous", "deceptive", "emergent", "agi", "guardrail", "red team", "hallucination"]
POL_KW   = ["regulation", "law", "policy", "government", "eu ai", "ftc", "congress", "executive order", "compliance", "legislation", "ban"]

def clean(text):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', text or '')).strip()

def is_ai(title, desc):
    text = (title + " " + desc).lower()
    return any(k in text for k in AI_TERMS)

def classify(title, desc):
    t = (title + " " + desc).lower()
    cat = "Industry"
    if any(k in t for k in SEC_KW):  cat = "AI Security"
    elif any(k in t for k in SAF_KW): cat = "AI Safety"
    elif any(k in t for k in POL_KW): cat = "AI Policy"
    elif any(k in t for k in MODEL_KW): cat = "Model Releases"

    sev = "info"
    if any(k in t for k in CRIT_KW):  sev = "crit"
    elif any(k in t for k in HIGH_KW): sev = "high"
    elif any(k in t for k in MED_KW):  sev = "med"
    elif cat in ("AI Security", "AI Safety"): sev = "low"

    return cat, sev

def parse_date(entry):
    for attr in ("published", "updated"):
        val = getattr(entry, attr, None)
        if val:
            try:
                return parsedate_to_datetime(val)
            except Exception:
                pass
    return None

MAX_AGE_DAYS = 3  # only keep articles from the last 3 days
NOW = datetime.now(timezone.utc)

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; AI-Monitor/1.0; +https://israelsanchezdev.github.io/ai.html)"}

items = []
seen = set()

for feed_cfg in FEEDS:
    try:
        d = feedparser.parse(feed_cfg["url"], request_headers=HEADERS)
        for entry in d.entries[:25]:
            title = clean(entry.get("title", ""))
            desc  = clean(entry.get("summary", entry.get("description", "")))[:280]
            link  = entry.get("link", "")
            pub   = parse_date(entry)

            # Skip articles older than MAX_AGE_DAYS
            if pub is not None:
                age_days = (NOW - pub).total_seconds() / 86400
                if age_days > MAX_AGE_DAYS:
                    continue
                date = pub.isoformat()
            else:
                date = ""  # no date — include it, assume recent

            if not title or title.lower() in seen:
                continue
            if not is_ai(title, desc):
                continue
            seen.add(title.lower())
            cat, sev = classify(title, desc)
            items.append({
                "title":  title,
                "desc":   desc,
                "link":   link,
                "date":   date,
                "source": feed_cfg["source"],
                "cat":    cat,
                "sev":    sev,
            })
    except Exception as e:
        print(f"Feed error ({feed_cfg['source']}): {e}")

# Reddit AI subreddits
try:
    subs = "artificial+MachineLearning+AIethics+OpenAI+singularity+ChatGPT+StableDiffusion"
    r = requests.get(
        f"https://www.reddit.com/r/{subs}.json?limit=50&sort=new&raw_json=1",
        headers={"User-Agent": "AI-Monitor/1.0"},
        timeout=15,
    )
    if r.status_code == 200:
        for post in r.json().get("data", {}).get("children", []):
            p = post["data"]
            title   = p.get("title", "")
            desc    = (p.get("selftext", ""))[:280]
            post_dt = datetime.fromtimestamp(p["created_utc"], tz=timezone.utc)
            if (NOW - post_dt).total_seconds() / 86400 > MAX_AGE_DAYS:
                continue
            if not title or title.lower() in seen:
                continue
            if not is_ai(title, desc):
                continue
            seen.add(title.lower())
            cat, sev = classify(title, desc)
            items.append({
                "title":  title,
                "desc":   desc,
                "link":   p.get("url", ""),
                "date":   datetime.fromtimestamp(p["created_utc"], tz=timezone.utc).isoformat(),
                "source": f"Reddit r/{p['subreddit']}",
                "cat":    cat,
                "sev":    sev,
            })
except Exception as e:
    print(f"Reddit error: {e}")

sev_order = {"crit": 0, "high": 1, "med": 2, "low": 3, "info": 4}
items.sort(key=lambda x: sev_order.get(x["sev"], 4))

os.makedirs("data", exist_ok=True)
output = {
    "updated": datetime.now(timezone.utc).isoformat(),
    "count":   len(items),
    "items":   items[:100],
}
with open("data/ai-news.json", "w", encoding="utf-8") as f:
    json.dump(output, f, ensure_ascii=False, indent=2)

print(f"Done: {len(items)} AI items written to data/ai-news.json")
