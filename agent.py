import os
import re
import json
import html
import time
import hashlib
from datetime import datetime, timezone
import requests
import feedparser
from bs4 import BeautifulSoup
from google import genai
from google.genai import types

# ==========================================
# CONFIGURATION
# ==========================================
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

MODEL_NAME = "gemini-2.5-flash"
SEEN_FILE = "seen.json"
README_FILE = "README.md"
MIN_SCORE = 80  # Only elite opportunities (80+/100) get delivered

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
}

# Broad Global RSS Feeds (All fields: Scholarships, Tech, Grants, Fellowships, Youth)
RSS_FEEDS = [
    "https://www.opportunitiesforafricans.com/feed/",
    "https://opportunitydesk.org/feed/",
    "https://www.youthopportunitieshub.com/feed/",
    "https://www.scholars4dev.com/feed/",
    "https://www.afterschoolafrica.com/feed/",
]

# Public Telegram Channels (Add any public scholarship/tech channel username here without @)
TELEGRAM_CHANNELS = [
    "opportunitiesforafricans",
    "opportunitydesk",
    "youthop",
]

client = genai.Client(api_key=GEMINI_API_KEY)
TODAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")


# ==========================================
# HELPER FUNCTIONS
# ==========================================
def load_seen():
    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"ids": [], "history": []}
    return {"ids": [], "history": []}


def save_seen(data):
    # Keep last 2000 seen IDs and last 50 verified gems for README dashboard
    data["ids"] = data["ids"][-2000:]
    data["history"] = data["history"][-50:]
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def make_id(text):
    return hashlib.sha256(text.strip().lower().encode("utf-8")).hexdigest()[:16]


def extract_json(raw_text):
    if not raw_text:
        return None
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.MULTILINE)
    # Try direct parse first
    try:
        return json.loads(cleaned)
    except Exception:
        pass
    # Fallback: find first JSON array or object
    match = re.search(r"(\[.*\]|\{.*\})", cleaned, flags=re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1))
        except Exception:
            return None
    return None


def fetch_page_text(url, max_chars=4500):
    """Deep-reads the actual webpage so AI can inspect fine print & hidden fees."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=12, allow_redirects=True)
        if resp.status_code != 200:
            return ""
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "noscript"]):
            tag.decompose()
        text = " ".join(soup.get_text(separator=" ").split())
        return text[:max_chars]
    except Exception:
        return ""


# ==========================================
# SOURCE 1: GLOBAL LIVE WEB & LINKEDIN HUNTER
# ==========================================
def hunt_live_web_and_linkedin():
    """Uses Gemini + Live Google Search to hunt across the entire web & LinkedIn."""
    prompt = f"""
Today's date is {TODAY}.
You are an elite autonomous global opportunity scout. Search the live web AND LinkedIn posts (site:linkedin.com/posts)
for NEW, currently open, high-value, 100% FREE / FULLY FUNDED global opportunities open to international / African / Ethiopian applicants
(especially ambitious university students, undergraduates, young innovators, and tech builders).

Cover ALL domains broadly—do NOT restrict to one field:
1. Fully funded undergraduate/graduate scholarships & exchange programs
2. Tech, AI, coding, innovation competitions, hackathons & global fellowships
3. Remote international internships (UN, UNICEF, tech giants, research labs, NGOs)
4. Global youth leadership summits, fully funded conferences, and startup/youth grants

STRICT EXCLUSIONS:
- NO paid programs, NO registration fees, NO "pay to attend" diplomacy simulations or certificate traps.
- NO expired deadlines (deadline MUST be after {TODAY} or rolling).

