import datetime
import hashlib
import html
import json
import os
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
import requests

# ==================== CONFIGURATION ====================
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
TELEGRAM_BOT_TOKEN = (
    os.environ.get("TELEGRAM_BOT_TOKEN")
    or os.environ.get("TELEGRAM_TOKEN")
    or os.environ.get("BOT_TOKEN")
    or ""
).strip()
TELEGRAM_CHAT_ID = (
    os.environ.get("TELEGRAM_CHAT_ID")
    or os.environ.get("CHAT_ID")
    or ""
).strip()

GEMINI_MODELS = [
    os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
    "gemini-2.5-flash",
    "gemini-2.0-flash",
]

SEEN_FILE = "seen.json"
MAX_NEW_ALERTS_PER_RUN = 6
MIN_SCORE = 75
HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 15; Pixel 8) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    )
}

# ==================== STUDENT-ONLY SEARCH & SOURCES ====================
STUDENT_SEARCH_QUERIES = [
    ("Bachelor's / Common App", '"undergraduate scholarship" Ethiopia 2027 "fully funded" -masters -phd -guide -stories'),
    ("Bachelor's / Common App", '("Stipendium Hungaricum" OR "MEXT" OR "Turkiye Burslari" OR "KAIST") undergraduate 2027'),
    ("Tech / Hackathon", '"student hackathon" (AI OR Flutter OR Python) 2027 online free -startup -"registered company"'),
    ("Tech / Hackathon", '"undergraduate" (hackathon OR "coding competition" OR "micro-grant") 2027 international free'),
    ("Remote Intern / Job", '("Flutter intern" OR "mobile developer intern") remote 2027 -hybrid -onsite -senior'),
    ("Grant / Summit", '("youth summit" OR "undergraduate exchange") 2027 "fully funded" Ethiopia -masters'),
]

RSS_FEEDS = [
    ("Opportunity Desk", "https://opportunitydesk.org/feed/"),
    ("Opportunities For Youth", "https://opportunitiesforyouth.org/feed/"),
]

DEFAULT_TG_CHANNELS = [
    "ethiojobs",
    "afriworket",
    "scholarshipopportunities",
]

# ==================== HARD PRE-FILTER BLOCKLIST ====================
BLOCKED_KEYWORDS = [
    # Registered company / Startup-only traps
    "legally registered company",
    "legally registered in",
    "registered in africa",
    "registered business",
    "registered company",
    "unregistered ventures",
    "informal projects are not eligible",
    "past mvp",
    "earning revenue",
    "revenue or traction",
    "documented user traction",
    "for startups only",
    "incorporated company",
    "seed stage",
    "series a",
    "early-stage startups with revenue",
    "smes only",
    "gsma innovation fund",
    "venture-building",
    "for africa’s founders",
    "for africa's founders",
    # Non-application articles, guides, listicles
    "stories families should understand",
    "internships guide",
    "scholarship guide",
    "career guide",
    "how to get a scholarship",
    "top 10 scholarships",
    "best internships for",
    "everything you need to know about",
    "curated scholarships listing",
    "platform update",
    # Graduate / Senior level
    "master's only",
    "masters only",
    "master's degree required",
    "bachelor's degree required",
    "phd only",
    "doctoral",
    "postdoc",
    "postgraduate only",
    "senior flutter",
    "senior developer",
    "staff engineer",
    "principal engineer",
    "5+ years",
    "4+ years",
    "3+ years experience",
    # Paid / Fee / Scam traps
    "iapwe",
    "membership fee",
    "registration fee required",
    "pay to apply",
    "tuition fee required",
    # Strict non-Ethiopia regional blocks
    "eu citizens only",
    "us citizens only",
    "uk residents only",
    "asean citizens only",
    "nigerian citizens only",
    "kenyan citizens only",
]

