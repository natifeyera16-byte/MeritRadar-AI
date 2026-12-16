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

MODEL_NAME = "gemini-3.5-flash-lite"
SEEN_FILE = "seen.json"
README_FILE = "README.md"
MEMORY_VERSION = 2  # Auto-resets broken v1 memory automatically
MIN_SCORE = 75

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
}

# Global Opportunity Portals (RSS)
RSS_FEEDS = [
    "https://www.opportunitiesforafricans.com/feed/",
    "https://opportunitydesk.org/feed/",
    "https://www.youthopportunitieshub.com/feed/",
    "https://www.scholars4dev.com/feed/",
    "https://www.afterschoolafrica.com/feed/",
]

# Verified Public Telegram Channels
TELEGRAM_CHANNELS = [
    "freelance_ethio",           # Afriwork Official
    "ethiojobsofficial",         # Ethiojobs Official
    "opportunitiesforafricans",  # Africa & Global Opportunities
    "youthop",                   # Youth Opportunities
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
                data = json.load(f)
            if data.get("version") == MEMORY_VERSION:
                return data
        except Exception:
            pass
    return {"version": MEMORY_VERSION, "ids": [], "history": []}


def save_seen(data):
    data["version"] = MEMORY_VERSION
    data["ids"] = data["ids"][-2500:]
    data["history"] = data["history"][-60:]
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def make_id(text):
    return hashlib.sha256(text.strip().lower().encode("utf-8")).hexdigest()[:16]


def extract_json(raw_text):
    if not raw_text:
        return None
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.MULTILINE)
    try:
        return json.loads(cleaned)
    except Exception:
        pass
    match = re.search(r"(\[.*\]|\{.*\})", cleaned, flags=re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1))
        except Exception:
            return None
    return None


def fetch_page_text(url, max_chars=4500):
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
# SOURCE 1A: GLOBAL, COMMON APP & LINKEDIN HUNTER
# ==========================================
def hunt_global_commonapp_linkedin():
    prompt = f"""
Today's date is {TODAY}.
You are an autonomous global opportunity hunter. Use Google Search to find NEW, currently open, 100% FREE / FULLY FUNDED
opportunities open to Ethiopian / African / international applicants across ALL fields:
1. Common App undergraduate universities offering full-ride scholarships / 100% demonstrated need & fee waivers for international students with upcoming deadlines
2. LinkedIn posts (site:linkedin.com/posts) announcing scholarships, fellowships, remote internships, AI/tech hackathons, or funded youth programs
3. Global fully funded scholarships, research exchanges, innovation grants, and tech competitions

STRICT EXCLUSIONS:
- NO paid programs, NO registration/membership/certificate fees.
- NO expired deadlines (must be after {TODAY} or rolling).

Return ONLY a valid JSON array of up to 7 distinct items:
[
  {{
    "title": "Official program or university opportunity name",
    "url": "Direct official URL",
    "source": "Common App / LinkedIn / Global Web",
    "summary": "Funding, eligibility, and deadline details"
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
        print(f"[Global/CommonApp/LinkedIn Error] {e}")
    return []


# ==========================================
# SOURCE 1B: ETHIOJOBS, AFRIWORK & TRANSCRIPTION HUNTER
# ==========================================
def hunt_ethiopia_jobs_and_transcription():
    prompt = f"""
Today's date is {TODAY}.
Use Google Search to find CURRENTLY OPEN jobs & freelance gigs on:
- site:ethiojobs.net
- site:afriworket.com
- Remote international platforms hiring from Ethiopia

PRIORITY ROLES TO HUNT:
1. Amharic or English Transcription, Audio Transcriber, AI Speech/Language Data Annotation, Subtitling, or Proofreading
2. Amharic <-> English Translation (NOT requiring Chinese, Oromo-only, Somali-only, or Tigrinya-only)
3. Remote / Part-time / Entry-level / Student-friendly Tech, Mobile App (Flutter), IT, Data Entry, Tutoring, or Paid Internships in Addis Ababa or Remote

STRICT EXCLUSIONS:
- NO expired deadlines (deadline MUST be on or after {TODAY}).
- NO roles requiring 5+ years senior experience or unpaid scams.

