import os
import re
import json
import html
import time
import random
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
MEMORY_VERSION = 6  # Fresh start with fast batch evaluator + real URL resolver
MIN_SCORE = 72

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
}

USER_PROFILE = (
    "Name: Natnael Feyera (Nati), Ethiopian citizen. 2nd-year undergraduate student at Addis Ababa Science and Technology University (AASTU) "
    "with a 3.98 GPA (entered 2017 E.C.). Graduate of Gelan Boys Boarding Secondary School, former Secretary of the Red Cross Charity Club. "
    "Builds cross-platform mobile apps with Flutter, Dart, Riverpod, and GitHub Actions (FaydaFix, FaydaVerse, Reposcope, MeritRadar AI). "
    "Works as a private Math, Science, and English tutor since 2023 and offers freelance app dev & Amharic-English translation on Upwork, Fiverr, and Afriwork. "
    "Fluent in Amharic and English (does NOT speak Afaan Oromoo). "
    "PRIMARY GOAL: Fully Funded Undergraduate (Bachelor's / BSc) degrees abroad open to Ethiopian citizens in Computer Science, IT, AI, or Software Engineering "
    "(Common App full-rides/fee-waivers, KAIST, Stipendium Hungaricum, Turkiye Burslari, MEXT, NYU Abu Dhabi, Mastercard Foundation). "
    "SECONDARY GOAL: Global tech/AI hackathons, remote internships, grants, and Amharic/English transcription or remote tech gigs."
)

UNDERGRAD_SEARCH_ANGLES = [
    "fully funded undergraduate bachelor scholarships for Ethiopian and African students 2027 computer science STEM",
    "Common App universities full ride financial aid fee waiver international students 2027 deadlines",
    "fully funded BSc scholarships in Europe Asia Middle East for developing countries international students 2027",
    "KAIST Turkiye Burslari Stipendium Hungaricum MEXT NYU Abu Dhabi undergraduate scholarship application 2027",
]

TECH_GLOBAL_SEARCH_ANGLES = [
    "global student AI coding hackathon competition cash prize open worldwide 2026 2027",
    "remote international internship undergraduate students software engineering UN UNICEF NGO 2027",
    "site:linkedin.com/posts fully funded youth fellowship hackathon grant African students 2027",
    "youth innovation grant seed funding student startup competition Africa global 2027",
]

ETHIOPIA_JOB_SEARCH_ANGLES = [
    "site:ethiojobs.net remote OR part-time OR internship OR transcription OR translator OR IT",
    "site:afriworket.com transcription OR translator OR flutter OR tutor OR data OR remote",
    "Amharic English transcription audio transcriber AI language data annotation remote job Ethiopia",
    "remote freelance mobile app Flutter developer entry level junior job open worldwide",
]

RSS_FEEDS = [
    "https://www.opportunitiesforafricans.com/feed/",
    "https://opportunitydesk.org/feed/",
    "https://www.youthopportunitieshub.com/feed/",
    "https://www.scholars4dev.com/feed/",
    "https://www.afterschoolafrica.com/feed/",
]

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
                data.setdefault("ids", [])
                data.setdefault("history", [])
                data.setdefault("tg_offset", 0)
                data.setdefault("copilot_notes", [])
                return data
        except Exception:
            pass
    return {"version": MEMORY_VERSION, "ids": [], "history": [], "tg_offset": 0, "copilot_notes": []}


def save_seen(data):
    data["version"] = MEMORY_VERSION
    data["ids"] = data["ids"][-2500:]
    data["history"] = data["history"][-60:]
    data["copilot_notes"] = data.get("copilot_notes", [])[-12:]
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def make_id(text):
    return hashlib.sha256(text.strip().lower().encode("utf-8")).hexdigest()[:16]


def to_bool(val):
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() in ("true", "yes", "1")
    return bool(val)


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


