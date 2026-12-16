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
MEMORY_VERSION = 4  # Auto-resets memory for balanced multi-domain mode
MIN_SCORE = 76

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
}

# Applicant Profile (Used by the AI Mentor to give tailored advice)
USER_PROFILE = (
    "Ambitious 2nd-year undergraduate university student in Ethiopia with a 3.98 GPA. "
    "Builds mobile apps (Flutter/Dart) and Python/AI tools on GitHub, works as a private "
    "Math/Science/English tutor, and is fluent in Amharic & English (does NOT speak Afaan Oromoo). "
    "LOOKING FOR ALL HIGH-VALUE OPPORTUNITIES: "
    "1) Fully Funded Undergraduate (Bachelor's / BSc) degrees abroad (CS, IT, AI, STEM, or all fields) & Common App full-rides (NO Master's/PhD). "
    "2) Global Tech/AI hackathons, coding competitions, startup/innovation grants, remote internships (UN, tech, research), and funded youth summits. "
    "3) Student-friendly jobs & freelance gigs on Ethiojobs, Afriwork, LinkedIn, or Remote: Amharic/English Transcription, AI Data Annotation, Translation, Flutter/Tech, Tutoring, or Paid Internships."
)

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


def interleave_buckets(buckets):
    """Mixes items evenly across all categories so scholarships never crowd out tech/jobs."""
    mixed = []
    max_len = max((len(b) for b in buckets), default=0)
    for i in range(max_len):
        for b in buckets:
            if i < len(b):
                mixed.append(b[i])
    return mixed


# ==========================================
# BUCKET 1: BACHELOR'S DEGREES & COMMON APP
# ==========================================
def hunt_undergrad_and_commonapp():
    prompt = f"""
Today's date is {TODAY}.
Use Google Search to find NEW, currently open, 100% FREE / FULLY FUNDED BACHELOR'S (UNDERGRADUATE / BSc) degrees
for international / Ethiopian students (especially Computer Science, IT, AI, Engineering, STEM, or all fields)—including
Common App full-ride / fee-waiver universities, KAIST, Stipendium Hungaricum, Turkiye Burslari, MEXT Undergrad, NYU Abu Dhabi, etc.

STRICT EXCLUSIONS:
- NO Master's-only, NO PhD-only, NO Postdoc, NO programs requiring a completed Bachelor's degree!
- NO paid programs or registration fees.
- NO expired deadlines (must be after {TODAY} or rolling).

Return ONLY a valid JSON array of up to 5 distinct Bachelor's programs:
[
  {{
    "title": "Official Bachelor's scholarship or university name",
    "url": "Direct official URL",
    "source": "Bachelor's / Common App",
    "summary": "Degree level (Bachelor's), funding, eligibility, and deadline"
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
        print(f"[Undergrad/CommonApp Error] {e}")
    return []


# ==========================================
# BUCKET 2: TECH, HACKATHONS, INTERNSHIPS, GRANTS & LINKEDIN
# ==========================================
def hunt_tech_internships_grants_linkedin():
    prompt = f"""
Today's date is {TODAY}.
Use Google Search across the live web AND LinkedIn posts (site:linkedin.com/posts) to find NEW, currently open,
FREE / FUNDED / PAID opportunities open to current undergraduate students & young builders from Ethiopia:
1. Global Tech, AI, Software, or Innovation Hackathons & Coding Competitions (with prizes/funding)
2. Remote International Internships (UN, UNICEF, tech companies, research labs, global NGOs)
3. Youth Innovation Grants, Startup Seed Funding, Fellowships, or Fully Funded Youth Summits/Conferences

STRICT EXCLUSIONS:
- NO pay-to-attend conferences, NO registration/certificate fees.
- NO expired deadlines (must be after {TODAY} or rolling).