Return ONLY a valid JSON array of up to 8 distinct opportunities in this exact schema:
[
  {{
    "title": "Exact official program name",
    "url": "Direct official application or announcement URL",
    "source": "Live Web / LinkedIn",
    "summary": "Brief details including funding, eligibility, and deadline"
  }}
]
"""
    try:
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=prompt,
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                temperature=0.2,
            ),
        )
        items = extract_json(response.text)
        if isinstance(items, list):
            return [i for i in items if isinstance(i, dict) and i.get("url")]
    except Exception as e:
        print(f"[Live Hunter Error] {e}")
    return []


# ==========================================
# SOURCE 2: GLOBAL OPPORTUNITY PORTALS (RSS)
# ==========================================
def collect_rss_opportunities(max_per_feed=5):
    candidates = []
    for feed_url in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries[:max_per_feed]:
                link = entry.get("link", "").strip()
                title = entry.get("title", "").strip()
                summary = BeautifulSoup(entry.get("summary", ""), "html.parser").get_text(" ").strip()
                if link and title:
                    candidates.append({
                        "title": title,
                        "url": link,
                        "source": feed.feed.get("title", "Global Portal"),
                        "summary": summary[:800],
                    })
        except Exception as e:
            print(f"[RSS Error] {feed_url}: {e}")
    return candidates


# ==========================================
# SOURCE 3: PUBLIC TELEGRAM CHANNELS
# ==========================================
def collect_telegram_channels(max_per_channel=4):
    candidates = []
    for channel in TELEGRAM_CHANNELS:
        url = f"https://t.me/s/{channel}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=12)
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            messages = soup.select(".tgme_widget_message_wrap")[-max_per_channel:]
            for msg in messages:
                text_el = msg.select_one(".tgme_widget_message_text")
                link_el = msg.select_one("a.tgme_widget_message_date")
                if not text_el or not link_el:
                    continue
                text = text_el.get_text(" ", strip=True)
                post_url = link_el.get("href", "")
                if len(text) < 40 or not post_url:
                    continue
                # Grab first external link inside the Telegram post if available
                ext_url = post_url
                for a in text_el.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("http") and "t.me/" not in href:
                        ext_url = href
                        break
                candidates.append({
                    "title": text[:90] + ("..." if len(text) > 90 else ""),
                    "url": ext_url,
                    "source": f"Telegram @{channel}",
                    "summary": text[:1000],
                })
        except Exception as e:
            print(f"[Telegram Scrape Error] @{channel}: {e}")
    return candidates


# ==========================================
# AI DEEP BRAIN: SCAM SHIELD & MERIT EVALUATOR
# ==========================================
def deep_evaluate(item):
    page_text = fetch_page_text(item["url"])
    prompt = f"""
Today's date is {TODAY}.
You are a ruthless, razor-sharp Opportunity Verification AI protecting an ambitious Ethiopian university student
who wants to stay ahead globally across ALL valuable domains (Scholarships, Tech/AI, Competitions, Internships, Fellowships, Grants, Leadership).

Analyze this opportunity deeply using BOTH the summary and the actual webpage text below:

TITLE: {item['title']}
SOURCE: {item['source']}
URL: {item['url']}
SUMMARY: {item['summary']}
FULL WEBPAGE CONTENT:
{page_text if page_text else "[Webpage blocked scraping - judge strictly from summary and URL credibility]"}

CRITICAL EVALUATION RULES:
1. SCAM & FEE SHIELD: Immediately reject (is_legit: false, score: 0) if there is ANY application/registration/membership/certificate fee,
   personal bank account payment, "first-payment first-confirmation" model, or unofficial third-party pretending to be UN/AU/famous body.
2. DEADLINE CHECK: Reject if the deadline has already passed (before {TODAY}).
3. ELIGIBILITY: Must be open to Ethiopians, Africans, or Global/International applicants.
4. BROAD VALUE: Accept ANY high-impact domain (Undergraduate/Grad Scholarships, Tech/Coding/AI Hackathons, Remote Internships,
   Research Programs, Fellowships, Startup Grants, Fully-Funded Youth Summits).
5. SCORING (0-100):
   - 90-100: World-class, 100% fully funded / prestigious / high-reward
   - 80-89: Very strong, genuinely free, merit-based, career-boosting
   - <80: Weak, vague, overly narrow (e.g. PhD-only or US-citizens-only), or questionable