def resolve_url(url):
    """Resolves Google Search grounding redirect URLs to clean final URLs."""
    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        return ""
    if "vertexaisearch.cloud.google.com" in url:
        try:
            r = requests.get(url, headers=HEADERS, timeout=8, allow_redirects=True, stream=True)
            final = r.url
            r.close()
            if final and "vertexaisearch.cloud.google.com" not in final:
                return final
            return ""
        except Exception:
            return ""
    return url


def fetch_page_snippet(url, max_chars=2200):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=8, allow_redirects=True)
        if resp.status_code != 200:
            return ""
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "noscript"]):
            tag.decompose()
        text = " ".join(soup.get_text(separator=" ").split())
        return text[:max_chars]
    except Exception:
        return ""


def interleave_buckets(buckets):
    mixed = []
    max_len = max((len(b) for b in buckets), default=0)
    for i in range(max_len):
        for b in buckets:
            if i < len(b):
                mixed.append(b[i])
    return mixed


# ==========================================
# TELEGRAM APPLICATION CO-PILOT (HUMAN-VOICE)
# ==========================================
def process_telegram_copilot(seen_data):
    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates"
    offset = seen_data.get("tg_offset", 0)
    try:
        resp = requests.get(api_url, params={"offset": offset, "timeout": 4}, timeout=10)
        if resp.status_code != 200:
            return
        updates = resp.json().get("result", [])
    except Exception as e:
        print(f"[Telegram Updates Error] {e}")
        return

    user_messages = []
    for upd in updates:
        seen_data["tg_offset"] = max(seen_data.get("tg_offset", 0), upd.get("update_id", 0) + 1)
        msg = upd.get("message") or {}
        chat_id = str(msg.get("chat", {}).get("id", ""))
        text = (msg.get("text") or "").strip()
        if chat_id == str(TELEGRAM_CHAT_ID) and text and not text.startswith("/start"):
            user_messages.append(text)
            seen_data["copilot_notes"].append(f"[{TODAY}] {text[:800]}")

    if not user_messages:
        return

    combined_input = "\n---\n".join(user_messages)
    recent_context = "\n".join(seen_data.get("copilot_notes", [])[-6:])

    prompt = f"""
You are Nati's personal Application Co-Pilot on Telegram.
APPLICANT PROFILE:
{USER_PROFILE}

RECENT CHAT CONTEXT:
{recent_context}

LATEST MESSAGE(S) FROM NATI:
{combined_input}

YOUR JOB:
1. If Nati pasted Common App / scholarship / job application questions or a form link:
   - Check if any specific information is missing that is NOT in his profile (target university, word limit, personal story, dates).
   - If critical info is missing, ask him 2-4 brief, clear questions in Amharic so he can reply right here in Telegram.
   - For every field you CAN already answer from his profile, write ready-to-paste English answers!
2. STRICT HUMAN-VOICE WRITING RULES (FOR ALL ENGLISH DRAFTS):
   - Write like a real, thoughtful Ethiopian university student, NOT like an AI.
   - NEVER use AI buzzwords: no "delve", "tapestry", "testament", "pivotal", "foster", "showcase", "moreover", "furthermore", "in conclusion", or dramatic fluff.
   - NEVER use em-dashes (—) or en-dashes (–) inside English drafts; use normal commas, periods, or parentheses.
3. Format clearly using simple Telegram HTML (<b>, <code>, <pre>).
"""
    try:
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.35),
        )
        reply = (response.text or "").strip()
        if reply:
            for i in range(0, len(reply), 3800):
                send_telegram(reply[i:i + 3800])
            print("  ✍️ Co-Pilot replied to user's Telegram message.")
    except Exception as e:
        print(f"[Co-Pilot Error] {e}")


