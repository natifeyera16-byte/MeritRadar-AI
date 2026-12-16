import os
import re
import json
import html
import time
import random
import hashlib
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode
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
DASHBOARD_FILE = "index.html"
MIN_SCORE = 72
DASHBOARD_URL = "https://natifeyera16-byte.github.io/MeritRadar-AI/"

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

DEFAULT_TELEGRAM_CHANNELS = [
    "freelance_ethio",           # Afriwork Official
    "ethiojobsofficial",         # Ethiojobs Official
    "opportunitiesforafricans",  # Africa & Global Opportunities
    "youthop",                   # Youth Opportunities
]

client = genai.Client(api_key=GEMINI_API_KEY)
NOW_UTC = datetime.now(timezone.utc)
TODAY = NOW_UTC.strftime("%Y-%m-%d")


# ==========================================
# MEMORY & HELPERS
# ==========================================
def load_seen():
    data = {}
    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
    data["version"] = 7
    data.setdefault("ids", [])
    data.setdefault("history", [])
    data.setdefault("tg_offset", 0)
    data.setdefault("copilot_notes", [])
    data.setdefault("custom_channels", [])
    data.setdefault("removed_default_channels", [])
    data.setdefault("saved", {})       # uid -> {title, url, deadline, category, score, reminded: []}
    data.setdefault("applied", [])     # list of uids
    data.setdefault("item_cache", {})  # uid -> {title, url, deadline, category, score}
    return data


def save_seen(data):
    data["ids"] = data["ids"][-2500:]
    data["history"] = data["history"][-80:]
    data["copilot_notes"] = data.get("copilot_notes", [])[-12:]
    # Trim item_cache to last 150 entries while keeping saved items
    cache = data.get("item_cache", {})
    if len(cache) > 150:
        keep_keys = set(data.get("saved", {}).keys()) | set(list(cache.keys())[-120:])
        data["item_cache"] = {k: v for k, v in cache.items() if k in keep_keys}
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_active_channels(seen_data):
    removed = set(seen_data.get("removed_default_channels", []))
    channels = [c for c in DEFAULT_TELEGRAM_CHANNELS if c not in removed]
    for c in seen_data.get("custom_channels", []):
        if c not in channels:
            channels.append(c)
    return channels


def normalize_channel(raw):
    s = (raw or "").strip()
    s = re.sub(r"^https?://(t\.me|telegram\.me)/(s/)?", "", s, flags=re.IGNORECASE)
    s = s.lstrip("@").split("/")[0].split("?")[0].strip()
    if re.match(r"^[a-zA-Z0-9_]{4,40}$", s):
        return s.lower()
    return ""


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


def build_calendar_url(title, deadline, url):
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", str(deadline or "").strip())
    if not m:
        return ""
    try:
        dl = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        next_day = dl + timedelta(days=1)
        dates = f"{dl.strftime('%Y%m%d')}/{next_day.strftime('%Y%m%d')}"
    except ValueError:
        return ""
    params = urlencode({
        "action": "TEMPLATE",
        "text": f"Deadline: {str(title)[:80]}",
        "dates": dates,
        "details": f"MeritRadar AI Verified Opportunity\nApply here: {url}",
    })
    return f"https://calendar.google.com/calendar/render?{params}"


# ==========================================
# TELEGRAM API HELPERS
# ==========================================
def send_telegram(text, reply_markup=None):
    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        r = requests.post(api_url, json=payload, timeout=15)
        if r.status_code != 200:
            payload.pop("parse_mode", None)
            requests.post(api_url, json=payload, timeout=15)
    except Exception as e:
        print(f"[Telegram Send Error] {e}")


def answer_callback_safe(callback_id, text=""):
    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/answerCallbackQuery",
            json={"callback_query_id": callback_id, "text": text},
            timeout=6,
        )
    except Exception:
        pass