# ==================== STRICT STUDENT-ONLY AI PROMPT ====================
STUDENT_EVAL_PROMPT = """
You are MeritRadar AI, a strict opportunity verifier for Natnael Feyera:
- Citizenship & Location: Ethiopian citizen living in Addis Ababa, Ethiopia.
- Education: 2nd-year undergraduate student at Addis Ababa Science and Technology University (AASTU), 3.98/4.00 CGPA, graduated Gelan Boys Boarding Secondary School (509.24/600 ESSLCE).
- Status: Independent SOLO undergraduate student. He has NO legally registered company, NO business license, NO startup revenue, and NO completed Bachelor's degree yet.
- Skills & Projects: Flutter, Dart, Riverpod, Python, REST APIs, GitHub Actions, Android APK static security (DroidAudit), FaydaFix (KAMA Project Flutter prototype), MeritRadar AI, private tutoring (Math/Science/English), Amharic/English translation & transcription, Red Cross & AASTU Charity Club leadership.

Today's date (UTC): {today}

HARD REJECT RULES (Return {{"keep": false, "reason": "..."}} IMMEDIATELY if ANY apply):
1. COMPANY / STARTUP ONLY: Requires a legally registered company, business registration, revenue, paying customers, or past-MVP market traction, or disqualifies unregistered/informal student projects.
2. NOT A DIRECT APPLICATION: It is a news article, YouTube video, Forbes story, Coursera/blog guide, "top N" listicle, or roundup with no single direct open application.
3. WRONG LEVEL: Requires a completed Bachelor's degree, Master's, PhD, Postdoc, or 2+ years of full-time work experience.
4. LOCATION OR CITIZENSHIP BLOCK: Requires on-site or hybrid work outside Ethiopia, OR restricts to EU/US/UK/ASEAN/specific country citizens excluding Ethiopia. NEVER guess Ethiopia is a member of an organization (like IsDB or Commonwealth) unless explicitly stated in the text.
5. FEES OR SCAMS: Charges an application fee, membership fee, or is a known paywall/scam (e.g., IAPWE).
6. PARTIAL TINY SCHOLARSHIP: Reject tiny partial discounts (e.g., $2,000 off $40,000 tuition) that are not realistic full-ride or major funding.
7. EXPIRED: Deadline is earlier than {today}.

APPROVE ({{"keep": true}}) ONLY IF IT IS:
- A 100% free, merit-based fully funded undergraduate scholarship, exchange, or youth summit open to Ethiopian students.
- A student hackathon, coding contest, or student micro-grant explicitly open to individual students, solo builders, or unregistered prototype projects.
- A genuine remote entry-level/student internship or freelance gig in Flutter, Dart, Python, AI, tutoring, or Amharic/English translation open from Ethiopia.

RETURN STRICT JSON ONLY with these exact keys:
{{
  "keep": true or false,
  "reason": "short reason if rejected",
  "score": integer 0 to 100,
  "category": "Bachelor's / Common App" | "Tech / Hackathon" | "Remote Intern / Job" | "Transcription / Language" | "Grant / Summit",
  "title": "Clean concise opportunity title",
  "amharic_summary": "1-2 short natural Amharic sentences explaining the opportunity",
  "amharic_advice": "1-2 short natural Amharic sentences tailored to Natnael (3.98 GPA, Flutter/Python, FaydaFix, DroidAudit, MeritRadar AI, Red Cross)",
  "level": "Bachelor's / Undergraduate" | "Student / Solo Builder" | "Junior / Intern",
  "funding": "e.g., Fully Funded (Tuition, stipend, airfare) or Cash Prize or Paid Remote",
  "deadline": "YYYY-MM-DD if exact date is known, otherwise 'Rolling'",
  "eligibility": "1 short English sentence stating exact eligibility for Ethiopian undergrads",
  "next_step": "1 short concrete English action step",
  "proposal": "2-3 short, plain, human-sounding English sentences Natnael can send if applying. Never use AI buzzwords like 'modern software stacks', 'cutting-edge', 'leverage', 'passionate', or 'scale technological solutions'. Leave empty string if it is a formal scholarship portal."
}}

OPPORTUNITY DATA:
Source: {source}
Category Hint: {cat_hint}
Title: {title}
URL: {url}
Content Snippet:
{content}
"""


# ==================== STATE MANAGEMENT ====================
def make_id(url: str) -> str:
    return hashlib.md5(url.encode("utf-8")).hexdigest()[:10]