# ==========================================
# LIVE SEARCH HELPER (WITH REAL GROUNDING URLS)
# ==========================================
def run_grounded_search(prompt, default_source):
    results = []
    try:
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=prompt,
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                temperature=0.25,
            ),
        )
        items = extract_json(response.text)
        if isinstance(items, list):
            for i in items:
                if isinstance(i, dict) and i.get("url"):
                    clean_url = resolve_url(i["url"])
                    if clean_url:
                        results.append({
                            "title": str(i.get("title", "")).strip(),
                            "url": clean_url,
                            "source": str(i.get("source") or default_source),
                            "summary": str(i.get("summary", ""))[:800],
                        })

        # Also harvest real URLs directly from Google Search grounding metadata
        try:
            cand = response.candidates[0]
            gm = getattr(cand, "grounding_metadata", None)
            chunks = getattr(gm, "grounding_chunks", None) or []
            existing_urls = {r["url"] for r in results}
            for ch in chunks[:5]:
                web = getattr(ch, "web", None)
                uri = getattr(web, "uri", None) if web else None
                wtitle = getattr(web, "title", None) if web else None
                if uri:
                    clean_url = resolve_url(uri)
                    if clean_url and clean_url not in existing_urls:
                        existing_urls.add(clean_url)
                        results.append({
                            "title": wtitle or "Discovered Opportunity",
                            "url": clean_url,
                            "source": default_source,
                            "summary": f"Found via live search ({default_source})",
                        })
        except Exception:
            pass
    except Exception as e:
        print(f"[Search Error - {default_source}] {e}")
    return results


# ==========================================
# BUCKET 1, 2, 3: LIVE WEB HUNTERS
# ==========================================
def hunt_undergrad_and_commonapp():
    angle = random.choice(UNDERGRAD_SEARCH_ANGLES)
    prompt = f"""
Today's date is {TODAY}.
Search focus: "{angle}"
Find NEW, currently open, FREE / FULLY FUNDED BACHELOR'S (UNDERGRADUATE / BSc) degrees
specifically eligible for ETHIOPIAN citizens (open to Africa / developing countries / all international students).
NO Master's-only, NO PhD-only, NO ASEAN-only/EU-only/Commonwealth-only, NO paid programs, NO expired deadlines (must be after {TODAY}).

Return ONLY a JSON array of up to 5 items:
[{{"title": "...", "url": "https://...", "source": "Bachelor's / Common App", "summary": "..."}}]
"""
    return run_grounded_search(prompt, "Bachelor's / Common App")


def hunt_tech_internships_grants_linkedin():
    angle = random.choice(TECH_GLOBAL_SEARCH_ANGLES)
    prompt = f"""
Today's date is {TODAY}.
Search focus: "{angle}"
Search the live web and LinkedIn (site:linkedin.com/posts) for NEW, currently open, FREE / FUNDED / PAID opportunities
open to current undergraduate students & young tech builders in Ethiopia:
1) Global Tech, AI, Software, or Innovation Hackathons & Coding Competitions
2) Remote International Internships (UN, UNICEF, tech companies, research labs, NGOs)
3) Youth Innovation Grants, Startup Seed Funding, Fellowships, or Fully Funded Youth Summits
NO paid conferences, NO expired deadlines (must be after {TODAY}).

Return ONLY a JSON array of up to 5 items:
[{{"title": "...", "url": "https://...", "source": "Tech / LinkedIn / Global", "summary": "..."}}]
"""
    return run_grounded_search(prompt, "Tech / LinkedIn / Global")


def hunt_ethiopia_jobs_and_transcription():
    angle = random.choice(ETHIOPIA_JOB_SEARCH_ANGLES)
    prompt = f"""
Today's date is {TODAY}.
Search focus: "{angle}"
Find CURRENTLY OPEN jobs & freelance gigs on site:ethiojobs.net, site:afriworket.com, or remote global platforms hiring from Ethiopia:
1) Amharic or English Transcription, Audio Transcriber, AI Language Data Annotation, Subtitling
2) Amharic <-> English Translation (NOT requiring Chinese, Oromo-only, Somali-only, or Tigrinya-only)
3) Remote / Part-time / Entry-level / Student-friendly Tech, Flutter, IT, Data Entry, Tutoring, or Paid Internships
NO expired deadlines (must be on or after {TODAY}), NO 3+ years senior corporate roles.

Return ONLY a JSON array of up to 5 items:
[{{"title": "...", "url": "https://...", "source": "Ethiojobs / Afriwork / Remote", "summary": "..."}}]
"""
    return run_grounded_search(prompt, "Ethiojobs / Afriwork / Remote")