def build_card_buttons(uid, url, title, deadline, saved=False, applied=False):
    row1 = []
    if url and url.startswith(("http://", "https://")):
        row1.append({"text": "🚀 Apply / ገጹን ክፈት", "url": url})
    cal_url = build_calendar_url(title, deadline, url)
    if cal_url:
        row1.append({"text": "📅 Calendar", "url": cal_url})

    save_label = "📌 Saved ✓" if saved else "📌 Save"
    applied_label = "🎉 Applied ✓" if applied else "✅ Applied"
    row2 = [
        {"text": save_label, "callback_data": f"save:{uid}"},
        {"text": applied_label, "callback_data": f"applied:{uid}"},
    ]
    keyboard = []
    if row1:
        keyboard.append(row1)
    keyboard.append(row2)
    return {"inline_keyboard": keyboard}


def edit_message_buttons_safe(message_id, reply_markup):
    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/editMessageReplyMarkup",
            json={
                "chat_id": TELEGRAM_CHAT_ID,
                "message_id": message_id,
                "reply_markup": reply_markup,
            },
            timeout=8,
        )
    except Exception:
        pass


# ==========================================
# FEATURE 1 & 5: TELEGRAM COMMANDS, SAVE/APPLIED BUTTONS & CO-PILOT
# ==========================================
def process_telegram_updates(seen_data):
    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates"
    offset = seen_data.get("tg_offset", 0)
    try:
        resp = requests.get(
            api_url,
            params={
                "offset": offset,
                "timeout": 4,
                "allowed_updates": json.dumps(["message", "callback_query"]),
            },
            timeout=10,
        )
        if resp.status_code != 200:
            return
        updates = resp.json().get("result", [])
    except Exception as e:
        print(f"[Telegram Updates Error] {e}")
        return

    copilot_messages = []

    for upd in updates:
        seen_data["tg_offset"] = max(seen_data.get("tg_offset", 0), upd.get("update_id", 0) + 1)

        # 1) Handle Inline Button Clicks (Save / Applied)
        cb = upd.get("callback_query")
        if cb:
            cb_id = cb.get("id", "")
            msg = cb.get("message") or {}
            chat_id = str(msg.get("chat", {}).get("id", ""))
            msg_id = msg.get("message_id")
            data_str = cb.get("data", "")

            if chat_id != str(TELEGRAM_CHAT_ID):
                continue

            if ":" in data_str:
                action, uid = data_str.split(":", 1)
                info = seen_data["item_cache"].get(uid) or next(
                    (h for h in seen_data.get("history", []) if h.get("uid") == uid),
                    None,
                )
                if not info:
                    answer_callback_safe(cb_id, "መረጃው አልተገኘም")
                    continue

                if action == "save":
                    if uid not in seen_data["saved"]:
                        seen_data["saved"][uid] = {
                            "uid": uid,
                            "title": info.get("title", "Opportunity"),
                            "url": info.get("url", ""),
                            "deadline": info.get("deadline", "Rolling"),
                            "category": info.get("category", "Opportunity"),
                            "score": info.get("score", 0),
                            "reminded": [],
                        }
                        answer_callback_safe(cb_id, "Saved!")
                        send_telegram(
                            f"📌 <b>Saved ተደርጓል!</b>\n🎯 {html.escape(info.get('title', ''))}\n"
                            f"⏳ ቀነ-ገደብ: <code>{html.escape(str(info.get('deadline', 'Rolling')))}</code>\n"
                            f"<i>7 ቀን እና 24 ሰዓት ሲቀረው ራሴ አስታውስሃለሁ!</i>"
                        )
                    else:
                        answer_callback_safe(cb_id, "Already saved!")
                elif action == "applied":
                    if uid not in seen_data["applied"]:
                        seen_data["applied"].append(uid)
                    seen_data["saved"].pop(uid, None)
                    answer_callback_safe(cb_id, "Marked as Applied!")
                    send_telegram(
                        f"🎉 <b>በርታ ናቲ! Applied ተብሎ ተመዝግቧል፦</b>\n🎯 {html.escape(info.get('title', ''))}"
                    )

                if msg_id:
                    new_kb = build_card_buttons(
                        uid,
                        info.get("url", ""),
                        info.get("title", ""),
                        info.get("deadline", ""),
                        saved=(uid in seen_data["saved"]),
                        applied=(uid in seen_data["applied"]),
                    )
                    edit_message_buttons_safe(msg_id, new_kb)
            continue

        # 2) Handle Text Messages & Bot Commands
        msg = upd.get("message") or {}
        chat_id = str(msg.get("chat", {}).get("id", ""))
        text = (msg.get("text") or "").strip()
        if chat_id != str(TELEGRAM_CHAT_ID) or not text:
            continue

        low = text.lower()
        if low.startswith("/start") or low.startswith("/help"):
            send_telegram(
                "🤖 <b>MeritRadar AI v7 — ትዕዛዞች</b>\n\n"
                "• <code>/add @channel_name</code> — አዲስ የቴሌግራም ቻናል መጨመር\n"
                "• <code>/remove @channel_name</code> — ቻናል ማውጣት\n"
                "• <code>/channels</code> — አሁን የሚታሰሱ ቻናሎችን ማየት\n"
                "• <code>/saved</code> — Save ያደረግካቸውን ዕድሎችና ቀሪ ቀናት ማየት\n"
                f"• 🌐 <a href=\"{DASHBOARD_URL}\">Live Web Dashboard ክፈት</a>\n\n"
                "✍️ <i>የCommon App ወይም የስኮላርሺፕ ጥያቄዎችን ቀጥታ እዚህ ላክልኝና ልክ ሰው የጻፈው የሚመስል መልስ አዘጋጅልሃለሁ!</i>"
            )
        elif low.startswith("/add"):
            parts = text.split(maxsplit=1)
            ch = normalize_channel(parts[1]) if len(parts) > 1 else ""
            if not ch:
                send_telegram("⚠️ ትክክለኛ የቻናል username ላክ። ምሳሌ፦ <code>/add @ethioscholarships</code>")
            else:
                if ch in seen_data["removed_default_channels"]:
                    seen_data["removed_default_channels"].remove(ch)
                if ch not in get_active_channels(seen_data):
                    seen_data["custom_channels"].append(ch)
                send_telegram(f"✅ <b>@{html.escape(ch)}</b> ተጨምሯል! ከአሁን ጀምሮ በየ2 ሰዓቱ ራሴ እፈትሸዋለሁ።")
        elif low.startswith("/remove"):
            parts = text.split(maxsplit=1)
            ch = normalize_channel(parts[1]) if len(parts) > 1 else ""
            if not ch:
                send_telegram("⚠️ ምሳሌ፦ <code>/remove @channel_name</code>")
            else:
                if ch in seen_data["custom_channels"]:
                    seen_data["custom_channels"].remove(ch)
                if ch in DEFAULT_TELEGRAM_CHANNELS and ch not in seen_data["removed_default_channels"]:
                    seen_data["removed_default_channels"].append(ch)
                send_telegram(f"🗑 <b>@{html.escape(ch)}</b> ከዝርዝሩ ወጥቷል።")
        elif low.startswith("/channels"):
            active = get_active_channels(seen_data)
            ch_lines = "\n".join(f"• @{c}" for c in active)
            send_telegram(f"📡 <b>አሁን እያሰስኳቸው ያሉ የቴሌግራም ቻናሎች ({len(active)}):</b>\n\n{ch_lines}\n\n<i>ለመጨመር፦</i> <code>/add @username</code>")
        elif low.startswith("/saved"):
            saved = seen_data.get("saved", {})
            if not saved:
                send_telegram("📌 እስካሁን Save የተደረገ ዕድል የለም። በካርዶቹ ስር ያለውን <b>📌 Save</b> ቁልፍ ተጫን!")
            else:
                today_d = NOW_UTC.date()
                lines = [f"📌 <b>Save ያደረግካቸው ዕድሎች ({len(saved)}):</b>\n"]
                for uid, s in saved.items():
                    dl = str(s.get("deadline", "Rolling"))
                    rem_txt = dl
                    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", dl)
                    if m:
                        try:
                            d = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date()
                            diff = (d - today_d).days
                            rem_txt = f"{dl} ({diff} ቀን ቀረው)" if diff >= 0 else f"{dl} (አልፏል)"
                        except ValueError:
                            pass
                    lines.append(
                        f"• <a href=\"{html.escape(s.get('url', ''))}\"><b>{html.escape(s.get('title', ''))}</b></a>\n"
                        f"  ⏳ <code>{html.escape(rem_txt)}</code>"
                    )
                send_telegram("\n".join(lines))
        else:
            copilot_messages.append(text)
            seen_data["copilot_notes"].append(f"[{TODAY}] {text[:800]}")

    # 3) Run Human-Voice Application Co-Pilot if Nati sent questions/answers
    if copilot_messages:
        combined_input = "\n---\n".join(copilot_messages)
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
1. If Nati pasted Common App / scholarship / job application questions:
   - Check if any specific info is missing (target university, word limit, personal story, dates).
   - If critical info is missing, ask 2-4 brief, clear questions in Amharic.
   - For every field you CAN already answer from his profile, write ready-to-paste English answers.