def normalize_title(title: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()
    return cleaned[:60]


def load_state() -> dict:
    default = {
        "seen_urls": [],
        "opportunities": [],
        "saved_ids": [],
        "applied_ids": [],
        "channels": list(DEFAULT_TG_CHANNELS),
        "last_update_id": 0,
        "reminded": {},
    }
    if not os.path.exists(SEEN_FILE):
        return default
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            default["seen_urls"] = data
            return default
        if isinstance(data, dict):
            default["seen_urls"] = list(
                set(data.get("seen_urls") or data.get("seen") or [])
            )
            default["opportunities"] = data.get("opportunities") or data.get("items") or []
            default["saved_ids"] = list(
                set(data.get("saved_ids") or data.get("saved") or [])
            )
            default["applied_ids"] = list(
                set(data.get("applied_ids") or data.get("applied") or [])
            )
            ch = data.get("channels") or data.get("telegram_channels")
            if isinstance(ch, list) and ch:
                default["channels"] = ch
            default["last_update_id"] = int(data.get("last_update_id") or 0)
            default["reminded"] = data.get("reminded") or {}
    except Exception as e:
        print(f"[WARN] Could not parse {SEEN_FILE}: {e}")
    return default


def save_state(state: dict) -> None:
    state["seen_urls"] = state["seen_urls"][-2500:]
    state["opportunities"] = state["opportunities"][-150:]
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


# ==================== TEXT & PAGE HELPERS ====================
def strip_html(raw: str) -> str:
    if not raw:
        return ""
    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def fetch_page_text(url: str, max_chars: int = 2800) -> str:
    """Fetch page text so hidden eligibility rules (like 'registered company') are caught."""
    if not url or "news.google.com/rss/articles" in url:
        return ""
    try:
        resp = requests.get(url, headers=HTTP_HEADERS, timeout=7, allow_redirects=True)
        if resp.status_code == 200 and "text/html" in resp.headers.get("Content-Type", ""):
            return strip_html(resp.text)[:max_chars]
    except Exception:
        pass
    return ""


def passes_student_prefilter(title: str, text: str, url: str = "") -> bool:
    low_title = (title or "").lower()
    low_url = (url or "").lower()

    # Block YouTube links and numeric listicle articles ("7 Best...", "70+ Scholarships...")
    if "youtu.be" in low_url or "youtube.com" in low_url:
        print(f"  [BLOCKED YouTube] {title[:70]}")
        return False
    if re.search(r"\b\d+\+?\s+(best|top|fully funded|scholarships|opportunities|college)\b", low_title):
        print(f"  [BLOCKED listicle] {title[:70]}")
        return False

    combined = f"{title} {text}".lower()
    for bad in BLOCKED_KEYWORDS:
        if bad in combined:
            print(f"  [BLOCKED by pre-filter '{bad}'] {title[:70]}")
            return False
    return True


def is_expired(deadline_str: str) -> bool:
    if not deadline_str or not re.match(r"^\d{4}-\d{2}-\d{2}$", deadline_str.strip()):
        return False
    try:
        d = datetime.date.fromisoformat(deadline_str.strip())
        return d < datetime.datetime.now(datetime.timezone.utc).date()
    except ValueError:
        return False


# ==================== DATA COLLECTORS ====================
def fetch_google_news() -> list:
    items = []
    for cat_hint, query in STUDENT_SEARCH_QUERIES:
        url = (
            "https://news.google.com/rss/search?q="
            + urllib.parse.quote(query)
            + "&hl=en-US&gl=US&ceid=US:en"
        )
        try:
            r = requests.get(url, headers=HTTP_HEADERS, timeout=10)
            root = ET.fromstring(r.content)
            for item in root.findall(".//item")[:5]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                desc = strip_html(item.findtext("description") or "")
                if title and link:
                    items.append({
                        "title": title,
                        "url": link,
                        "content": desc,
                        "source": f"Web Search ({cat_hint})",
                        "cat_hint": cat_hint,
                    })
        except Exception as e:
            print(f"[WARN] Google News error for {cat_hint}: {e}")
    return items


def fetch_rss_feeds() -> list:
    items = []
    for source_name, feed_url in RSS_FEEDS:
        try:
            r = requests.get(feed_url, headers=HTTP_HEADERS, timeout=10)
            root = ET.fromstring(r.content)
            for item in root.findall(".//item")[:8]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                desc = strip_html(item.findtext("description") or "")
                if title and link:
                    items.append({
                        "title": title,
                        "url": link,
                        "content": desc,
                        "source": source_name,
                        "cat_hint": "Scholarship / Tech / Grant",
                    })
        except Exception as e:
            print(f"[WARN] RSS error ({source_name}): {e}")
    return items


def fetch_remotive() -> list:
    items = []
    try:
        r = requests.get(
            "https://remotive.com/api/remote-jobs?category=software-dev&limit=25",
            headers=HTTP_HEADERS,
            timeout=10,
        )
        jobs = r.json().get("jobs", [])
        for job in jobs:
            title = job.get("title", "")
            low_title = title.lower()
            if not any(k in low_title for k in ["intern", "junior", "entry", "flutter", "mobile", "dart"]):
                continue
            if any(k in low_title for k in ["senior", "lead", "staff", "principal", "manager"]):
                continue
            loc = (job.get("candidate_required_location") or "").lower()
            if loc and not any(w in loc for w in ["worldwide", "anywhere", "africa", "emea", "global"]):
                continue
            items.append({
                "title": f"{title} at {job.get('company_name', 'Company')}",
                "url": job.get("url", ""),
                "content": f"Location: {job.get('candidate_required_location')} | Salary: {job.get('salary')} | "
                           + strip_html(job.get("description", ""))[:1800],
                "source": "Remotive",
                "cat_hint": "Remote Intern / Job",
            })
    except Exception as e:
        print(f"[WARN] Remotive error: {e}")
    return items


def fetch_telegram_channels(channels: list) -> list:
    items = []
    for ch in channels:
        ch_clean = ch.lstrip("@").strip()
        if not ch_clean:
            continue
        url = f"https://t.me/s/{ch_clean}"
        try:
            r = requests.get(url, headers=HTTP_HEADERS, timeout=10)
            if r.status_code != 200:
                continue
            blocks = re.findall(
                r'data-post="([^"]+)"[^>]*>.*?<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>',
                r.text,
                flags=re.S,
            )
            for post_id, raw_msg in blocks[-5:]:
                text = strip_html(raw_msg)
                if len(text) < 40:
                    continue
                first_line = text.split("\n")[0][:110]
                items.append({
                    "title": first_line,
                    "url": f"https://t.me/{post_id}",
                    "content": text[:1800],
                    "source": f"Telegram @{ch_clean}",
                    "cat_hint": "Local / Remote Opportunity",
                })
        except Exception as e:
            print(f"[WARN] Telegram scrape error (@{ch_clean}): {e}")
    return items


# ==================== GEMINI EVALUATOR ====================
def evaluate_with_gemini(item: dict) -> dict | None:
    if not GEMINI_API_KEY:
        print("[ERROR] GEMINI_API_KEY is missing.")
        return None

    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    prompt = STUDENT_EVAL_PROMPT.format(
        today=today,
        source=item["source"],
        cat_hint=item["cat_hint"],
        title=item["title"],
        url=item["url"],
        content=item["content"][:3000],
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }

    for model in GEMINI_MODELS:
        if not model:
            continue
        endpoint = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent?key={GEMINI_API_KEY}"
        )
        try:
            resp = requests.post(endpoint, json=payload, timeout=30)
            if resp.status_code == 404:
                continue
            if resp.status_code == 429:
                time.sleep(4)
                continue
            resp.raise_for_status()
            data = resp.json()
            text = (
                data.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
            )
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.S)
            return json.loads(text)
        except Exception as e:
            print(f"[WARN] Gemini error on {model}: {e}")
    return None


