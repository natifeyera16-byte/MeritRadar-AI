import datetime
import hashlib
import html
import itertools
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
    os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip(),
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
    "gemini-3.5-flash-lite",
]

SEEN_FILE = "seen.json"
MAX_NEW_ALERTS_PER_RUN = 8
MAX_AI_CALLS_PER_RUN = 34
MIN_SCORE = 74
HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 15; Pixel 8) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

# ==================== TELEGRAM CHANNELS ====================
DEFAULT_TG_CHANNELS = [
    "Maroset",
    "marosetplatform",
    "arifjobs",
    "ethiojobs",
    "etcareersjobs",
    "afriworket",
    "scholarshipopportunities",
]

# ==================== TARGETED WEB SEARCH QUERIES ====================
STUDENT_SEARCH_QUERIES = [
    ("Transcription / Language", '"Amharic" (transcription OR translator OR "data annotation" OR "audio" OR "AI trainer") remote'),
    ("Transcription / Language", '("audio transcription" OR "speech to text" OR "voice recording") remote freelance Ethiopia OR Africa'),
    ("Remote Intern / Job", 'site:linkedin.com/jobs ("Flutter" OR "Mobile Developer") (intern OR junior) remote'),
    ("Remote Intern / Job", 'site:ethiojobs.net (intern OR junior OR remote OR Flutter OR translator OR transcription)'),
    ("Grant / Summit", '(site:careers.un.org OR site:unv.org OR "UNV" OR "UNICEF") ("online volunteer" OR "remote internship") undergraduate OR student 2027'),
    ("Bachelor's / Common App", 'site:scholarship.et undergraduate "fully funded" 2027'),
    ("Bachelor's / Common App", 'site:openopportunities.org (undergraduate OR remote) "fully funded" 2027'),
    ("Bachelor's / Common App", 'undergraduate scholarship Ethiopia OR Africa "fully funded" airfare stipend 2027'),
    ("Tech / Hackathon", 'student hackathon online AI OR Flutter OR Python 2027 free prize'),
]

# ==================== RSS FEEDS ====================
RSS_FEEDS = [
    ("Opportunity Desk", "https://opportunitydesk.org/feed/"),
    ("Opportunities For Africans", "https://www.opportunitiesforafricans.com/feed/"),
    ("Opportunities Corners", "https://opportunitiescorners.com/feed/"),
    ("Youth Opportunities Hub", "https://youthopportunitieshub.com/feed/"),
    ("Opportunities For Youth", "https://opportunitiesforyouth.org/feed/"),
    ("Scholars4Dev", "https://www.scholars4dev.com/feed/"),
]

# ==================== LINKEDIN GUEST SEARCH QUERIES ====================
LINKEDIN_QUERIES = [
    ("Remote Intern / Job", "Flutter intern", "Worldwide", True),
    ("Remote Intern / Job", "Mobile developer intern", "Worldwide", True),
    ("Transcription / Language", "Amharic transcription", "Worldwide", False),
    ("Transcription / Language", "Amharic translator", "Worldwide", True),
    ("Remote Intern / Job", "Flutter developer", "Ethiopia", False),
]

# ==================== PRE-FILTER BLOCKLISTS ====================
BLOCKED_DOMAINS = [
    "sparai.org",
    "matsprogram.org",
]

TITLE_BLOCKED_KEYWORDS = [
    "stories families should understand",
    "internships guide",
    "scholarship guide",
    "career guide",
    "how to get a scholarship",
    "everything you need to know about",
    "curated scholarships listing",
    "platform update",
    "iapwe",
    "self-funded",
    "self funded",
    "partially funded",
    "partial scholarship",
    "phd scholarship",
    "phd fellowship",
    "postdoctoral",
    "postdoc",
    "master's only",
    "masters only",
    "senior flutter",
    "senior developer",
    "senior accountant",
    "staff engineer",
    "principal engineer",
    "branch manager",
    "chief health",
    "p-5",
    "p-4",
    "p-3",
    "driver",
    "security guard",
    "cleaner",
    "cashier",
    "for africa’s founders",
    "for africa's founders",
    "aipreneur prize",
    "gsma innovation fund",
    # Strict Anti-AI / Keystroke-Tracking Programs
    "spar spring",
    "spar fall",
    "spar summer",
    "spar winter",
    "spar fellowship",
    "spar ai",
    "mats summer",
    "mats winter",
    "mats fellowship",
    "mats program",
]