Return ONLY a valid JSON array of up to 6 distinct opportunities:
[
  {{
    "title": "Official Opportunity Name",
    "url": "Direct official URL",
    "source": "Tech / LinkedIn / Global Opportunity",
    "summary": "Type (Hackathon/Internship/Grant/Summit), benefits/pay, eligibility, and deadline"
  }}
]
"""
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
            return [i for i in items if isinstance(i, dict) and i.get("url")]
    except Exception as e:
        print(f"[Tech/Internships/LinkedIn Error] {e}")
    return []


# ==========================================
# BUCKET 3: ETHIOJOBS, AFRIWORK & TRANSCRIPTION HUNTER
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
3. Remote / Part-time / Entry-level / Student-friendly Tech, Mobile App (Flutter), IT, Data Entry, Tutoring, or Paid Internships

STRICT EXCLUSIONS:
- NO expired deadlines (deadline MUST be on or after {TODAY}).
- NO roles requiring a completed Bachelor's/Master's degree with 3+ years senior experience.

Return ONLY a valid JSON array of up to 6 distinct openings:
[
  {{
    "title": "Exact Job Title & Company",
    "url": "Direct job posting URL",
    "source": "Ethiojobs / Afriwork / Remote",
    "summary": "Role type (Remote/Part-time), requirements, pay if listed, and deadline"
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
# BUCKET 4: GLOBAL OPPORTUNITY PORTALS (RSS)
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


# ==========================================
# BUCKET 5: PUBLIC TELEGRAM CHANNELS (AFRIWORK, ETHIOJOBS & GLOBAL)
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
# AI DEEP BRAIN: MULTI-DOMAIN FILTER + PERSONAL MENTOR
# ==========================================
def deep_evaluate(item):
    page_text = fetch_page_text(item["url"])
    prompt = f"""
Today's date is {TODAY}.
You are a sharp Opportunity & Career Verification AI AND a candid personal mentor for this specific student:
USER PROFILE: {USER_PROFILE}

Analyze this candidate deeply across ALL valid categories (Bachelor's Degrees/Common App, Tech/AI Hackathons,
Remote Internships, Youth Grants/Summits, Fellowship/Competitions, AND Ethiojobs/Afriwork/Transcription/Translation/Tutoring gigs):

TITLE: {item['title']}
SOURCE: {item['source']}
URL: {item['url']}
SUMMARY: {item['summary']}
FULL WEBPAGE CONTENT:
{page_text if page_text else "[Webpage blocked scraping - judge strictly from summary and URL credibility]"}

STRICT NON-NEGOTIABLE RULES:
1. DEGREE LEVEL GATE (FOR SCHOLARSHIPS/DEGREES ONLY):
   - If this is a university degree scholarship, it MUST offer a Bachelor's / Undergraduate degree (BSc/BA).
   - If it is ONLY for Master's, MBA, PhD, Postdoc, or requires an already-completed Bachelor's degree -> SET "is_undergrad_eligible": false, "is_legit": false, "score": 0!
   - Non-degree opportunities (Hackathons, Tech Competitions, Remote Internships, Transcription/Translation/Flutter/Tutoring gigs, Grants, Youth Summits) ARE VALID as long as a current undergraduate student can apply!
2. SCAM & FEE SHIELD:
   - Immediately reject (is_legit: false, score: 0) if there is ANY registration/membership/certificate fee, personal bank transfer, or "first-payment first-confirmation" trap.
3. DEADLINE & LANGUAGE CHECK:
   - Reject if deadline passed (before {TODAY}) or marked CLOSED.
   - Reject jobs requiring languages other than Amharic/English (e.g. reject Chinese-only, Afaan Oromoo-only, Somali-only, Tigrinya-only) or female-only restrictions.
4. PERSONAL MENTOR ADVICE (CRITICAL):
   - Write "mentor_advice_amharic" in natural, supportive Amharic advising the user directly!
   - Tell him clearly whether he should prioritize it and why it fits his skills (3.98 GPA, Flutter/AI/Python, Amharic/English, Tutoring) or how to approach it.