# ==========================================
# BUCKET 4 & 5: RSS PORTALS & TELEGRAM CHANNELS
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
                t_low = title.lower()
                if any(k in t_low for k in ("master", "phd", "doctoral", "postdoc", "mba", "msc")) and not any(
                    k in t_low for k in ("bachelor", "undergrad", "bsc", "all degree")
                ):
                    continue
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


def collect_telegram_channels(max_per_channel=4):
    candidates = []
    for channel in TELEGRAM_CHANNELS:
        url = f"https://t.me/s/{channel}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=10)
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
                if len(text) < 40 or not post_url or "closed" in text.lower()[:80]:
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
# FAST BATCH AI BRAIN (6 ITEMS PER CALL = ZERO RATE LIMIT)
# ==========================================
def evaluate_batch(batch_items):
    formatted_items = []
    for idx, item in enumerate(batch_items):
        snippet = fetch_page_snippet(item["url"])
        formatted_items.append(
            f"--- ITEM {idx} ---\n"
            f"TITLE: {item['title']}\n"
            f"SOURCE: {item['source']}\n"
            f"URL: {item['url']}\n"
            f"SUMMARY: {item['summary']}\n"
            f"PAGE_SNIPPET: {snippet if snippet else '[Summary/URL only]'}\n"
        )

    prompt = f"""
Today's date is {TODAY}.
You are an Opportunity & Career Verification AI AND a candid personal mentor for Nati:
USER PROFILE: {USER_PROFILE}

Evaluate all {len(batch_items)} items below.

STRICT RULES:
1. ETHIOPIAN ELIGIBILITY: Reject (is_legit: false, score: 0) if restricted to ASEAN-only, EU/EEA-citizens-only, US-citizens-only, UK-only, or Commonwealth-only.
2. DEGREE GATE: If a item is a university degree scholarship, it MUST offer a Bachelor's / Undergraduate degree (BSc/BA). Reject Master's-only / PhD-only / Postdoc!
   Non-degree opportunities (Hackathons, Tech Competitions, Remote Internships, Transcription/Translation/Flutter/Tutoring gigs, Grants, Youth Summits) ARE VALID if a current undergraduate student in Ethiopia can apply.
3. SCAM & FEE SHIELD: Reject any registration/membership/certificate fee, personal bank transfer, or pay-to-attend trap.
4. DEADLINE & LANGUAGE: Reject expired deadlines (before {TODAY}) or jobs requiring Chinese, Afaan Oromoo, Somali, Tigrinya, or female-only.
5. NOTE ON SCRAPING: If PAGE_SNIPPET says "[Summary/URL only]" because a site blocks bots, do NOT penalize the score if the source/URL is reputable (like Scholars4Dev, OpportunitiesForAfricans, Ethiojobs, Afriwork, official university/UN/tech domains).

SCORING (0-100):
- 88-100: Top match (Fully Funded Bachelor's/Common App full-ride open to Ethiopians, Amharic/English Transcription/AI Data job, remote Flutter/Tech internship, or major hackathon/grant)
- 72-87: Solid undergraduate-eligible scholarship, fellowship, summit, competition, or student-friendly gig
- <72: Ineligible nationality, Master's/PhD-only, senior corporate job (Accountant, Store Keeper, Manager), or weak value

Return ONLY a valid JSON array with one object per item:
[
  {{
    "idx": 0,
    "is_legit": true/false,
    "is_undergrad_eligible": true/false,
    "degree_level": "Bachelor's / Undergraduate | Open to Undergrads (Tech/Job/Hackathon/Grant/Internship) | Master's/PhD Only",
    "score": 0-100,
    "verdict_badge": "🔥 100% ሞክረው (Top Priority) | ⭐ አሪፍ ዕድል (Worth Trying) | 🛡 ጥሩ Backup",
    "category": "Bachelor's / Common App | Tech / Hackathon | Remote Internship | Transcription / Language | Ethiojobs / Afriwork | Grant / Summit",
    "official_title": "Clean, punchy title",
    "funding": "Fully Funded / Salary / Pay Rate / Cash Prize / Paid Internship",
    "deadline": "YYYY-MM-DD or Rolling",
    "eligibility": "Short eligibility note confirming Ethiopian & Undergraduate eligibility",
    "scam_check": "ነፃ እና በችሎታ (Verified Free & Merit-Based)",
    "amharic_brief": "ግልጽ እና አጭር የአማርኛ ማብራሪያ (1-2 ዓረፍተ ነገር)",
    "mentor_advice_amharic": "ለአንተ በግል የተዘጋጀ የሜንቶር ምክር በአማርኛ (2 ዓረፍተ ነገር)",
    "action_steps": "Exact first step or documents needed"
  }}
]

ITEMS TO EVALUATE:
{"".join(formatted_items)}
"""
    try:
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.15),
        )
        res = extract_json(response.text)
        if isinstance(res, list):
            return res
    except Exception as e:
        print(f"[Batch Eval Error] {e}")
    return []