# ==================== TELEGRAM BOT HELPERS ====================
def tg_api(method: str, payload: dict) -> dict:
    if not TELEGRAM_BOT_TOKEN:
        return {}
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}"
    try:
        r = requests.post(url, json=payload, timeout=15)
        return r.json()
    except Exception as e:
        print(f"[WARN] Telegram API {method} failed: {e}")
        return {}


def build_gcal_link(title: str, deadline: str, apply_url: str) -> str:
    if not deadline or not re.match(r"^\d{4}-\d{2}-\d{2}$", deadline):
        return ""
    d_compact = deadline.replace("-", "")
    params = urllib.parse.urlencode({
        "action": "TEMPLATE",
        "text": f"Deadline: {title}",
        "dates": f"{d_compact}/{d_compact}",
        "details": f"MeritRadar AI Application Link: {apply_url}",
    })
    return f"https://calendar.google.com/calendar/render?{params}"


def send_opportunity_card(opp: dict) -> None:
    if not TELEGRAM_CHAT_ID:
        return

    score = int(opp.get("score", 0))
    badge = (
        f"🔥 <b>100% ሞክረው (Top Priority) • {score}/100</b>"
        if score >= 85
        else f"⭐ <b>አሪፍ ዕድል (Worth Trying) • {score}/100</b>"
    )

    title = html.escape(opp["title"])
    category = html.escape(opp["category"])
    source = html.escape(opp["source"])
    am_sum = html.escape(opp["amharic_summary"])
    am_adv = html.escape(opp["amharic_advice"])
    level = html.escape(opp["level"])
    funding = html.escape(opp["funding"])
    deadline = html.escape(opp["deadline"])
    elig = html.escape(opp["eligibility"])
    next_step = html.escape(opp["next_step"])
    proposal = (opp.get("proposal") or "").strip()

    msg = (
        f"{badge}\n"
        f"🗂️ {category} | 📡 <i>{source}</i>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🎯 <b>{title}</b>\n\n"
        f"🇪🇹 <b>በአጭሩ:-</b> {am_sum}\n\n"
        f"<blockquote>🧠 <b>የAI ምክር ለአንተ:-</b>\n{am_adv}</blockquote>\n\n"
        f"🎓 <b>ደረጃ:</b> {level}\n"
        f"💰 <b>ክፍያ / Funding:</b> {funding}\n"
        f"⏳ <b>ቀነ-ገደብ:</b> <code>{deadline}</code>\n"
        f"🌍 <b>መስፈርት:</b> {elig}\n"
        f"🛡️ <b>ማረጋገጫ:</b> ነፃ እና በችሎታ (Student Verified)\n\n"
        f"📋 <b>ቀጣይ እርምጃ:</b>\n{next_step}\n"
    )

    if proposal:
        msg += f"\n✍️ <b>ዝግጁ Proposal (Copy &amp; Paste):</b>\n<code>{html.escape(proposal)}</code>\n"

    msg += "\n👇 <i>ለማመልከት፣ Calendar ላይ ለማስቀመጥ ወይም Save ለማድረግ ከታች ያሉትን ቁልፎች ተጠቀም</i>"

    row1 = [{"text": "🚀 Apply / ገጹን ክፈት", "url": opp["url"]}]
    gcal = build_gcal_link(opp["title"], opp["deadline"], opp["url"])
    if gcal:
        row1.append({"text": "📅 Calendar", "url": gcal})

    row2 = [
        {"text": "📌 Save", "callback_data": f"save:{opp['id']}"},
        {"text": "✅ Applied", "callback_data": f"applied:{opp['id']}"},
    ]

    tg_api("sendMessage", {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": msg,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "reply_markup": {"inline_keyboard": [row1, row2]},
    })