BODY_BLOCKED_KEYWORDS = [
    # Out-of-pocket / Relocation / Hidden Cost Traps
    "not responsible for living expenses",
    "not responsible for travel",
    "not responsible for visa",
    "responsible for their own housing",
    "responsible for their own travel",
    "responsible for your own travel",
    "responsible for your own accommodation",
    "responsible for accommodation",
    "visa-related costs",
    "travel expenses are not covered",
    "travel costs are not covered",
    "accommodation is not provided",
    "no relocation assistance",
    "relocation costs are not covered",
    "pay your own airfare",
    "own travel and accommodation",
    "application fee is non-refundable",
    "non-refundable application fee",
    "delegate fee",
    "participation fee",
    "program fee required",
    "registration fee required",
    "membership fee required",
    "pay to apply",
    "iapwe",
    # Registered company / Startup-only traps
    "legally registered company",
    "legally registered in an african country",
    "unregistered ventures and informal projects are not eligible",
    "past mvp, with a live product",
    "earning revenue, or showing clear, documented user traction",
    "for startups only",
    "smes only",
    # Gender exclusions
    "female applicants only",
    "female candidates only",
    "women only",
    # Anti-AI / AI Detector / Keystroke-Tracking Traps
    "do not use ai",
    "do not use ai assistance",
    "without ai assistance",
    "without ai writing",
    "no ai assistance",
    "no ai tools",
    "use of ai is prohibited",
    "use of ai tools is prohibited",
    "ai is strictly prohibited",
    "chatgpt is prohibited",
    "ai-generated responses",
    "ai detection",
    "ai detector",
    "screen all free-text responses with ai",
    "screened with ai",
    "grammarly-like tools",
    "ai-use policy",
    "we record how people use this form",
    "including what you type",
    "keystroke tracking",
    "sparai.org",
    "matsprogram.org",
]

LOCAL_JOB_RELEVANCE_TERMS = [
    "intern", "internship", "junior", "entry", "student", "part-time", "part time",
    "remote", "freelance", "flutter", "dart", "mobile", "python", "software",
    "developer", "programmer", "web", "it ", "tech", "ai ", "data",
    "transcrib", "transcription", "translat", "amharic", "audio", "voice",
    "annotation", "label", "tutor", "teaching", "volunteer", "scholarship",
    "fellowship", "hackathon", "grant", "trainee", "assistant",
]