2. STRICT HUMAN-VOICE WRITING RULES (FOR ALL ENGLISH DRAFTS):
   - Write like a real, thoughtful Ethiopian university student, NOT like an AI.
   - NEVER use AI buzzwords: no "delve", "tapestry", "testament", "pivotal", "foster", "showcase", "moreover", "furthermore", "in conclusion", or dramatic fluff.
   - NEVER use em-dashes or en-dashes inside English drafts; use normal commas, periods, or parentheses.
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
# FEATURE 1B: DEADLINE COUNTDOWN REMINDERS
# ==========================================
def check_deadline_reminders(seen_data):
    today_d = NOW_UTC.date()
    saved = seen_data.get("saved", {})
    applied = set(seen_data.get("applied", []))

    for uid, info in list(saved.items()):
        if uid in applied:
            continue
        dl_str = str(info.get("deadline", "")).strip()
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", dl_str)
        if not m:
            continue
        try:
            dl_date = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date()
        except ValueError:
            continue

        days_left = (dl_date - today_d).days
        if days_left < 0:
            continue

        reminded = info.setdefault("reminded", [])
        alert_header = ""
        tag = ""
        if days_left <= 1 and "24h" not in reminded:
            alert_header = "🚨 <b>የመጨረሻ ማስጠንቀቂያ — ከ24 ሰዓት በታች ቀረው!</b>"
            tag = "24h"
        elif 2 <= days_left <= 7 and "7d" not in reminded:
            alert_header = f"⏰ <b>የቀነ-ገደብ አስታዋሽ — {days_left} ቀን ብቻ ቀረው!</b>"
            tag = "7d"

        if alert_header:
            reminded.append(tag)
            title = html.escape(str(info.get("title", "Saved Opportunity")))
            url = info.get("url", "")
            kb = build_card_buttons(uid, url, info.get("title", ""), dl_str, saved=True, applied=False)
            send_telegram(
                f"{alert_header}\n\n"
                f"🎯 <b>{title}</b>\n"
                f"⏳ ቀነ-ገደብ: <code>{dl_str}</code>\n\n"
                f"<i>ሳያመልጥህ አሁን አመልክት! ከጨረስክ ከታች <b>✅ Applied</b> የሚለውን ተጫን።</i>",
                reply_markup=kb,
            )
            print(f"  ⏰ Sent {tag} deadline reminder for {info.get('title', '')[:45]}")