# ==========================================
# DELIVERY 1: SLEEK TELEGRAM CARD + MENTOR ADVICE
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
            payload.pop("parse_mode", None)
            requests.post(api_url, json=payload, timeout=15)
    except Exception as e:
        print(f"[Telegram Send Error] {e}")


def format_telegram_alert(item, ev):
    score = int(ev.get("score", 0))
    verdict = html.escape(str(ev.get("verdict_badge") or ("🔥 100% ሞክረው" if score >= 88 else "⭐ አሪፍ ዕድል")))
    title = html.escape(str(ev.get("official_title") or item["title"]))
    category = html.escape(str(ev.get("category", "Opportunity")))
    degree = html.escape(str(ev.get("degree_level", "Open to Undergrads")))
    funding = html.escape(str(ev.get("funding", "Verified")))
    deadline = html.escape(str(ev.get("deadline", "Check Link")))
    elig = html.escape(str(ev.get("eligibility", "Undergraduate / Ethiopia")))
    scam = html.escape(str(ev.get("scam_check", "Verified Free & Merit-Based")))
    amharic = html.escape(str(ev.get("amharic_brief", "")))
    mentor = html.escape(str(ev.get("mentor_advice_amharic", "")))
    steps = html.escape(str(ev.get("action_steps", "")))
    source = html.escape(str(item.get("source", "Global")))

    return (
        f"<b>{verdict}  •  {score}/100</b>\n"
        f"🏷 <code>{category}</code>  |  📡 <i>{source}</i>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🎯 <b>{title}</b>\n\n"
        f"🇪🇹 <b>በአጭሩ፦</b> {amharic}\n\n"
        f"<blockquote>🧠 <b>የAI ምክር ለአንተ፦</b>\n{mentor}</blockquote>\n\n"
        f"🎓 <b>ደረጃ:</b> {degree}\n"
        f"💰 <b>ክፍያ / Funding:</b> {funding}\n"
        f"⏳ <b>ቀነ-ገደብ:</b> <code>{deadline}</code>\n"
        f"🌍 <b>መስፈርት:</b> {elig}\n"
        f"🛡 <b>ማረጋገጫ:</b> {scam}\n\n"
        f"📋 <b>ቀጣይ እርምጃ:</b>\n{steps}\n\n"
        f"👇 <i>ለማመልከት ከታች ያለውን ቁልፍ ተጫን (ወይም የፎርሙን ጥያቄዎች እዚሁ ላክልኝና ልሙላልህ!)</i>"
    )