# ==================== ZERO-OUT-OF-POCKET STUDENT AI PROMPT ====================
STUDENT_EVAL_PROMPT = """
You are MeritRadar AI, a strict ZERO-OUT-OF-POCKET opportunity and remote-job scout for Natnael Feyera:
- Citizenship & Location: Male Ethiopian citizen living in Addis Ababa, Ethiopia.
- Financial Constraint (CRITICAL): Natnael has $0 budget to spend on applications, visas, flights, relocation, housing, or partial tuition. He MUST NOT pay money out of pocket.
- Education: Currently in his 2nd year (has completed 1 full year / freshman year, has NOT yet completed 2 full years) at Addis Ababa Science and Technology University (AASTU), 3.98/4.00 CGPA, Gelan Boys Boarding Secondary School graduate (509.24/600 ESSLCE).
- Status: Independent SOLO undergraduate student. NO registered company, NO startup revenue, NO completed Bachelor's degree yet.
- Skills & Projects: Flutter, Dart, Riverpod, Python, REST APIs, GitHub Actions, Android security (DroidAudit), FaydaFix (KAMA Project Flutter app), MeritRadar AI, private tutoring (Math/Science/English), Amharic/English translation & audio transcription, Red Cross & AASTU Charity Club leadership.

Today's date (UTC): {today}

HARD REJECT ({{"keep": false, "reason": "..."}}) IF ANY OF THESE APPLY:
1. ANY OUT-OF-POCKET COST (MOST IMPORTANT):
   - Reject ANY abroad/international internship, fellowship, exchange, summit, or scholarship where the participant must pay for their own flight/airfare, visa, accommodation/housing, living expenses, delegate/program fee, or application fee.
   - Reject partial scholarships (e.g., $2,000-$10,000 off tuition or tuition-only waivers with no living stipend/housing/flight).
   - Reject on-site or hybrid internships outside Ethiopia (e.g., Rome, Geneva, New York, London) unless the organization explicitly pays 100% of flights + housing + visa + living stipend. (A stipend alone while requiring self-funded relocation/visa/housing MUST be rejected!)
   - Reject pay-to-join or fee-charging platforms (e.g., IAPWE).
2. REGISTERED COMPANY / STARTUP ONLY: Requires a legally registered company, revenue, paying customers, or disqualifies unregistered student projects.
3. NOT AN ACTUAL OPPORTUNITY: Pure news article, YouTube video, generic "guide", or "Top 10 / 70+ Scholarships" roundup listicle with no single direct opportunity.
4. ACADEMIC / EXPERIENCE MISMATCH: Strictly requires a completed Bachelor's degree, Exit Exam, Master's, PhD, Postdoc, 2+ years full-time experience, OR strictly requires "completed at least two years of undergraduate study" before a near-term deadline (since Natnael is currently in year 2 and has only completed 1 full year). NOTE: If a scholarship covers BOTH Undergraduate AND Master's/PhD, APPROVE it for the Undergraduate track only if it is 100% fully funded.
5. GENDER / CITIZENSHIP EXCLUSION: Female-only roles, or explicitly excludes Ethiopian citizens.
6. EXPIRED: Exact deadline is earlier than {today}.
7. STRICT ANTI-AI / AI-DETECTOR / FORM-TRACKING RESTRICTIONS:
   - Reject ANY program, fellowship, or form that explicitly forbids AI writing/editing/translation assistance (including Grammarly-like tools), screens responses with AI detection tools, records typing/keystrokes, or belongs to programs known for strict anti-AI policing (such as SPAR / sparai.org or MATS / matsprogram.org).

APPROVE ({{"keep": true}}) ONLY IF COST TO NATNAEL IS $0 (ZERO OUT-OF-POCKET):
- 100% REMOTE (work from Ethiopia with $0 travel/fee): Paid remote/freelance Amharic or English transcription, audio recording, voice annotation, data labeling, translation, AI language trainer, Flutter/Dart/Python remote internship or junior dev role, or free online UN/NGO volunteering/internship.
- LOCAL IN ADDIS ABABA, ETHIOPIA ($0 fee): Free-to-apply student internships, part-time Flutter/tech/tutoring/translation roles in Addis Ababa.
- 100% FULLY FUNDED ABROAD ($0 out-of-pocket): Undergraduate scholarships, exchanges, summer research, or youth summits open to Ethiopians that explicitly cover tuition/fees + round-trip flights + accommodation + monthly stipend/living expenses.
- 100% FREE ONLINE STUDENT HACKATHONS / CONTESTS / MICRO-GRANTS open to solo students.

RETURN STRICT JSON ONLY:
{{
  "keep": true or false,
  "reason": "short reason if rejected",
  "score": integer 0 to 100,
  "category": "Bachelor's / Common App" | "Tech / Hackathon" | "Remote Intern / Job" | "Transcription / Language" | "Grant / Summit",
  "title": "Clean concise opportunity title",
  "amharic_summary": "1-2 short natural Amharic sentences explaining the opportunity and confirming why it costs 0 birr",
  "amharic_advice": "1-2 short natural Amharic sentences tailored to Natnael (3.98 GPA, Flutter/Python, Amharic/English transcription, FaydaFix, DroidAudit, MeritRadar AI, Red Cross)",
  "level": "Bachelor's / Undergraduate" | "Student / Solo Builder" | "Junior / Intern" | "Freelance / Remote",
  "funding": "e.g., 100% Fully Funded (Tuition, Flights, Housing, Stipend) or Paid 100% Remote (0 Cost)",
  "deadline": "YYYY-MM-DD if exact date is known, otherwise 'Rolling'",
  "eligibility": "1 short English sentence on eligibility",
  "next_step": "1 short concrete English action step",
  "proposal": "2-3 short, plain, human-sounding English sentences Natnael can send if applying directly by email/form. Never use AI buzzwords like 'modern software stacks', 'cutting-edge', 'leverage', or 'passionate'. Leave empty string for formal scholarship portals."
}}

OPPORTUNITY DATA:
Source: {source}
Category Hint: {cat_hint}
Title: {title}
URL: {url}
Content:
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
        "removed_channels": [],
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
            removed = list(set(data.get("removed_channels") or []))
            default["removed_channels"] = removed
            saved_ch = data.get("channels") or data.get("telegram_channels") or []
            if not isinstance(saved_ch, list):
                saved_ch = []
            merged = list(dict.fromkeys(DEFAULT_TG_CHANNELS + saved_ch))
            removed_low = {r.lower() for r in removed}
            default["channels"] = [c for c in merged if c.lower() not in removed_low]
            default["last_update_id"] = int(data.get("last_update_id") or 0)
            default["reminded"] = data.get("reminded") or {}
    except Exception as e:
        print(f"[WARN] Could not parse {SEEN_FILE}: {e}")
    return default


def save_state(state: dict) -> None:
    state["seen_urls"] = state["seen_urls"][-3000:]
    state["opportunities"] = state["opportunities"][-180:]
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


# ==================== TEXT & PAGE HELPERS ====================
def strip_html(raw: str) -> str:
    if not raw:
        return ""
    cleaned = re.sub(
        r"<(script|style|nav|aside|footer|header)[^>]*>.*?</\1>",
        " ",
        raw,
        flags=re.S | re.I,
    )
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def extract_apply_url(raw_html: str, base_url: str) -> str:
    if not raw_html:
        return ""
    base_host = urllib.parse.urlparse(base_url).netloc.lower()
    skip_hosts = (
        "facebook.com", "twitter.com", "x.com", "whatsapp.com", "t.me",
        "instagram.com", "youtube.com", "youtu.be", "pinterest.com",
        "linkedin.com/share", "mailto:", "javascript:",
    )
    links = re.findall(r'<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>', raw_html, flags=re.S | re.I)
    for href, inner in links:
        low_href = href.lower()
        if any(s in low_href for s in skip_hosts):
            continue
        host = urllib.parse.urlparse(href).netloc.lower()
        if host == base_host:
            continue
        label = strip_html(inner).lower()
        if any(k in label for k in ("apply", "application", "official", "register", "portal", "form")):
            return href.strip()
        if any(k in low_href for k in ("apply", "forms.", "application", "airtable.com", "typeform.com")):
            return href.strip()
    return ""


def fetch_page_and_apply_text(url: str, max_chars: int = 2600) -> tuple[str, str, str]:
    if (
        not url
        or "news.google.com/rss/articles" in url
        or "t.me/" in url
        or "linkedin.com/" in url
    ):
        return "", "", ""

    page_text = ""
    raw_html = ""
    apply_url = ""
    apply_text = ""

    try:
        resp = requests.get(url, headers=HTTP_HEADERS, timeout=7, allow_redirects=True)
        if resp.status_code == 200 and "text/html" in resp.headers.get("Content-Type", ""):
            raw_html = resp.text
            m = re.search(r"<article[^>]*>(.*?)</article>", raw_html, flags=re.S | re.I)
            if not m:
                m = re.search(r"<main[^>]*>(.*?)</main>", raw_html, flags=re.S | re.I)
            chunk = m.group(1) if m else raw_html
            page_text = strip_html(chunk)[:max_chars]

            apply_url = extract_apply_url(chunk, resp.url)
            if apply_url and not any(d in apply_url.lower() for d in BLOCKED_DOMAINS):
                try:
                    ar = requests.get(apply_url, headers=HTTP_HEADERS, timeout=5, allow_redirects=True)
                    if ar.status_code == 200 and "text/html" in ar.headers.get("Content-Type", ""):
                        apply_text = strip_html(ar.text)[:1600]
                except Exception:
                    pass
    except Exception:
        pass

    return page_text, f"{apply_url} {raw_html[:12000]}", apply_text


def passes_title_prefilter(title: str, url: str = "") -> bool:
    low_title = (title or "").lower()
    low_url = (url or "").lower()

    if "youtu.be" in low_url or "youtube.com" in low_url:
        print(f"  [BLOCKED YouTube] {title[:70]}")
        return False
    for dom in BLOCKED_DOMAINS:
        if dom in low_url:
            print(f"  [BLOCKED domain '{dom}'] {title[:70]}")
            return False
    if re.search(r"\b\d+\+?\s+(best|top|fully funded|scholarships|opportunities|college)\b", low_title):
        print(f"  [BLOCKED listicle] {title[:70]}")
        return False

    for bad in TITLE_BLOCKED_KEYWORDS:
        if bad in low_title:
            print(f"  [BLOCKED title '{bad}'] {title[:70]}")
            return False
    return True


def passes_body_prefilter(title: str, body_text: str) -> bool:
    low_body = (body_text or "").lower()
    for dom in BLOCKED_DOMAINS:
        if dom in low_body:
            print(f"  [BLOCKED linked domain '{dom}'] {title[:70]}")
            return False
    for bad in BODY_BLOCKED_KEYWORDS:
        if bad in low_body:
            print(f"  [BLOCKED cost/rule '{bad}'] {title[:70]}")
            return False
    return True


def is_relevant_local_post(text: str) -> bool:
    low = (text or "").lower()
    if any(b in low for b in ["female applicants only", "female only", "women only", "exit exam"]):
        return False
    return any(term in low for term in LOCAL_JOB_RELEVANCE_TERMS)


def is_expired(deadline_str: str) -> bool:
    if not deadline_str or not re.match(r"^\d{4}-\d{2}-\d{2}$", deadline_str.strip()):
        return False
    try:
        d = datetime.date.fromisoformat(deadline_str.strip())
        return d < datetime.datetime.now(datetime.timezone.utc).date()
    except ValueError:
        return False


# ==================== DATA COLLECTORS ====================
def fetch_telegram_channels(channels: list) -> list:
    items = []
    broad_local_channels = {"ethiojobs", "etcareersjobs", "arifjobs"}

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
            for post_id, raw_msg in blocks[-8:]:
                text = strip_html(raw_msg)
                if len(text) < 40:
                    continue
                if ch_clean.lower() in broad_local_channels and not is_relevant_local_post(text):
                    continue
                first_line = text.split("\n")[0][:110]
                cat_hint = "Remote Intern / Job"
                low_t = text.lower()
                if any(k in low_t for k in ["transcrib", "translat", "amharic", "audio", "voice"]):
                    cat_hint = "Transcription / Language"
                elif "scholarship" in low_t:
                    cat_hint = "Bachelor's / Common App"
                items.append({
                    "title": first_line,
                    "url": f"https://t.me/{post_id}",
                    "content": text[:2000],
                    "source": f"Telegram @{ch_clean}",
                    "cat_hint": cat_hint,
                })
        except Exception as e:
            print(f"[WARN] Telegram scrape error (@{ch_clean}): {e}")
    return items


def fetch_direct_portals() -> list:
    items = []

    # 1. EthioScholarship (scholarship.et)
    for page_url, cat_hint in [
        ("https://scholarship.et/type/scholarships", "Bachelor's / Common App"),
        ("https://scholarship.et/country/worldwide", "Remote Intern / Job"),
    ]:
        try:
            r = requests.get(page_url, headers=HTTP_HEADERS, timeout=10)
            if r.status_code == 200:
                links = re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', r.text, flags=re.S | re.I)
                seen_local = set()
                for href, inner in links:
                    full_url = urllib.parse.urljoin("https://scholarship.et", href)
                    if full_url in seen_local:
                        continue
                    if not re.search(r"scholarship\.et/(scholarship|opportunity|opportunities|internships)/[^/?#]+", full_url):
                        continue
                    title = strip_html(inner)
                    if len(title) < 12 or len(title) > 160:
                        continue
                    seen_local.add(full_url)
                    items.append({
                        "title": title,
                        "url": full_url,
                        "content": title,
                        "source": "EthioScholarship",
                        "cat_hint": cat_hint,
                    })
                    if len(seen_local) >= 6:
                        break
        except Exception as e:
            print(f"[WARN] EthioScholarship error: {e}")

    # 2. Open Opportunities (openopportunities.org)
    for page_url, cat_hint in [
        ("https://openopportunities.org/opportunity-type/undergraduate/", "Bachelor's / Common App"),
        ("https://openopportunities.org/opportunity-type/internships/", "Remote Intern / Job"),
        ("https://openopportunities.org/", "Bachelor's / Common App"),
    ]:
        try:
            r = requests.get(page_url, headers=HTTP_HEADERS, timeout=10)
            if r.status_code == 200:
                links = re.findall(r'<a[^>]+href="(https://openopportunities\.org/[^"]+)"[^>]*>(.*?)</a>', r.text, flags=re.S | re.I)
                seen_local = set()
                for full_url, inner in links:
                    if full_url in seen_local:
                        continue
                    if any(skip in full_url for skip in ["/opportunity-type/", "/region/", "/country/", "/about", "/blog", "/contact", "/privacy", "/terms"]):
                        continue
                    if full_url.rstrip("/") == "https://openopportunities.org":
                        continue
                    title = strip_html(inner)
                    if len(title) < 15 or len(title) > 170 or "view opportunity" in title.lower():
                        continue
                    seen_local.add(full_url)
                    items.append({
                        "title": title,
                        "url": full_url,
                        "content": title,
                        "source": "Open Opportunities",
                        "cat_hint": cat_hint,
                    })
                    if len(seen_local) >= 5:
                        break
        except Exception as e:
            print(f"[WARN] Open Opportunities error: {e}")

    # 3. ETcareers (etcareers.com/jobs — source behind Gursha Jobs)
    try:
        r = requests.get("https://etcareers.com/jobs", headers=HTTP_HEADERS, timeout=10)
        if r.status_code == 200:
            links = re.findall(r'<a[^>]+href="([^"]*etcareers\.com/job/[^"]+|/job/[^"]+)"[^>]*>(.*?)</a>', r.text, flags=re.S | re.I)
            seen_local = set()
            for href, inner in links:
                full_url = urllib.parse.urljoin("https://etcareers.com", href)
                if full_url in seen_local:
                    continue
                title = strip_html(inner)
                if len(title) < 8 or len(title) > 150:
                    continue
                if not is_relevant_local_post(title):
                    continue
                seen_local.add(full_url)
                items.append({
                    "title": title,
                    "url": full_url,
                    "content": f"Job posted on ETcareers (Ethiopia): {title}",
                    "source": "ETcareers (Gursha Jobs)",
                    "cat_hint": "Remote Intern / Job",
                })
                if len(seen_local) >= 6:
                    break
    except Exception as e:
        print(f"[WARN] ETcareers error: {e}")

    # 4. ArifJob (arifjob.com)
    try:
        r = requests.get("https://arifjob.com/feed/", headers=HTTP_HEADERS, timeout=8)
        if r.status_code == 200 and "<item>" in r.text:
            root = ET.fromstring(r.content)
            for item in root.findall(".//item")[:8]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                desc = strip_html(item.findtext("description") or "")
                if title and link and is_relevant_local_post(f"{title} {desc}"):
                    items.append({
                        "title": title,
                        "url": link,
                        "content": desc[:1800],
                        "source": "ArifJob",
                        "cat_hint": "Remote Intern / Job",
                    })
    except Exception as e:
        print(f"[WARN] ArifJob RSS error: {e}")

    return items


def fetch_linkedin_jobs() -> list:
    items = []
    for cat_hint, kw, loc, remote_only in LINKEDIN_QUERIES:
        params = {
            "keywords": kw,
            "location": loc,
            "start": "0",
        }
        if remote_only:
            params["f_WT"] = "2"
        url = (
            "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?"
            + urllib.parse.urlencode(params)
        )
        try:
            r = requests.get(url, headers=HTTP_HEADERS, timeout=10)
            if r.status_code != 200:
                continue
            cards = re.findall(r"<li[^>]*>(.*?)</li>", r.text, flags=re.S)
            count = 0
            for card in cards:
                link_m = re.search(r'href="(https://[^"]*linkedin\.com/jobs/view/[^"?]+)', card)
                title_m = re.search(r'base-search-card__title[^>]*>(.*?)</h3>', card, flags=re.S)
                comp_m = re.search(r'base-search-card__subtitle[^>]*>(.*?)</h4>', card, flags=re.S)
                loc_m = re.search(r'job-search-card__location[^>]*>(.*?)</span>', card, flags=re.S)
                if not link_m or not title_m:
                    continue
                jurl = link_m.group(1).strip()
                jtitle = strip_html(title_m.group(1))
                jcomp = strip_html(comp_m.group(1)) if comp_m else "Company"
                jloc = strip_html(loc_m.group(1)) if loc_m else loc
                if not jtitle:
                    continue
                full_title = f"{jtitle} at {jcomp}"
                items.append({
                    "title": full_title,
                    "url": jurl,
                    "content": f"LinkedIn Job: {jtitle} | Company: {jcomp} | Location: {jloc} | Remote Filter: {remote_only} | Query: {kw}",
                    "source": "LinkedIn Jobs",
                    "cat_hint": cat_hint,
                })
                count += 1
                if count >= 4:
                    break
            time.sleep(0.8)
        except Exception as e:
            print(f"[WARN] LinkedIn guest search error ({kw}): {e}")
    return items


def fetch_remotive() -> list:
    items = []
    endpoints = [
        ("Remote Intern / Job", "https://remotive.com/api/remote-jobs?search=flutter&limit=10"),
        ("Remote Intern / Job", "https://remotive.com/api/remote-jobs?search=intern&limit=15"),
        ("Transcription / Language", "https://remotive.com/api/remote-jobs?search=transcription&limit=10"),
        ("Transcription / Language", "https://remotive.com/api/remote-jobs?search=translator&limit=10"),
        ("Remote Intern / Job", "https://remotive.com/api/remote-jobs?category=software-dev&limit=25"),
    ]
    seen_local = set()
    for cat_hint, ep in endpoints:
        try:
            r = requests.get(ep, headers=HTTP_HEADERS, timeout=10)
            jobs = r.json().get("jobs", [])
            for job in jobs:
                jurl = job.get("url", "")
                if not jurl or jurl in seen_local:
                    continue
                title = job.get("title", "")
                low_title = title.lower()
                allowed_terms = [
                    "intern", "junior", "entry", "flutter", "mobile", "dart",
                    "python", "transcrib", "translat", "audio", "annotat", "amharic",
                ]
                if not any(k in low_title for k in allowed_terms):
                    continue
                if any(k in low_title for k in ["senior", "lead", "staff", "principal", "manager", "architect"]):
                    continue
                loc = (job.get("candidate_required_location") or "").lower()
                if loc and not any(w in loc for w in ["worldwide", "anywhere", "africa", "emea", "global"]):
                    continue
                seen_local.add(jurl)
                items.append({
                    "title": f"{title} at {job.get('company_name', 'Company')}",
                    "url": jurl,
                    "content": (
                        f"100% Remote Job | Location: {job.get('candidate_required_location')} | "
                        f"Salary: {job.get('salary')} | "
                        + strip_html(job.get("description", ""))[:1800]
                    ),
                    "source": "Remotive",
                    "cat_hint": cat_hint,
                })
        except Exception as e:
            print(f"[WARN] Remotive error: {e}")
    return items


def fetch_rss_feeds() -> list:
    items = []
    for source_name, feed_url in RSS_FEEDS:
        try:
            r = requests.get(feed_url, headers=HTTP_HEADERS, timeout=10)
            if r.status_code != 200:
                continue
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
                        "source": source_name,
                        "cat_hint": "Scholarship / Tech / Grant",
                    })
        except Exception as e:
            print(f"[WARN] RSS error ({source_name}): {e}")
    return items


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
            for item in root.findall(".//item")[:4]:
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


def interleave_buckets(*buckets: list) -> list:
    mixed = []
    for group in itertools.zip_longest(*buckets):
        for item in group:
            if item is not None:
                mixed.append(item)
    return mixed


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
        content=item["content"][:2800],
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
            if resp.status_code in (400, 404):
                print(f"  [INFO] Model {model} returned {resp.status_code}, trying fallback...")
                continue
            if resp.status_code == 429:
                print(f"  [WARN] Rate limit (429) on {model}, waiting 5s...")
                time.sleep(5)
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
            print(f"  [WARN] Gemini error on {model}: {e}")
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
        f"🛡️ <b>ማረጋገጫ:</b> 0 ብር ወጪ (Zero Out-of-Pocket Verified)\n\n"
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
            if ch:
                state["removed_channels"] = [
                    r for r in state["removed_channels"] if r.lower() != ch.lower()
                ]
                if ch.lower() not in {c.lower() for c in state["channels"]}:
                    state["channels"].append(ch)
            tg_api("sendMessage", {"chat_id": chat_id, "text": f"✅ @{ch} ወደ ዝርዝሩ ተጨምሯል።"})
        elif text.startswith("/remove "):
            ch = text.split(" ", 1)[1].strip().lstrip("@")
            state["channels"] = [c for c in state["channels"] if c.lower() != ch.lower()]
            if ch and ch.lower() not in {r.lower() for r in state["removed_channels"]}:
                state["removed_channels"].append(ch)
            tg_api("sendMessage", {"chat_id": chat_id, "text": f"🗑️ @{ch} ከዝርዝሩ ተወግዷል።"})
        elif text == "/channels":
            lst = "\n".join(f"• @{c}" for c in state["channels"]) or "ምንም ቻናል የለም"
            tg_api("sendMessage", {"chat_id": chat_id, "text": f"📡 የሚፈተሹ ቻናሎች:\n{lst}"})
        elif text == "/status":
            now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            tg_api("sendMessage", {
                "chat_id": chat_id,
                "text": (
                    f"🟢 MeritRadar AI v10.2 (Zero-Cost + Anti-AI Shield) እየሠራ ነው!\n"
                    f"• Verified Opportunities: {len(state['opportunities'])}\n"
                    f"• Active TG Channels: {len(state['channels'])}\n"
                    f"• Saved: {len(state['saved_ids'])} | Applied: {len(state['applied_ids'])}\n"
                    f"• Last Check: {now_utc}"
                ),
            })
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
  <title>MeritRadar AI — Zero-Cost Student Opportunity Dashboard</title>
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
    <p class="sub">Zero-Out-of-Pocket Undergraduate Scholarships, Transcription Gigs, Remote Internships &amp; Scam-Shield Radar — Built by Natnael Feyera</p>
    <div class="stats">
      <div class="stat"><div class="val">{len(opps)}</div><div class="lbl">Verified Zero-Cost Opportunities</div></div>
      <div class="stat"><div class="val">{len(saved_set)}</div><div class="lbl">Saved for Deadlines</div></div>
      <div class="stat"><div class="val">{len(applied_set)}</div><div class="lbl">Applied</div></div>
      <div class="stat"><div class="val" style="font-size:1rem">{now_utc}</div><div class="lbl">Last Autonomous Scan</div></div>
    </div>
    <input id="q" class="search" type="text" placeholder="Search scholarships, Flutter, transcription, UN, Maroset..." />
    <div class="filters">
      <button class="pill active" data-f="all">All</button>
      <button class="pill" data-f="bachelor">Bachelor's</button>
      <button class="pill" data-f="tech">Tech</button>
      <button class="pill" data-f="job">Jobs</button>
      <button class="pill" data-f="transcription">Transcription</button>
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
        if (activeFilter === "job" && !(cat.includes("job") || cat.includes("intern"))) return false;
        if (activeFilter === "transcription" && !(cat.includes("transcription") || cat.includes("language"))) return false;
        if (activeFilter === "saved" && !o.is_saved) return false;
        if (q) {{
          const hay = (o.title + " " + o.category + " " + o.source + " " + o.funding + " " + o.amharic_advice + " " + o.eligibility).toLowerCase();
          if (!hay.includes(q)) return false;
        }}
        return true;
      }});

      if (!filtered.length) {{
        listEl.innerHTML = '<div class="empty">No matching zero-cost opportunities yet.</div>';
        return;
      }}

      listEl.innerHTML = filtered.map(o => `
        <div class="card">
          <div class="top">
            <span class="tag">${{esc(o.category)}} • ${{esc(o.source)}}</span>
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
    recent = list(reversed(state["opportunities"]))[:20]
    rows = "\n".join(
        f"| {o['category']} | [{o['title'].replace('|', '-')}]({o['url']}) | {o['source']} | {o['funding']} | {o['deadline']} | {o['score']}/100 |"
        for o in recent
    )
    readme = (
        f"# 🚀 MeritRadar AI (Zero-Cost Student Edition v10.2)\n\n"
        f"Autonomous zero-out-of-pocket undergraduate scholarship, transcription gig, student hackathon, and remote internship tracker built by **Natnael Feyera**.\n\n"
        f"- **Live Dashboard:** https://natifeyera16-byte.github.io/MeritRadar-AI/\n"
        f"- **Last Autonomous Scan:** `{now_utc}`\n"
        f"- **Verified Zero-Cost Opportunities:** `{len(state['opportunities'])}`\n"
        f"- **Monitored Sources:** EthioScholarship, Open Opportunities, UN Careers, LinkedIn, Maroset, ArifJobs, Ethiojobs, ETcareers, Afriwork, Remotive & Global RSS Feeds\n\n"
        f"## Latest Verified Opportunities\n\n"
        f"| Category | Opportunity | Source | Funding / Pay | Deadline | Score |\n"
        f"|---|---|---|---|---|---|\n"
        f"{rows}\n"
    )
    with open("README.md", "w", encoding="utf-8") as f:
        f.write(readme)


# ==================== MAIN AUTONOMOUS LOOP ====================
def main() -> None:
    print("🚀 MeritRadar AI v10.2 (Zero Out-of-Pocket + Anti-AI Shield) starting...")
    state = load_state()

    process_telegram_updates(state)
    send_deadline_reminders(state)

    tg_items = fetch_telegram_channels(state["channels"])
    portal_items = fetch_direct_portals()
    linkedin_items = fetch_linkedin_jobs()
    remotive_items = fetch_remotive()
    rss_items = fetch_rss_feeds()
    news_items = fetch_google_news()

    print(
        f"📡 Collected raw candidates -> TG: {len(tg_items)}, Portals: {len(portal_items)}, "
        f"LinkedIn: {len(linkedin_items)}, Remotive: {len(remotive_items)}, "
        f"RSS: {len(rss_items)}, WebSearch: {len(news_items)}"
    )

    candidates = interleave_buckets(
        tg_items, portal_items, linkedin_items, remotive_items, rss_items, news_items
    )

    seen_set = set(state["seen_urls"])
    seen_titles = {normalize_title(o.get("title", "")) for o in state["opportunities"]}
    sent_count = 0
    ai_calls = 0

    for item in candidates:
        if sent_count >= MAX_NEW_ALERTS_PER_RUN or ai_calls >= MAX_AI_CALLS_PER_RUN:
            break

        url = item.get("url", "").strip()
        raw_norm_title = normalize_title(item.get("title", ""))
        if not url or url in seen_set or raw_norm_title in seen_titles:
            continue

        if not passes_title_prefilter(item["title"], url):
            seen_set.add(url)
            state["seen_urls"].append(url)
            continue

        if not passes_body_prefilter(item["title"], item.get("content", "")):
            seen_set.add(url)
            state["seen_urls"].append(url)
            continue

        page_text, raw_links_chunk, apply_text = fetch_page_and_apply_text(url)
        combined_fetched = f"{page_text}\n{raw_links_chunk}\n{apply_text}"
        if combined_fetched.strip():
            if not passes_body_prefilter(item["title"], combined_fetched):
                seen_set.add(url)
                state["seen_urls"].append(url)
                continue
            if page_text:
                item["content"] = f"{item['content']}\n\nARTICLE TEXT:\n{page_text}"
            if apply_text:
                item["content"] = f"{item['content']}\n\nAPPLY FORM TEXT:\n{apply_text[:900]}"

        ai_calls += 1
        result = evaluate_with_gemini(item)
        if not result:
            continue

        seen_set.add(url)
        state["seen_urls"].append(url)

        if not result.get("keep"):
            print(f"  [AI REJECTED] {item['title'][:60]} -> {result.get('reason', '')}")
            time.sleep(1.5)
            continue

        score = int(result.get("score", 0))
        deadline = str(result.get("deadline", "Rolling")).strip()
        final_title = result.get("title") or item["title"]
        norm_final = normalize_title(final_title)

        if score < MIN_SCORE or is_expired(deadline) or norm_final in seen_titles:
            print(f"  [SKIPPED score={score} dl={deadline}] {final_title[:60]}")
            time.sleep(1.5)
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
            "funding": result.get("funding", "Zero Out-of-Pocket / Fully Funded"),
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
        time.sleep(2.0)

    save_state(state)
    generate_dashboard(state)
    generate_readme(state)
    print(f"✅ Scan complete. AI calls: {ai_calls} | Sent: {sent_count} new zero-cost opportunities.")


if __name__ == "__main__":
    main()