Return ONLY a valid JSON object:
{{
  "is_legit": true/false,
  "score": 0-100,
  "category": "Scholarship | Fellowship | Tech/Hackathon | Internship | Grant | Summit | Other",
  "official_title": "Clean concise title",
  "funding": "e.g., 100% Fully Funded / Free + Cash Prize / Paid Remote Internship",
  "deadline": "YYYY-MM-DD or Rolling",
  "eligibility": "Short eligibility note",
  "scam_check": "Passed - 100% Free & Merit-Based (or reason rejected)",
  "why_it_matters": "2 sharp sentences explaining why this puts the applicant ahead globally",
  "action_steps": "Exact documents or first step needed to apply",
  "amharic_brief": "አጭርና ግልጽ የአማርኛ ማጠቃለያ (2 ዓረፍተ ነገር)"
}}
"""
    try:
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.1),
        )
        result = extract_json(response.text)
        if isinstance(result, dict):
            return result
    except Exception as e:
        print(f"[AI Eval Error] {item['url']}: {e}")
    return None


# ==========================================
# DELIVERY 1: TELEGRAM BOT ALERT
# ==========================================
def send_telegram(text):
    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": False,
    }
    try:
        r = requests.post(api_url, json=payload, timeout=15)
        if r.status_code != 200:
            print(f"[Telegram API Error] {r.text}")
    except Exception as e:
        print(f"[Telegram Send Error] {e}")


def format_telegram_alert(item, ev):
    title = html.escape(str(ev.get("official_title") or item["title"]))
    category = html.escape(str(ev.get("category", "Opportunity")))
    score = ev.get("score", 0)
    funding = html.escape(str(ev.get("funding", "Free / Merit-Based")))
    deadline = html.escape(str(ev.get("deadline", "Check Link")))
    elig = html.escape(str(ev.get("eligibility", "International / Ethiopia")))
    scam = html.escape(str(ev.get("scam_check", "Verified Free")))
    why = html.escape(str(ev.get("why_it_matters", "")))
    steps = html.escape(str(ev.get("action_steps", "")))
    amharic = html.escape(str(ev.get("amharic_brief", "")))
    source = html.escape(str(item.get("source", "Global")))
    url = html.escape(str(item["url"]))

    return (
        f"🚨 <b>VERIFIED GLOBAL GEM ({score}/100)</b>\n"
        f"🏷 <b>{category}</b> | 📡 {source}\n\n"
        f"🎯 <b>{title}</b>\n\n"
        f"🇪🇹 <b>በአጭሩ:</b> {amharic}\n\n"
        f"💰 <b>Funding:</b> {funding}\n"
        f"⏳ <b>Deadline:</b> {deadline}\n"
        f"🌍 <b>Eligibility:</b> {elig}\n"
        f"🛡 <b>Scam Shield:</b> {scam}\n\n"
        f"⚡ <b>Why It Matters:</b> {why}\n"
        f"📋 <b>Next Step:</b> {steps}\n\n"
        f"🔗 <a href=\"{url}\">Apply / View Official Page</a>"
    )


# ==========================================
# DELIVERY 2: AUTO-UPDATING GITHUB DASHBOARD
# ==========================================
def update_readme(history):
    lines = [
        "# 🚀 MeritRadar AI — Autonomous Global Opportunity & Scam-Shield Agent",
        "",
        "An autonomous AI agent built with **Python**, **Gemini 2.5 Flash + Live Google Search Grounding**, "
        "and **GitHub Actions**. Every 6 hours, it scans global opportunity portals, public Telegram channels, "
        "LinkedIn posts, and the live web, deep-reads application pages to filter out hidden fees & pay-to-play scams, "
        "and delivers verified merit-based global opportunities in real time.",
        "",
        f"**Last Autonomous Scan (UTC):** `{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}`",
        "",
        "## 🏆 Latest Verified Opportunities (Score 80+/100)",
        "",
        "| Score | Category | Opportunity | Funding | Deadline | Link |",
        "| :---: | :--- | :--- | :--- | :--- | :---: |",
    ]
    for h in reversed(history[-25:]):
        title = str(h.get("title", "")).replace("|", "-")
        cat = str(h.get("category", "")).replace("|", "-")
        fund = str(h.get("funding", "")).replace("|", "-")
        dl = str(h.get("deadline", "")).replace("|", "-")
        url = h.get("url", "#")
        score = h.get("score", 0)
        lines.append(f"| **{score}** | {cat} | {title} | {fund} | {dl} | [Apply]({url}) |")

    with open(README_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# ==========================================
# MAIN AUTONOMOUS LOOP
# ==========================================
def main():
    print(f"=== MeritRadar AI Starting ({TODAY}) ===")
    seen_data = load_seen()
    seen_ids = set(seen_data["ids"])

    # 1. Gather broadly from all 3 intelligence layers
    all_candidates = []
    all_candidates.extend(hunt_live_web_and_linkedin())
    all_candidates.extend(collect_rss_opportunities(max_per_feed=4))
    all_candidates.extend(collect_telegram_channels(max_per_channel=3))

    # Deduplicate fresh candidates
    fresh = []
    batch_ids = set()
    for c in all_candidates:
        uid = make_id(c["url"])
        if uid not in seen_ids and uid not in batch_ids:
            c["uid"] = uid
            fresh.append(c)
            batch_ids.add(uid)

    print(f"Collected {len(all_candidates)} total | {len(fresh)} brand-new candidates.")

    # Cap per run to stay fast & well inside Gemini free tier (runs every 6 hours)
    MAX_EVAL_PER_RUN = 18
    gems_found = 0

    for item in fresh[:MAX_EVAL_PER_RUN]:
        print(f"Evaluating: {item['title'][:65]}...")
        ev = deep_evaluate(item)
        seen_data["ids"].append(item["uid"])

        if not ev:
            continue

        is_legit = ev.get("is_legit", False)
        score = int(ev.get("score", 0))

        if is_legit and score >= MIN_SCORE:
            gems_found += 1
            msg = format_telegram_alert(item, ev)
            send_telegram(msg)
            seen_data["history"].append({
                "date_found": TODAY,
                "score": score,
                "category": ev.get("category", "Opportunity"),
                "title": ev.get("official_title") or item["title"],
                "funding": ev.get("funding", "Free"),
                "deadline": ev.get("deadline", "Check Link"),
                "url": item["url"],
            })
            print(f"  ✅ GEM DELIVERED ({score}/100)")
        else:
            print(f"  ❌ Filtered out (legit={is_legit}, score={score})")

        time.sleep(3)  # Respect free-tier rate limits cleanly

    save_seen(seen_data)
    update_readme(seen_data["history"])
    print(f"=== Done! Delivered {gems_found} verified gems. ===")


if __name__ == "__main__":
    main()