# ==========================================
# DELIVERY 2: AUTO-UPDATING GITHUB DASHBOARD
# ==========================================
def update_readme(history):
    lines = [
        "# 🚀 MeritRadar AI — Autonomous Multi-Domain Opportunity, Job & Scam-Shield Agent",
        "",
        "An autonomous AI agent built with **Python**, **Gemini 3.5 Flash-Lite + Live Google Search Grounding**, "
        "and **GitHub Actions**. Every 2 hours, it scans **Bachelor's scholarships & Common App**, **Tech/AI hackathons**, "
        "**Remote internships & grants**, **LinkedIn**, **Ethiojobs**, **Afriwork**, and live Telegram channels, "
        "blocks pay-to-play scams and ineligible/Master's mismatches, and delivers personalized mentor recommendations and "
        "human-voiced application assistance straight to Telegram.",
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
    print(f"=== MeritRadar AI v6 (Fast Batch Brain + Real URLs) Starting ({TODAY}) ===")
    seen_data = load_seen()
    seen_ids = set(seen_data["ids"])

    process_telegram_copilot(seen_data)

    b1_undergrad = hunt_undergrad_and_commonapp()
    time.sleep(2)
    b2_tech_global = hunt_tech_internships_grants_linkedin()
    time.sleep(2)
    b3_ethio_jobs = hunt_ethiopia_jobs_and_transcription()
    b4_rss = collect_rss_opportunities(max_per_feed=3)
    b5_telegram = collect_telegram_channels(max_per_channel=4)

    all_candidates = interleave_buckets([b1_undergrad, b2_tech_global, b3_ethio_jobs, b4_rss, b5_telegram])

    fresh = []
    batch_ids = set()
    for c in all_candidates:
        uid = make_id(c["url"])
        if uid not in seen_ids and uid not in batch_ids:
            c["uid"] = uid
            fresh.append(c)
            batch_ids.add(uid)

    print(f"Collected {len(all_candidates)} total | {len(fresh)} brand-new candidates.")

    to_process = fresh[:18]
    gems_found = 0
    BATCH_SIZE = 6

    for start in range(0, len(to_process), BATCH_SIZE):
        chunk = to_process[start:start + BATCH_SIZE]
        print(f"Evaluating batch {start // BATCH_SIZE + 1} ({len(chunk)} items)...")
        evaluations = evaluate_batch(chunk)

        eval_map = {}
        for ev in evaluations:
            if isinstance(ev, dict) and "idx" in ev:
                try:
                    eval_map[int(ev["idx"])] = ev
                except Exception:
                    pass

        for idx, item in enumerate(chunk):
            ev = eval_map.get(idx)
            if not ev:
                continue

            seen_data["ids"].append(item["uid"])
            is_legit = to_bool(ev.get("is_legit", False))
            is_undergrad = to_bool(ev.get("is_undergrad_eligible", False))
            deg_level = str(ev.get("degree_level", "")).lower()
            score = int(ev.get("score", 0))

            if "master" in deg_level or "phd" in deg_level or "postdoc" in deg_level:
                if "bachelor" not in deg_level and "undergrad" not in deg_level and "open to undergrads" not in deg_level:
                    is_undergrad = False

            if is_legit and is_undergrad and score >= MIN_SCORE:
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
                print(f"  ✅ DELIVERED ({score}/100): {item['title'][:50]}")
            else:
                print(f"  ❌ Filtered ({score}/100): {item['title'][:50]}")

        time.sleep(3)

    save_seen(seen_data)
    update_readme(seen_data["history"])
    print(f"=== Done! Delivered {gems_found} verified multi-domain alerts. ===")


if __name__ == "__main__":
    main()