SCORING (0-100):
- 90-100: Top-tier match (Fully Funded Bachelor's/Common App full-ride, direct Amharic/English Transcription/AI Data job, remote Flutter/Tech internship, or major global tech hackathon/grant)
- 76-89: Strong undergraduate-eligible opportunity, competition, fellowship, summit, or student-friendly gig
- <76: Master's/PhD-only, irrelevant senior corporate job (e.g. Store Keeper, Senior Accountant, Veterinary Manager), or weak value

Return ONLY a valid JSON object:
{{
  "is_legit": true/false,
  "is_undergrad_eligible": true/false,
  "degree_level": "Bachelor's / Undergraduate | Open to Undergrads (Tech/Job/Hackathon/Grant/Internship) | Master's/PhD Only",
  "score": 0-100,
  "verdict_badge": "🔥 100% ሞክረው (Top Priority) | ⭐ አሪፍ ዕድል (Worth Trying) | 🛡 ጥሩ Backup",
  "category": "Bachelor's / Common App | Tech / Hackathon | Remote Internship | Transcription / Language | Ethiojobs / Afriwork | Grant / Summit",
  "official_title": "Clean, punchy title",
  "funding": "100% Fully Funded / Salary / Pay Rate / Cash Prize / Paid Internship",
  "deadline": "YYYY-MM-DD or Rolling",
  "eligibility": "Short clear eligibility note",
  "scam_check": "ነፃ እና በችሎታ (Verified Free & Merit-Based)",
  "amharic_brief": "ግልጽ እና አጭር የአማርኛ ማብራሪያ (1-2 ዓረፍተ ነገር)",
  "mentor_advice_amharic": "ለአንተ በግል የተዘጋጀ የሜንቶር ምክር በአማርኛ (2-3 ዓረፍተ ነገር — ይሄን ብትሞክር ለምን አሪፍ እንደሆነና እንዴት እንደምትቀርበው)",
  "action_steps": "Exact first step or documents needed"
}}
"""
    try:
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.15),
        )
        result = extract_json(response.text)
        if isinstance(result, dict):
            return result
    except Exception as e:
        print(f"[AI Eval Error] {item['url']}: {e}")
    return None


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
            print(f"[Telegram API Error] {r.text}")
    except Exception as e:
        print(f"[Telegram Send Error] {e}")


def format_telegram_alert(item, ev):
    score = int(ev.get("score", 0))
    verdict = html.escape(str(ev.get("verdict_badge") or ("🔥 100% ሞክረው" if score >= 90 else "⭐ አሪፍ ዕድል")))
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
        f"👇 <i>ለማመልከት ከታች ያለውን ቁልፍ ተጫን</i>"
    )


# ==========================================
# DELIVERY 2: AUTO-UPDATING GITHUB DASHBOARD
# ==========================================
def update_readme(history):
    lines = [
        "# 🚀 MeritRadar AI — Autonomous Multi-Domain Opportunity, Job & Scam-Shield Agent",
        "",
        "An autonomous AI agent built with **Python**, **Gemini 3.5 Flash-Lite + Live Google Search Grounding**, "
        "and **GitHub Actions**. Every 6 hours, it scans **Bachelor's scholarships & Common App**, **Tech/AI hackathons**, "
        "**Remote internships & grants**, **LinkedIn**, **Ethiojobs**, **Afriwork**, and live Telegram channels, "
        "blocks pay-to-play scams and Master's/PhD mismatches, and delivers personalized mentor recommendations to Telegram.",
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
    print(f"=== MeritRadar AI v4 (Multi-Domain + Bachelor's Only + Mentor) Starting ({TODAY}) ===")
    seen_data = load_seen()
    seen_ids = set(seen_data["ids"])

    # Collect from all 5 buckets and interleave evenly
    b1_undergrad = hunt_undergrad_and_commonapp()
    b2_tech_global = hunt_tech_internships_grants_linkedin()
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

    print(f"Collected {len(all_candidates)} total | {len(fresh)} brand-new candidates across all domains.")

    MAX_EVAL_PER_RUN = 24
    gems_found = 0

    for item in fresh[:MAX_EVAL_PER_RUN]:
        print(f"Evaluating [{item['source']}]: {item['title'][:60]}...")
        ev = deep_evaluate(item)
        if not ev:
            continue

        seen_data["ids"].append(item["uid"])
        is_legit = to_bool(ev.get("is_legit", False))
        is_undergrad = to_bool(ev.get("is_undergrad_eligible", False))
        deg_level = str(ev.get("degree_level", "")).lower()
        score = int(ev.get("score", 0))

        # Hard safety gate: block Master's/PhD-only degrees while allowing all non-degree tech/jobs/grants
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
            print(f"  ✅ DELIVERED ({score}/100)")
        else:
            print(f"  ❌ Filtered out (legit={is_legit}, undergrad={is_undergrad}, score={score})")

        time.sleep(2.5)

    save_seen(seen_data)
    update_readme(seen_data["history"])
    print(f"=== Done! Delivered {gems_found} verified multi-domain alerts. ===")


if __name__ == "__main__":
    main()