# ==========================================
# LIVE SEARCH HUNTERS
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


def collect_telegram_channels(channels, max_per_channel=4):
    candidates = []
    for channel in channels:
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
# FAST BATCH AI BRAIN (WITH AUTO-PITCH FOR JOBS)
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
2. DEGREE GATE: If an item is a university degree scholarship, it MUST offer a Bachelor's / Undergraduate degree (BSc/BA). Reject Master's-only / PhD-only / Postdoc!
   Non-degree opportunities (Hackathons, Tech Competitions, Remote Internships, Transcription/Translation/Flutter/Tutoring gigs, Grants, Youth Summits) ARE VALID if a current undergraduate student in Ethiopia can apply.
3. SCAM & FEE SHIELD: Reject any registration/membership/certificate fee, personal bank transfer, or pay-to-attend trap.
4. DEADLINE & LANGUAGE: Reject expired deadlines (before {TODAY}) or jobs requiring Chinese, Afaan Oromoo, Somali, Tigrinya, or female-only.
5. NOTE ON SCRAPING: If PAGE_SNIPPET says "[Summary/URL only]" because a site blocks bots, do NOT penalize the score if the source/URL is reputable.
6. AUTO-PITCH FOR JOBS / FREELANCE / INTERNSHIPS:
   - ONLY if the item is a Job, Freelance Gig, Transcription, Translation, Tutoring, or Remote Internship (AND passes with score >= 72), write "auto_pitch": a short (3-4 sentences), natural, human-sounding English application message Nati can copy-paste immediately.
   - NO AI buzzwords (no delve, tapestry, showcase, foster, pivotal, moreover), NO em-dashes or en-dashes. Keep it direct, grounded, and specific to Nati's real skills.
   - For scholarships/degrees/summits, set "auto_pitch" to "".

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
    "action_steps": "Exact first step or documents needed",
    "auto_pitch": "Ready-to-send natural English pitch for jobs/gigs/internships ONLY, otherwise empty string"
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
# DELIVERY 1: SLEEK TELEGRAM CARD + AUTO-PITCH + BUTTONS
# ==========================================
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
    pitch = str(ev.get("auto_pitch") or "").strip()

    pitch_block = ""
    if pitch:
        pitch_block = (
            f"\n\n✍️ <b>ዝግጁ Proposal (Copy &amp; Paste):</b>\n"
            f"<pre>{html.escape(pitch)}</pre>"
        )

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
        f"📋 <b>ቀጣይ እርምጃ:</b>\n{steps}"
        f"{pitch_block}\n\n"
        f"👇 <i>ለማመልከት፣ Calendar ላይ ለማስቀመጥ ወይም Save ለማድረግ ከታች ያሉትን ቁልፎች ተጠቀም</i>"
    )