def process_telegram_updates(state: dict) -> None:
    if not TELEGRAM_BOT_TOKEN:
        return
    res = tg_api("getUpdates", {"offset": state["last_update_id"] + 1, "timeout": 1})
    updates = res.get("result", [])
    if not updates:
        return

    opp_map = {o["id"]: o for o in state["opportunities"]}

    for upd in updates:
        state["last_update_id"] = max(state["last_update_id"], upd.get("update_id", 0))

        cb = upd.get("callback_query")
        if cb:
            data = cb.get("data", "")
            cb_id = cb.get("id")
            if data.startswith("save:"):
                oid = data.split(":", 1)[1]
                if oid not in state["saved_ids"]:
                    state["saved_ids"].append(oid)
                tg_api("answerCallbackQuery", {
                    "callback_query_id": cb_id,
                    "text": "📌 Saved! ቀነ-ገደቡ ሲቀርብ አስታውስሃለሁ።",
                })
            elif data.startswith("applied:"):
                oid = data.split(":", 1)[1]
                if oid not in state["applied_ids"]:
                    state["applied_ids"].append(oid)
                tg_api("answerCallbackQuery", {
                    "callback_query_id": cb_id,
                    "text": "✅ Applied ተብሎ ተመዝግቧል! መልካም ዕድል ናቲ!",
                })
            continue

        msg = upd.get("message") or {}
        text = (msg.get("text") or "").strip()
        chat_id = str(msg.get("chat", {}).get("id", ""))
        if not text or (TELEGRAM_CHAT_ID and chat_id != TELEGRAM_CHAT_ID):
            continue

        if text.startswith("/add "):
            ch = text.split(" ", 1)[1].strip().lstrip("@")
            if ch and ch not in state["channels"]:
                state["channels"].append(ch)
            tg_api("sendMessage", {"chat_id": chat_id, "text": f"✅ @{ch} ወደ ዝርዝሩ ተጨምሯል።"})
        elif text.startswith("/remove "):
            ch = text.split(" ", 1)[1].strip().lstrip("@")
            state["channels"] = [c for c in state["channels"] if c != ch]
            tg_api("sendMessage", {"chat_id": chat_id, "text": f"🗑️ @{ch} ከዝርዝሩ ተወግዷል።"})
        elif text == "/channels":
            lst = "\n".join(f"• @{c}" for c in state["channels"]) or "ምንም ቻናል የለም"
            tg_api("sendMessage", {"chat_id": chat_id, "text": f"📡 የሚፈተሹ ቻናሎች:\n{lst}"})
        elif text == "/saved":
            lines = []
            for oid in state["saved_ids"]:
                o = opp_map.get(oid)
                if o:
                    status = "✅" if oid in state["applied_ids"] else "📌"
                    lines.append(f"{status} {o['title']} ({o['deadline']})\n{o['url']}")
            reply = "\n\n".join(lines) if lines else "እስካሁን Save የተደረገ ዕድል የለም።"
            tg_api("sendMessage", {
                "chat_id": chat_id,
                "text": reply,
                "disable_web_page_preview": True,
            })