Return ONLY a valid JSON array of up to 7 distinct openings:
[
  {{
    "title": "Exact Job Title & Company",
    "url": "Direct job posting URL",
    "source": "Ethiojobs / Afriwork / Remote",
    "summary": "Role type (Remote/On-site), language/skill requirements, pay if listed, and deadline"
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
        print(f"[Ethiojobs/Afriwork Hunter Error] {e}")
    return []


# ==========================================
# SOURCE 2: GLOBAL OPPORTUNITY PORTALS (RSS)
# ==========================================
def collect_rss_opportunities(max_per_feed=3):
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
                if "closed" in text.lower()[:80]:
                    continue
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
                    "summary": text[:1100],
                })
        except Exception as e:
            print(f"[Telegram Scrape Error] @{channel}: {e}")
    return candidates


# ==========================================
# AI DEEP BRAIN: SCAM SHIELD & SMART EVALUATOR
# ==========================================
def deep_evaluate(item):
    page_text = fetch_page_text(item["url"])
    prompt = f"""
Today's date is {TODAY}.
You are a sharp, high-precision Opportunity & Job Verification AI for an ambitious Ethiopian university student
fluent in Amharic and English, seeking BOTH:
(A) Global Opportunities: Fully funded undergraduate/international scholarships (including Common App), tech/AI competitions, fellowships, grants, remote internships, youth summits.
(B) Jobs & Freelance Gigs (Ethiojobs, Afriwork, LinkedIn, Remote): Especially Transcription (Amharic/English), AI Data Annotation, Translation (Amharic/English), Remote Tech/Flutter/IT, Entry-level Internships, Data Entry, or Tutoring.

Analyze this candidate deeply:
TITLE: {item['title']}
SOURCE: {item['source']}
URL: {item['url']}
SUMMARY: {item['summary']}
FULL WEBPAGE CONTENT:
{page_text if page_text else "[Webpage blocked scraping - judge strictly from summary and URL credibility]"}

STRICT FILTERING RULES:
1. SCAM & FEE SHIELD: Immediately reject (is_legit: false, score: 0) if there is ANY application/registration/membership/certificate fee,
   personal bank deposit, "first-payment first-confirmation", or fake agency scam.
2. DEADLINE CHECK: Reject if deadline is before {TODAY} or post says CLOSED.
3. PRACTICAL FIT FILTER:
   - Reject jobs requiring 4+ years senior experience, PhD-only, female-only, or languages other than Amharic/English (e.g., reject Chinese-only or Afaan Oromoo-only jobs).
   - Prioritize Transcription/Translation (Amharic/English), Remote/Part-time/Freelance Tech & Internships, Common App full-ride scholarships, and elite global merit programs.
4. SCORING (0-100):
   - 90-100: Direct golden match (e.g. Amharic/English Transcription job, top fully funded scholarship/Common App full-ride, elite remote tech internship/fellowship)
   - 75-89: Strong, genuinely free/paid, accessible opportunity worth acting on immediately
   - <75: Irrelevant local full-time senior corporate role (e.g. Store Keeper, Senior Accountant, Veterinary Manager, Construction Manager), narrow eligibility, or weak value

Return ONLY a valid JSON object:
{{
  "is_legit": true/false,
  "score": 0-100,
  "category": "Transcription/Language | Ethiojobs/Afriwork | Common App | Scholarship | Tech/Remote | Fellowship/Grant",
  "official_title": "Clean, punchy title",
  "funding": "Salary / Pay Rate / 100% Fully Funded / Free + Prize",
  "deadline": "YYYY-MM-DD or Rolling",
  "eligibility": "Short clear eligibility note",
  "scam_check": "100% ነፃ እና በችሎታ (Verified Free & Merit-Based)",
  "why_it_matters": "1-2 sharp sentences explaining why this is a winning move",
  "action_steps": "Exact first step or documents needed",
  "amharic_brief": "ግልጽ፣ ማራኪ እና አጭር የአማርኛ ማብራሪያ (2 ዓረፍተ ነገር)"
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
# DELIVERY 1: SLEEK TELEGRAM CARD + BUTTON
# ==========================================
def send_telegram(text, url=""):
    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if url and url.startswith(("http://", "https://")):
        payload["reply_markup"] = {
            "inline_keyboard": [
                [{"text": "🚀 Apply / ገጹን ክፈት", "url": url}]
            ]
        }
    try:
        r = requests.post(api_url, json=payload, timeout=15)
        if r.status_code != 200:
            print(f"[Telegram API Error] {r.text}")
    except Exception as e:
        print(f"[Telegram Send Error] {e}")


def format_telegram_alert(item, ev):
    score = int(ev.get("score", 0))
    badge = "🔥 TOP GEM" if score >= 90 else "✨ VERIFIED MATCH"

    title = html.escape(str(ev.get("official_title") or item["title"]))
    category = html.escape(str(ev.get("category", "Opportunity")))
    funding = html.escape(str(ev.get("funding", "Verified")))
    deadline = html.escape(str(ev.get("deadline", "Check Link")))
    elig = html.escape(str(ev.get("eligibility", "Open")))
    scam = html.escape(str(ev.get("scam_check", "Verified Legit")))
    why = html.escape(str(ev.get("why_it_matters", "")))
    steps = html.escape(str(ev.get("action_steps", "")))
    amharic = html.escape(str(ev.get("amharic_brief", "")))
    source = html.escape(str(item.get("source", "Global")))

    return (
        f"<b>{badge}  •  {score}/100</b>\n"
        f"🏷 <code>{category}</code>  |  📡 <i>{source}</i>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🎯 <b>{title}</b>\n\n"
        f"<blockquote>🇪🇹 <b>በአጭሩ፦</b> {amharic}</blockquote>\n\n"
        f"💰 <b>ክፍያ / Funding:</b> {funding}\n"
        f"⏳ <b>ቀነ-ገደብ:</b> <code>{deadline}</code>\n"
        f"🌍 <b>መስፈርት:</b> {elig}\n"
        f"🛡 <b>ማረጋገጫ:</b> {scam}\n\n"
        f"⚡ <b>ለምን አሁን?</b>\n{why}\n\n"
        f"📋 <b>ቀጣይ እርምጃ:</b>\n{steps}\n\n"
        f"👇 <i>ለማመልከት ከታች ያለውን ቁልፍ ተጫን</i>"
    )


# ==========================================
# DELIVERY 2: AUTO-UPDATING GITHUB DASHBOARD
# ==========================================
def update_readme(history):
    lines = [
        "# 🚀 MeritRadar AI — Autonomous Global Opportunity, Job & Scam-Shield Agent",
        "",
        "An autonomous AI agent built with **Python**, **Gemini 3.5 Flash-Lite + Live Google Search Grounding**, "
        "and **GitHub Actions**. Every 6 hours, it scans **Common App**, **LinkedIn**, **Ethiojobs**, **Afriwork**, "
        "global opportunity portals, and live Telegram channels, deep-reads pages to block pay-to-play scams, "
        "and delivers verified scholarships, remote/transcription gigs, and tech opportunities straight to Telegram.",
        "",
        f"**Last Autonomous Scan (UTC):** `{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}`",
        "",
        "## 🏆 Latest Verified Opportunities & Jobs",
        "",
        "| Score | Category | Opportunity / Role | Pay / Funding | Deadline | Link |",
        "| :---: | :--- | :--- | :--- | :--- | :---: |",
    ]
    for h in reversed(history[-30:]):
        title = str(h.get("title", "")).replace("|", "-")
        cat = str(h.get("category", "")).replace("|", "-")
        fund = str(h.get("funding", "")).replace("|", "-")
        dl = str(h.get("deadline", "")).replace("|", "-")
        url = h.get("url", "#")
        score = h.get("score", 0)
        lines.append(f"| **{score}** | {cat} | {title} | {fund} | {dl} | [Open]({url}) |")

    with open(README_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# ==========================================
# MAIN AUTONOMOUS LOOP
# ==========================================
def main():
    print(f"=== MeritRadar AI v2.1 Starting ({TODAY}) ===")
    seen_data = load_seen()
    seen_ids = set(seen_data["ids"])

    all_candidates = []
    all_candidates.extend(hunt_global_commonapp_linkedin())
    all_candidates.extend(hunt_ethiopia_jobs_and_transcription())
    all_candidates.extend(collect_rss_opportunities(max_per_feed=3))
    all_candidates.extend(collect_telegram_channels(max_per_channel=4))

    fresh = []
    batch_ids = set()
    for c in all_candidates:
        uid = make_id(c["url"])
        if uid not in seen_ids and uid not in batch_ids:
            c["uid"] = uid
            fresh.append(c)
            batch_ids.add(uid)

    print(f"Collected {len(all_candidates)} total | {len(fresh)} brand-new candidates.")

    MAX_EVAL_PER_RUN = 20
    gems_found = 0

    for item in fresh[:MAX_EVAL_PER_RUN]:
        print(f"Evaluating: {item['title'][:65]}...")
        ev = deep_evaluate(item)
        if not ev:
            continue

        seen_data["ids"].append(item["uid"])
        is_legit = ev.get("is_legit", False)
        score = int(ev.get("score", 0))

        if is_legit and score >= MIN_SCORE:
            gems_found += 1
            msg = format_telegram_alert(item, ev)
            send_telegram(msg, item["url"])
            seen_data["history"].append({
                "date_found": TODAY,
                "score": score,
                "category": ev.get("category", "Opportunity"),
                "title": ev.get("official_title") or item["title"],
                "funding": ev.get("funding", "Verified"),
                "deadline": ev.get("deadline", "Check Link"),
                "url": item["url"],
            })
            print(f"  ✅ DELIVERED ({score}/100)")
        else:
            print(f"  ❌ Filtered out (legit={is_legit}, score={score})")

        time.sleep(2.5)

    save_seen(seen_data)
    update_readme(seen_data["history"])
    print(f"=== Done! Delivered {gems_found} verified alerts. ===")


if __name__ == "__main__":
    main()