# ==========================================
# DELIVERY 2: AUTO-UPDATING README + LIVE WEB DASHBOARD (GITHUB PAGES)
# ==========================================
def update_readme(history):
    lines = [
        "# 🚀 MeritRadar AI — Autonomous Multi-Domain Opportunity, Job & Scam-Shield Agent",
        "",
        f"🌐 **Live Interactive Web Dashboard:** [{DASHBOARD_URL}]({DASHBOARD_URL})",
        "",
        "An autonomous AI agent built with **Python**, **Gemini 3.5 Flash-Lite + Live Google Search Grounding**, "
        "and **GitHub Actions**. Every 2 hours, it scans **Bachelor's scholarships & Common App**, **Tech/AI hackathons**, "
        "**Remote internships & grants**, **LinkedIn**, **Ethiojobs**, **Afriwork**, and live Telegram channels, "
        "blocks pay-to-play scams and ineligible/Master's mismatches, drafts ready-to-send job proposals, "
        "tracks saved deadlines with automatic reminders, and deploys an interactive web dashboard.",
        "",
        f"**Last Autonomous Scan (UTC):** `{NOW_UTC.strftime('%Y-%m-%d %H:%M UTC')}`",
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


def update_web_dashboard(seen_data):
    history = seen_data.get("history", [])
    saved_ids = list(seen_data.get("saved", {}).keys())
    applied_ids = list(seen_data.get("applied", []))
    channels = get_active_channels(seen_data)

    payload = {
        "last_scan_utc": NOW_UTC.strftime("%Y-%m-%d %H:%M UTC"),
        "channels_count": len(channels),
        "saved_ids": saved_ids,
        "applied_ids": applied_ids,
        "items": list(reversed(history[-60:])),
    }
    safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")

    html_template = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>MeritRadar AI — Live Opportunity Dashboard</title>
  <style>
    :root {
      --bg: #0b1120;
      --card: #111827;
      --border: #1f2937;
      --text: #f3f4f6;
      --muted: #9ca3af;
      --accent: #38bdf8;
      --green: #22c55e;
      --amber: #f59e0b;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
      padding: 20px 16px 60px;
    }
    .container { max-width: 1050px; margin: 0 auto; }
    header {
      border-bottom: 1px solid var(--border);
      padding-bottom: 18px;
      margin-bottom: 20px;
    }
    h1 { font-size: 1.75rem; font-weight: 800; letter-spacing: -0.02em; }
    .subtitle { color: var(--muted); font-size: 0.95rem; margin-top: 6px; }
    .stats {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 12px;
      margin: 18px 0 22px;
    }
    .stat {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 14px;
    }
    .stat-num { font-size: 1.4rem; font-weight: 800; color: var(--accent); }
    .stat-label { font-size: 0.8rem; color: var(--muted); }
    .controls {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      margin-bottom: 20px;
      align-items: center;
    }
    input[type="search"] {
      flex: 1 1 240px;
      padding: 10px 14px;
      border-radius: 10px;
      border: 1px solid var(--border);
      background: var(--card);
      color: var(--text);
      font-size: 0.95rem;
      outline: none;
    }
    input[type="search"]:focus { border-color: var(--accent); }
    .pills { display: flex; flex-wrap: wrap; gap: 8px; }
    .pill {
      padding: 7px 13px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--card);
      color: var(--muted);
      font-size: 0.85rem;
      cursor: pointer;
    }
    .pill.active {
      background: var(--accent);
      color: #0b1120;
      border-color: var(--accent);
      font-weight: 700;
    }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
      gap: 16px;
    }
    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .card-top {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      font-size: 0.78rem;
    }
    .badge {
      padding: 3px 9px;
      border-radius: 999px;
      font-weight: 700;
      background: rgba(56, 189, 248, 0.14);
      color: var(--accent);
    }
    .score {
      padding: 3px 9px;
      border-radius: 999px;
      font-weight: 800;
      background: rgba(34, 197, 94, 0.15);
      color: var(--green);
    }
    .title { font-size: 1.05rem; font-weight: 700; color: #fff; }
    .meta { font-size: 0.84rem; color: var(--muted); display: flex; flex-direction: column; gap: 3px; }
    .mentor {
      font-size: 0.85rem;
      background: rgba(255,255,255,0.03);
      border-left: 3px solid var(--accent);
      padding: 8px 10px;
      border-radius: 6px;
      color: #e5e7eb;
    }
    .actions { display: flex; gap: 8px; margin-top: auto; padding-top: 6px; }
    .btn {
      flex: 1;
      text-align: center;
      text-decoration: none;
      padding: 9px 10px;
      border-radius: 9px;
      font-size: 0.86rem;
      font-weight: 700;
    }
    .btn-primary { background: var(--accent); color: #0b1120; }
    .btn-secondary { background: #1f2937; color: #e5e7eb; }
    .empty { color: var(--muted); text-align: center; padding: 40px 10px; grid-column: 1 / -1; }
    footer { text-align: center; color: var(--muted); font-size: 0.8rem; margin-top: 36px; }
    footer a { color: var(--accent); text-decoration: none; }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <h1>🚀 MeritRadar AI</h1>
      <p class="subtitle">Autonomous Undergraduate Scholarships, Tech Hackathons, Remote Jobs &amp; Scam-Shield Radar — Built by Natnael Feyera</p>
    </header>

    <div class="stats">
      <div class="stat"><div class="stat-num" id="s-total">0</div><div class="stat-label">Verified Opportunities</div></div>
      <div class="stat"><div class="stat-num" id="s-saved">0</div><div class="stat-label">Saved for Deadlines</div></div>
      <div class="stat"><div class="stat-num" id="s-applied">0</div><div class="stat-label">Applied</div></div>
      <div class="stat"><div class="stat-num" id="s-scan" style="font-size:0.95rem;padding-top:6px;">-</div><div class="stat-label">Last Autonomous Scan</div></div>
    </div>

    <div class="controls">
      <input type="search" id="search" placeholder="Search scholarships, tech, transcription, countries..." />
      <div class="pills" id="pills"></div>
    </div>

    <div class="grid" id="grid"></div>

    <footer>
      Powered by Python, Gemini 3.5 Flash-Lite &amp; GitHub Actions •
      <a href="https://github.com/natifeyera16-byte/MeritRadar-AI" target="_blank">View Source on GitHub</a>
    </footer>
  </div>

  <script>
    const DATA = __DATA_JSON__;
    const savedSet = new Set(DATA.saved_ids || []);
    const appliedSet = new Set(DATA.applied_ids || []);
    let activeFilter = "All";

    document.getElementById("s-total").textContent = DATA.items.length;
    document.getElementById("s-saved").textContent = savedSet.size;
    document.getElementById("s-applied").textContent = appliedSet.size;
    document.getElementById("s-scan").textContent = DATA.last_scan_utc;

    const filters = ["All", "Bachelor's", "Tech", "Jobs", "Saved"];
    const pillsEl = document.getElementById("pills");
    filters.forEach(f => {
      const btn = document.createElement("button");
      btn.className = "pill" + (f === activeFilter ? " active" : "");
      btn.textContent = f;
      btn.onclick = () => {
        activeFilter = f;
        document.querySelectorAll(".pill").forEach(p => p.classList.remove("active"));
        btn.classList.add("active");
        render();
      };
      pillsEl.appendChild(btn);
    });

    function esc(s) {
      return String(s || "").replace(/[&<>"']/g, m => ({"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#39;"}[m]));
    }

    function calLink(item) {
      const m = String(item.deadline || "").match(/^(\\d{4})-(\\d{2})-(\\d{2})$/);
      if (!m) return "";
      const d = new Date(Date.UTC(+m[1], +m[2]-1, +m[3]));
      const d2 = new Date(d.getTime() + 86400000);
      const fmt = dt => dt.toISOString().slice(0,10).replace(/-/g, "");
      const q = new URLSearchParams({
        action: "TEMPLATE",
        text: "Deadline: " + (item.title || "").slice(0, 80),
        dates: fmt(d) + "/" + fmt(d2),
        details: "MeritRadar AI Verified Opportunity\\n" + (item.url || "")
      });
      return "https://calendar.google.com/calendar/render?" + q.toString();
    }

    function matchesFilter(item) {
      const cat = String(item.category || "").toLowerCase();
      if (activeFilter === "All") return true;
      if (activeFilter === "Saved") return savedSet.has(item.uid);
      if (activeFilter === "Bachelor's") return cat.includes("bachelor") || cat.includes("common app") || cat.includes("scholarship");
      if (activeFilter === "Tech") return cat.includes("tech") || cat.includes("hackathon") || cat.includes("grant") || cat.includes("summit");
      if (activeFilter === "Jobs") return cat.includes("job") || cat.includes("afriwork") || cat.includes("ethio") || cat.includes("transcription") || cat.includes("internship");
      return true;
    }

    function render() {
      const q = document.getElementById("search").value.trim().toLowerCase();
      const grid = document.getElementById("grid");
      const list = DATA.items.filter(item => {
        if (!matchesFilter(item)) return false;
        if (!q) return true;
        const blob = [item.title, item.category, item.funding, item.deadline, item.mentor_advice].join(" ").toLowerCase();
        return blob.includes(q);
      });

      if (!list.length) {
        grid.innerHTML = '<div class="empty">No verified opportunities match this filter yet. Check back after the next 2-hour scan!</div>';
        return;
      }

      grid.innerHTML = list.map(item => {
        const cUrl = calLink(item);
        const statusTag = appliedSet.has(item.uid) ? " • 🎉 Applied" : (savedSet.has(item.uid) ? " • 📌 Saved" : "");
        return `
          <div class="card">
            <div class="card-top">
              <span class="badge">${esc(item.category || "Opportunity")}${statusTag}</span>
              <span class="score">${esc(item.score || 0)}/100</span>
            </div>
            <div class="title">${esc(item.title)}</div>
            <div class="meta">
              <div>💰 <b>Funding/Pay:</b> ${esc(item.funding || "Verified")}</div>
              <div>⏳ <b>Deadline:</b> ${esc(item.deadline || "Check Link")}</div>
            </div>
            ${item.mentor_advice ? `<div class="mentor">🧠 ${esc(item.mentor_advice)}</div>` : ""}
            <div class="actions">
              <a class="btn btn-primary" href="${esc(item.url)}" target="_blank" rel="noopener">🚀 Apply</a>
              ${cUrl ? `<a class="btn btn-secondary" href="${esc(cUrl)}" target="_blank" rel="noopener">📅 Calendar</a>` : ""}
            </div>
          </div>
        `;
      }).join("");
    }

    document.getElementById("search").addEventListener("input", render);
    render();
  </script>
</body>
</html>
"""
    with open(DASHBOARD_FILE, "w", encoding="utf-8") as f:
        f.write(html_template.replace("__DATA_JSON__", safe_json))


# ==========================================
# MAIN AUTONOMOUS LOOP
# ==========================================
def main():
    print(f"=== MeritRadar AI v7 (Pro Suite) Starting ({TODAY}) ===")
    seen_data = load_seen()
    seen_ids = set(seen_data["ids"])

    # 1. Process Telegram commands (/add, /saved, /channels), Save/Applied clicks & Co-Pilot
    process_telegram_updates(seen_data)

    # 2. Send 7-day & 24-hour countdown reminders for saved opportunities
    check_deadline_reminders(seen_data)

    # 3. Hunt across all 5 layers
    active_channels = get_active_channels(seen_data)
    b1_undergrad = hunt_undergrad_and_commonapp()
    time.sleep(2)
    b2_tech_global = hunt_tech_internships_grants_linkedin()
    time.sleep(2)
    b3_ethio_jobs = hunt_ethiopia_jobs_and_transcription()
    b4_rss = collect_rss_opportunities(max_per_feed=3)
    b5_telegram = collect_telegram_channels(active_channels, max_per_channel=4)

    all_candidates = interleave_buckets([b1_undergrad, b2_tech_global, b3_ethio_jobs, b4_rss, b5_telegram])

    fresh = []
    batch_ids = set()
    for c in all_candidates:
        uid = make_id(c["url"])
        if uid not in seen_ids and uid not in batch_ids:
            c["uid"] = uid
            fresh.append(c)
            batch_ids.add(uid)

    print(f"Active TG channels: {len(active_channels)} | Collected {len(all_candidates)} | {len(fresh)} brand-new.")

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

            uid = item["uid"]
            seen_data["ids"].append(uid)
            is_legit = to_bool(ev.get("is_legit", False))
            is_undergrad = to_bool(ev.get("is_undergrad_eligible", False))
            deg_level = str(ev.get("degree_level", "")).lower()
            score = int(ev.get("score", 0))

            if "master" in deg_level or "phd" in deg_level or "postdoc" in deg_level:
                if "bachelor" not in deg_level and "undergrad" not in deg_level and "open to undergrads" not in deg_level:
                    is_undergrad = False

            if is_legit and is_undergrad and score >= MIN_SCORE:
                gems_found += 1
                clean_title = ev.get("official_title") or item["title"]
                deadline = ev.get("deadline", "Check Link")
                category = ev.get("category", "Opportunity")
                funding = ev.get("funding", "Verified")

                record = {
                    "uid": uid,
                    "date_found": TODAY,
                    "score": score,
                    "category": category,
                    "title": clean_title,
                    "funding": funding,
                    "deadline": deadline,
                    "url": item["url"],
                    "mentor_advice": ev.get("mentor_advice_amharic", ""),
                }
                seen_data["history"].append(record)
                seen_data["item_cache"][uid] = record

                msg = format_telegram_alert(item, ev)
                kb = build_card_buttons(uid, item["url"], clean_title, deadline)
                send_telegram(msg, reply_markup=kb)
                print(f"  ✅ DELIVERED ({score}/100): {clean_title[:50]}")
            else:
                print(f"  ❌ Filtered ({score}/100): {item['title'][:50]}")

        time.sleep(3)

    save_seen(seen_data)
    update_readme(seen_data["history"])
    update_web_dashboard(seen_data)
    print(f"=== Done! Delivered {gems_found} verified alerts & updated Web Dashboard. ===")


if __name__ == "__main__":
    main()