def send_deadline_reminders(state: dict) -> None:
    if not TELEGRAM_CHAT_ID:
        return
    today = datetime.datetime.now(datetime.timezone.utc).date()
    opp_map = {o["id"]: o for o in state["opportunities"]}

    for oid in state["saved_ids"]:
        if oid in state["applied_ids"]:
            continue
        opp = opp_map.get(oid)
        if not opp:
            continue
        dl = opp.get("deadline", "")
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", dl):
            continue
        days_left = (datetime.date.fromisoformat(dl) - today).days
        if days_left in (7, 1, 0):
            key = f"{oid}_{days_left}d"
            if state["reminded"].get(key):
                continue
            label = "7 ቀን" if days_left == 7 else "24 ሰዓት"
            tg_api("sendMessage", {
                "chat_id": TELEGRAM_CHAT_ID,
                "text": (
                    f"⏰ <b>የቀነ-ገደብ ማስታወሻ ({label} ቀረው!)</b>\n\n"
                    f"🎯 <b>{html.escape(opp['title'])}</b>\n"
                    f"⏳ Deadline: <code>{dl}</code>\n"
                    f"🔗 {opp['url']}"
                ),
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            })
            state["reminded"][key] = True


# ==================== DASHBOARD & README GENERATORS ====================
def generate_dashboard(state: dict) -> None:
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    opps = list(reversed(state["opportunities"]))
    saved_set = set(state["saved_ids"])
    applied_set = set(state["applied_ids"])

    for o in opps:
        o["is_saved"] = o["id"] in saved_set
        o["is_applied"] = o["id"] in applied_set

    safe_json = json.dumps(opps, ensure_ascii=False).replace("</", "<\\/")

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>MeritRadar AI — Student Opportunity Dashboard</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
    body {{ background: #0b1120; color: #e2e8f0; padding: 20px 14px 48px; }}
    .wrap {{ max-width: 820px; margin: 0 auto; }}
    h1 {{ font-size: 1.75rem; color: #f8fafc; margin-bottom: 6px; }}
    .sub {{ color: #94a3b8; font-size: 0.95rem; line-height: 1.45; margin-bottom: 20px; }}
    .stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin-bottom: 20px; }}
    .stat {{ background: #111b2e; border: 1px solid #1e293b; border-radius: 14px; padding: 14px; }}
    .stat .val {{ font-size: 1.35rem; font-weight: 700; color: #38bdf8; margin-bottom: 4px; }}
    .stat .lbl {{ font-size: 0.82rem; color: #94a3b8; }}
    .search {{ width: 100%; background: #111b2e; border: 1px solid #263449; border-radius: 12px; padding: 12px 14px; color: #f8fafc; font-size: 0.95rem; margin-bottom: 12px; outline: none; }}
    .filters {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 20px; }}
    .pill {{ background: #162238; color: #cbd5e1; border: 1px solid #263449; padding: 7px 14px; border-radius: 999px; font-size: 0.85rem; cursor: pointer; }}
    .pill.active {{ background: #38bdf8; color: #0b1120; font-weight: 700; border-color: #38bdf8; }}
    .card {{ background: #111b2e; border: 1px solid #1e293b; border-radius: 16px; padding: 16px; margin-bottom: 14px; }}
    .top {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 10px; }}
    .tag {{ background: #122d42; color: #38bdf8; font-size: 0.78rem; font-weight: 600; padding: 4px 10px; border-radius: 999px; }}
    .score {{ background: #0f3529; color: #34d399; font-size: 0.78rem; font-weight: 700; padding: 4px 10px; border-radius: 999px; }}
    .title {{ font-size: 1.08rem; font-weight: 700; color: #f8fafc; margin-bottom: 8px; line-height: 1.35; }}
    .meta {{ font-size: 0.88rem; color: #cbd5e1; margin-bottom: 5px; }}
    .advice {{ background: #0d1627; border-left: 3px solid #38bdf8; border-radius: 8px; padding: 10px 12px; margin: 12px 0; font-size: 0.88rem; line-height: 1.45; color: #e2e8f0; }}
    .btn {{ display: block; width: 100%; text-align: center; text-decoration: none; background: #38bdf8; color: #0b1120; font-weight: 700; padding: 11px; border-radius: 10px; font-size: 0.92rem; }}
    .empty {{ text-align: center; color: #94a3b8; padding: 30px 10px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>🚀 MeritRadar AI</h1>
    <p class="sub">Autonomous Undergraduate Scholarships, Student Hackathons, Remote Internships &amp; Scam-Shield Radar — Built by Natnael Feyera</p>
    <div class="stats">
      <div class="stat"><div class="val">{len(opps)}</div><div class="lbl">Verified Student Opportunities</div></div>
      <div class="stat"><div class="val">{len(saved_set)}</div><div class="lbl">Saved for Deadlines</div></div>
      <div class="stat"><div class="val">{len(applied_set)}</div><div class="lbl">Applied</div></div>
      <div class="stat"><div class="val" style="font-size:1rem">{now_utc}</div><div class="lbl">Last Autonomous Scan</div></div>
    </div>
    <input id="q" class="search" type="text" placeholder="Search scholarships, Flutter, hackathons, countries..." />
    <div class="filters">
      <button class="pill active" data-f="all">All</button>
      <button class="pill" data-f="bachelor">Bachelor's</button>
      <button class="pill" data-f="tech">Tech</button>
      <button class="pill" data-f="job">Jobs</button>
      <button class="pill" data-f="saved">Saved</button>
    </div>
    <div id="list"></div>
  </div>
  <script>
    const DATA = {safe_json};
    let activeFilter = "all";
    const listEl = document.getElementById("list");
    const qEl = document.getElementById("q");

    function esc(s) {{
      return String(s || "").replace(/[&<>"']/g, m => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[m]));
    }}

    function render() {{
      const q = qEl.value.trim().toLowerCase();
      const filtered = DATA.filter(o => {{
        const cat = (o.category || "").toLowerCase();
        if (activeFilter === "bachelor" && !(cat.includes("bachelor") || cat.includes("grant") || cat.includes("summit"))) return false;
        if (activeFilter === "tech" && !cat.includes("tech") && !cat.includes("hackathon")) return false;
        if (activeFilter === "job" && !(cat.includes("job") || cat.includes("intern") || cat.includes("transcription"))) return false;
        if (activeFilter === "saved" && !o.is_saved) return false;
        if (q) {{
          const hay = (o.title + " " + o.category + " " + o.funding + " " + o.amharic_advice + " " + o.eligibility).toLowerCase();
          if (!hay.includes(q)) return false;
        }}
        return true;
      }});

      if (!filtered.length) {{
        listEl.innerHTML = '<div class="empty">No matching student opportunities yet.</div>';
        return;
      }}

      listEl.innerHTML = filtered.map(o => `
        <div class="card">
          <div class="top">
            <span class="tag">${{esc(o.category)}}</span>
            <span class="score">${{esc(o.score)}}/100</span>
          </div>
          <div class="title">${{esc(o.title)}}</div>
          <div class="meta">💰 <b>Funding/Pay:</b> ${{esc(o.funding)}}</div>
          <div class="meta">⏳ <b>Deadline:</b> ${{esc(o.deadline)}}</div>
          <div class="advice">🧠 ${{esc(o.amharic_advice)}}</div>
          <a class="btn" href="${{esc(o.url)}}" target="_blank" rel="noopener">🚀 Apply</a>
        </div>
      `).join("");
    }}

    document.querySelectorAll(".pill").forEach(btn => {{
      btn.addEventListener("click", () => {{
        document.querySelectorAll(".pill").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        activeFilter = btn.dataset.f;
        render();
      }});
    }});
    qEl.addEventListener("input", render);
    render();
  </script>
</body>
</html>
"""
    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html_doc)


def generate_readme(state: dict) -> None:
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    recent = list(reversed(state["opportunities"]))[:15]
    rows = "\n".join(
        f"| {o['category']} | [{o['title'].replace('|', '-')}]({o['url']}) | {o['funding']} | {o['deadline']} | {o['score']}/100 |"
        for o in recent
    )
    readme = (
        f"# 🚀 MeritRadar AI (Student-Only Edition)\n\n"
        f"Autonomous undergraduate scholarship, student hackathon, and remote internship tracker built by **Natnael Feyera**.\n\n"
        f"- **Live Dashboard:** https://natifeyera16-byte.github.io/MeritRadar-AI/\n"
        f"- **Last Autonomous Scan:** `{now_utc}`\n"
        f"- **Verified Student Opportunities:** `{len(state['opportunities'])}`\n\n"
        f"## Latest Verified Opportunities\n\n"
        f"| Category | Opportunity | Funding / Pay | Deadline | Score |\n"
        f"|---|---|---|---|---|\n"
        f"{rows}\n"
    )
    with open("README.md", "w", encoding="utf-8") as f:
        f.write(readme)


# ==================== MAIN AUTONOMOUS LOOP ====================
def main() -> None:
    print("🚀 MeritRadar AI v9 (Student-Only Shield) starting...")
    state = load_state()

    # 1. Process Telegram commands & button clicks
    process_telegram_updates(state)

    # 2. Send 7-day / 24-hour deadline reminders
    send_deadline_reminders(state)

    # 3. Collect raw candidates
    candidates = []
    candidates.extend(fetch_google_news())
    candidates.extend(fetch_rss_feeds())
    candidates.extend(fetch_remotive())
    candidates.extend(fetch_telegram_channels(state["channels"]))
    print(f"📡 Collected {len(candidates)} raw candidates.")

    seen_set = set(state["seen_urls"])
    seen_titles = {normalize_title(o.get("title", "")) for o in state["opportunities"]}
    sent_count = 0

    for item in candidates:
        if sent_count >= MAX_NEW_ALERTS_PER_RUN:
            break

        url = item.get("url", "").strip()
        raw_norm_title = normalize_title(item.get("title", ""))
        if not url or url in seen_set or raw_norm_title in seen_titles:
            continue

        # Mark as seen immediately so rejected items are never re-scanned
        seen_set.add(url)
        state["seen_urls"].append(url)

        # Quick title + snippet + URL pre-filter
        if not passes_student_prefilter(item["title"], item["content"], url):
            continue

        # Deep page text fetch to catch hidden startup/company/citizenship blocks
        page_text = fetch_page_text(url)
        if page_text:
            item["content"] = f"{item['content']}\n\nPAGE TEXT:\n{page_text}"
            if not passes_student_prefilter(item["title"], item["content"], url):
                continue

        # Strict Gemini Student-Only verification
        result = evaluate_with_gemini(item)
        if not result:
            continue

        if not result.get("keep"):
            print(f"  [AI REJECTED] {item['title'][:60]} -> {result.get('reason', '')}")
            continue

        score = int(result.get("score", 0))
        deadline = str(result.get("deadline", "Rolling")).strip()
        final_title = result.get("title") or item["title"]
        norm_final = normalize_title(final_title)

        if score < MIN_SCORE or is_expired(deadline) or norm_final in seen_titles:
            print(f"  [SKIPPED score={score} dl={deadline}] {final_title[:60]}")
            continue

        opp = {
            "id": make_id(url),
            "title": final_title,
            "url": url,
            "source": item["source"],
            "category": result.get("category") or item["cat_hint"],
            "score": score,
            "amharic_summary": result.get("amharic_summary", ""),
            "amharic_advice": result.get("amharic_advice", ""),
            "level": result.get("level", "Bachelor's / Undergraduate"),
            "funding": result.get("funding", "Free / Merit-Based"),
            "deadline": deadline,
            "eligibility": result.get("eligibility", "Open to Ethiopian undergraduate students."),
            "next_step": result.get("next_step", "Open the application portal and review required documents."),
            "proposal": result.get("proposal", ""),
            "added_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"),
        }

        state["opportunities"].append(opp)
        seen_titles.add(norm_final)
        send_opportunity_card(opp)
        sent_count += 1
        print(f"  [SENT ✅ {score}/100] {opp['title']}")
        time.sleep(1.5)

    # 4. Update state, dashboard, and README
    save_state(state)
    generate_dashboard(state)
    generate_readme(state)
    print(f"✅ Scan complete. Sent {sent_count} new verified student opportunities.")


if __name__ == "__main__":
    main()
