"""
MeritRadar AI — zero-cost opportunity scout for Natnael Feyera (Nati).

Categories (only these four):
  Scholarship | Volunteer | Tutoring | Remote

Design rules:
- Broad coverage: scholarships/fellowships in ALL fields (not only CS/IT),
  volunteer programmes, Addis Ababa tutoring jobs, and remote freelance /
  internship / tech jobs.
- Only hard filters: expired, application fee / out-of-pocket cost,
  Ethiopia excluded, strict anti-AI bans (incl. SPAR / MATS), scams, and
  Master's / Doctorate (PhD) / postgraduate-only programmes. Nati is a
  2nd-year undergraduate, so scholarships must be Bachelor/undergraduate
  level (or clearly open to undergraduate students).
- Personalised to Nati only: no passport yet, no TOEFL/IELTS/Duolingo/
  SAT/ACT (medium-of-instruction letter instead), Addis Ababa tutoring
  near Addisu Gebeya / 4 Kilo / 6 Kilo or online, Math/Physics/Chemistry
  tutoring (KG-11), Amharic/English voice and writing, voice-over / news
  reading, translation/transcription, and Junior / Intern / Entry-level
  Web Development or AI-assisted Website Development (HTML, CSS, JS,
  GitHub, AI tools) with no upfront payment. Flutter / mobile-app roles,
  Senior/Mid-level roles and roles requiring 2+ years of experience are
  excluded; drafts must never claim skills Nati does not have.
  De-duplication (canonical URL + normalised title in seen.json) keeps
  the same listing from repeating, so MeritRadar stays different from
  the Mon/Wed/Fri scout reports.
- One failing source, channel, page, or item must never stop the whole run:
  every collector and every candidate is wrapped in its own try/except, and
  main() always tries to save state + regenerate dashboard/README at the end.
"""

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


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, "") or default))
    except (TypeError, ValueError):
        return default


SEEN_FILE = os.environ.get("SEEN_FILE", "seen.json")
# Generous caps, tunable from GitHub Actions env vars. The dashboard always
# shows every stored opportunity, grouped by category — no small display cap.
# Telegram alerts are capped so the bot never floods Nati: at most 3 per
# run and 5 per day (the scout runs twice a day). The dashboard still
# stores and shows every valid opportunity.
# Hard caps: even if the workflow env says more, never flood Telegram.
MAX_NEW_ALERTS_PER_RUN = min(_env_int("MAX_NEW_ALERTS_PER_RUN", 3), 3)
MAX_TELEGRAM_ALERTS_PER_DAY = min(_env_int("MAX_TELEGRAM_ALERTS_PER_DAY", 5), 5)
MAX_AI_CALLS_PER_RUN = _env_int("MAX_AI_CALLS_PER_RUN", 250)
MIN_SCORE = _env_int("MIN_SCORE", 60)
TG_POSTS_PER_CHANNEL = _env_int("TG_POSTS_PER_CHANNEL", 30)
MAX_STORED_OPPORTUNITIES = _env_int("MAX_STORED_OPPORTUNITIES", 5000)
MAX_SEEN_URLS = _env_int("MAX_SEEN_URLS", 20000)

CATEGORIES = ["Scholarship", "Volunteer", "Tutoring", "Remote"]
CATEGORY_LABELS = {
    "Scholarship": "Scholarship — ስኮላርሺፕ",
    "Volunteer": "Volunteer — የበጎ ፈቃድ",
    "Tutoring": "Tutoring — የማስጠናት ስራ",
    "Remote": "Remote — የርቀት ስራ",
}

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 15; Pixel 8) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9,am;q=0.8",
}

# ==================== TELEGRAM CHANNELS ====================
# Public channels read through https://t.me/s/<channel>. This is only a
# starting list — the user can add/remove channels from Telegram with
# /add and /remove, and web/RSS/portal sources below widen coverage further.
DEFAULT_TG_CHANNELS = [
    "freelance_ethio",
    "afriworkamharic",
    "arifjobs",
    "josad_software",
    "opportunitydesk",
    "ethiojobsofficial",
    "Maroset",
    "marosetplatform",
    "etcareersjobs",
    "scholarshipopportunities",
    "hahujobs",
    "geezjobs_ethiopia",
    "opportunitiesforafricans",
    "opcorners",
    "youthopportunitieshub",
    "scholarshipsforafricans",
    "remotejobsethiopia",
]

# Old channel names that were verified on 2026-12-24 to have no readable
# public preview under that name; map saved copies to the real channel.
RENAMED_TG_CHANNELS = {
    "afriwork": "freelance_ethio",
    "ethiojobs": "ethiojobsofficial",
    "geezjobs": "geezjobs_ethiopia",
    "opportunitiescorners": "opcorners",
}

# Names with no readable public channel (verified 2026-12-24); drop them
# even if an old seen.json still lists them.
DEAD_TG_CHANNELS = {
    "aaunetwork",
    "ethioscholarship",
    "afriworket",
    "jobsinethiopia",
    "tutorjobsethiopia",
}

# Channels whose posts are mostly general local jobs: keep only posts that
# look relevant to Nati, so the AI budget is spent on real candidates.
BROAD_LOCAL_CHANNELS = {
    "ethiojobsofficial", "etcareersjobs", "arifjobs", "freelance_ethio",
    "afriworkamharic", "hahujobs", "geezjobs_ethiopia", "maroset",
    "marosetplatform",
}


# ==================== TARGETED WEB SEARCH QUERIES ====================
def build_search_queries() -> list:
    """Search queries with a dynamic year (never hard-coded)."""
    year = datetime.datetime.now(datetime.timezone.utc).year
    years = f"{year} OR {year + 1}"
    return [
        # Scholarships & fellowships — all fields, fully funded, zero fee
        ("Scholarship", f'fully funded bachelor undergraduate scholarship Ethiopia OR Africa -master -phd -postgraduate "no application fee" {years}'),
        ("Scholarship", f'site:scholarship.et "fully funded" bachelor undergraduate scholarship {years}'),
        ("Scholarship", f'site:openopportunities.org scholarship OR fellowship "fully funded" {years}'),
        ("Scholarship", f'international fellowship youth leadership fully funded travel stipend Africa {years}'),
        ("Scholarship", f'fully funded summer school OR exchange programme undergraduate Africa flights accommodation {years}'),
        ("Scholarship", f'Mastercard Foundation OR Stipendium Hungaricum OR MEXT OR "fully funded" bachelor scholarship Ethiopia {years}'),
        ("Scholarship", f'fully funded undergraduate youth conference Africa flights accommodation no application fee {years}'),
        # Volunteer — remote from Ethiopia or costs covered
        ("Volunteer", f'(site:unv.org OR "UN Volunteers" OR UNICEF OR "online volunteer") remote volunteer {years}'),
        ("Volunteer", f'remote volunteer opportunity Africa youth online programme {years}'),
        ("Volunteer", f'fully funded volunteer programme abroad flights accommodation stipend Africa {years}'),
        # Tutoring — Addis Ababa, home or online, from public Telegram + local sites
        ("Tutoring", 'site:t.me tutor OR tutoring OR "home tutor" Addis Ababa Mathematics Science English'),
        ("Tutoring", 'site:t.me ማስጠናት OR አስጠኚ OR tutor አዲስ አበባ'),
        ("Tutoring", 'private tutor job Addis Ababa home tutoring Mathematics Science English vacancy'),
        ("Tutoring", 'site:ethiojobs.net tutor OR tutoring OR teacher part-time Addis Ababa'),
        ("Tutoring", 'online tutor part-time remote Mathematics Science English Ethiopia'),
        # Remote freelance / internships / tech
        ("Remote", '"Amharic" (transcription OR translator OR "data annotation" OR "voice recording" OR "AI trainer") remote'),
        ("Remote", '("audio transcription" OR "speech to text") remote freelance Ethiopia OR Africa OR worldwide'),
        ("Remote", '("voice over" OR voiceover OR "news reader" OR "news reading" OR narrator) Amharic OR English remote freelance'),
        ("Remote", 'site:linkedin.com/jobs ("Junior Web Developer" OR "Web Development Intern" OR "Entry Level Web Developer") remote'),
        ("Remote", '("junior web developer" OR "web development intern" OR "entry level web developer" OR "AI website builder") remote HTML CSS JavaScript'),
        ("Remote", 'site:ethiojobs.net (intern OR junior OR remote OR "web developer" OR translator OR transcription OR tutor OR "voice over")'),
        ("Remote", f'student hackathon online free prize {years}'),
    ]


# ==================== RSS FEEDS ====================
RSS_FEEDS = [
    ("Opportunity Desk", "https://opportunitydesk.org/feed/"),
    ("Opportunities For Africans", "https://www.opportunitiesforafricans.com/feed/"),
    ("Opportunities Corners", "https://opportunitiescorners.com/feed/"),
    ("Youth Opportunities Hub", "https://youthopportunitieshub.com/feed/"),
    ("Opportunities For Youth", "https://opportunitiesforyouth.org/feed/"),
    ("Scholars4Dev", "https://www.scholars4dev.com/feed/"),
    ("ArifJob", "https://arifjob.com/feed/"),
    ("ReliefWeb Jobs", "https://reliefweb.int/jobs/rss.xml"),
]

# ==================== LINKEDIN GUEST SEARCH QUERIES ====================
LINKEDIN_QUERIES = [
    ("Remote", "Junior web developer", "Worldwide", True),
    ("Remote", "Web development intern", "Worldwide", True),
    ("Remote", "Entry level web developer", "Worldwide", True),
    ("Remote", "AI website builder", "Worldwide", True),
    ("Remote", "Amharic transcription", "Worldwide", False),
    ("Remote", "Amharic translator", "Worldwide", True),
    ("Remote", "Amharic voice over", "Worldwide", True),
    ("Remote", "News reader", "Ethiopia", False),
    ("Tutoring", "Online tutor Mathematics", "Worldwide", True),
    ("Tutoring", "Tutor", "Addis Ababa, Ethiopia", False),
    ("Volunteer", "Online volunteer", "Worldwide", True),
]

# ==================== PRE-FILTER BLOCKLISTS ====================
# Only the hard filters the user asked for: expired (checked by date),
# application-fee / out-of-pocket traps, Ethiopia excluded, strict anti-AI
# bans (SPAR / MATS), and scams. No field-of-study restriction.
BLOCKED_DOMAINS = [
    "sparai.org",
    "matsprogram.org",
]

TITLE_BLOCKED_KEYWORDS = [
    # Strict anti-AI programmes
    "spar spring", "spar fall", "spar summer", "spar winter",
    "spar fellowship", "spar ai", "sparai",
    "mats summer", "mats winter", "mats fellowship", "mats program",
    # Global UGRAD: Ethiopia is not an eligible country in the current cycle
    "global ugrad",
    "global undergraduate exchange program",
    # Not a real single opportunity
    "stories families should understand",
    "internships guide",
    "scholarship guide",
    "career guide",
    "how to get a scholarship",
    "everything you need to know about",
    "curated scholarships listing",
    "platform update",
    # Fee-charging / partial-funding traps
    "iapwe",
    "self-funded",
    "self funded",
    "partially funded",
    "partial scholarship",
    # Gender exclusion in title (female-only tutoring never reaches Nati)
    "female only", "females only", "female applicants only",
    "female candidates only", "women only", "ሴት ብቻ", "ሴቶች ብቻ",
    # Flutter/mobile/senior titles (also regex-filtered)
    "flutter", "mobile app developer", "senior developer",
    "senior web developer", "mid-level", "mid level",
]

BODY_BLOCKED_KEYWORDS = [
    # Out-of-pocket / hidden-cost traps
    "application fee is non-refundable",
    "non-refundable application fee",
    "delegate fee",
    "participation fee",
    "program fee required",
    "registration fee required",
    "membership fee required",
    "pay to apply",
    "pay a fee to apply",
    "application fee of $",
    "application fee: $",
    "iapwe",
    "upfront payment", "upfront fee", "pay upfront", "payment upfront",
    "training fee required", "equipment fee", "starter kit fee",
    # Ethiopia / citizenship exclusion
    "ethiopia is not eligible",
    "ethiopian citizens are not eligible",
    "not open to ethiopian",
    "only open to citizens of the united states",
    "must be a us citizen",
    "must be a u.s. citizen",
    # Gender exclusion (Nati is male; tutoring must be Male or Male/Female)
    "female applicants only",
    "female candidates only",
    "female only",
    "females only",
    "for females only",
    "gender: female",
    "sex: female",
    "women only",
    "ሴት ብቻ",
    "ሴቶች ብቻ",
    "ጾታ: ሴት",
    "ጾታ፡ ሴት",
    # Strict anti-AI / AI-detector / keystroke-tracking traps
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
    "ai-generated responses will be rejected",
    "ai detection",
    "ai detector",
    "screen all free-text responses with ai",
    "screened with ai",
    "grammarly-like tools",
    "we record how people use this form",
    "including what you type",
    "keystroke tracking",
    "sparai.org",
    "matsprogram.org",
]

RELEVANCE_TERMS = [
    "intern", "internship", "junior", "entry", "student", "part-time",
    "part time", "remote", "freelance", "entry level", "entry-level",
    "html", "css", "javascript", "website", "web developer", "web development",
    "voice over", "voiceover", "news reader", "news reading", "narrator",
    "python", "software", "developer", "programmer", "web", "tech",
    "data", "transcrib", "transcription", "translat", "amharic", "audio",
    "voice", "annotation", "label", "tutor", "teaching", "teacher",
    "volunteer", "scholarship", "fellowship", "hackathon", "grant",
    "trainee", "assistant", "summer school", "exchange", "ambassador",
    "ማስጠናት", "አስጠኚ", "ትምህርት", "ስኮላርሺፕ", "በጎ ፈቃድ",
]

# ==================== AI EVALUATION PROMPT ====================
STUDENT_EVAL_PROMPT = """
You are MeritRadar AI, a broad-coverage, ZERO-OUT-OF-POCKET opportunity scout for Natnael Feyera (Nati):
- Citizenship & Location: Male Ethiopian citizen living in Addis Ababa, Ethiopia.
- Financial Constraint (CRITICAL): Nati has $0 budget for applications, visas, flights, relocation, housing, or partial tuition. He MUST NOT pay money out of pocket.
- Education: 2nd-year Biotechnology undergraduate student at AASTU (3.98 CGPA). His field is Biotechnology — never describe him as a Computer Science student. He has completed 1 full year of study.
- Status: Independent solo undergraduate student. No registered company, no startup revenue, no completed Bachelor's degree yet.
- Documents: NO passport yet (application in progress) and NO TOEFL/IELTS/Duolingo/SAT/ACT. He has an English medium-of-instruction letter. Reject anything requiring those tests or a passport number to apply.
- Tutoring fit: Math/Physics/Chemistry Tutor (KG-11), near Addisu Gebeya, 4 Kilo, 6 Kilo and central Addis Ababa, or online/remote including Ethiopian diaspora families. Reject tutoring far outside those areas unless it is online.
- Skills & Projects: Amharic/English voice and writing, voice-over/news reading, Amharic/English translation and transcription, and a fast learner in Junior Web / AI-assisted Website Development (HTML, CSS, JS, GitHub, AI tools). MeritRadar AI is his project. NEVER claim Flutter, Dart, mobile-app development, senior experience, or any other skill he does not have.

Today's date (UTC): {today}

COVERAGE — search broadly, do not restrict by field of study. Use exactly one of these 4 categories:
1. "Scholarship": 100% fully funded Bachelor/undergraduate scholarships, fellowships and conferences in ANY field (leadership, science, tech, social impact, humanities, health, business, etc.), zero application fee, open to Ethiopians. BACHELOR / UNDERGRADUATE LEVEL ONLY: Nati is a 2nd-year undergraduate with no completed degree. Approve only programmes clearly open to undergraduate/Bachelor students (including summer schools, exchanges, and youth summits that cover all costs). NEVER approve a Master's, MSc, MA, MBA, MPhil, PhD, doctorate, doctoral, postdoc, postgraduate or graduate-school programme, even if it is fully funded.
2. "Volunteer": trustworthy volunteer programmes done remotely/online from Ethiopia, or in person with travel, housing, and living costs fully covered.
3. "Tutoring": private/home tutoring in Addis Ababa or remote/online tutoring (Math, Physics, Chemistry, KG-11), including postings from public Telegram channels and Ethiopian job sites. GENDER RULE: keep only tutoring posts that are Male, Male/Female, or do not restrict gender; reject every "Female only" / "ሴት ብቻ" tutoring post.
4. "Remote": remote freelance, internship, part-time, junior or entry-level roles only — Junior Web Development, AI Website Builder / AI-assisted website development (HTML, CSS, JS, GitHub, AI tools), voice-over/news reading, Amharic-English translation, transcription, data annotation, and other remote work open from Ethiopia with no upfront payment.

HARD REJECT ({{"keep": false, "reason": "..."}}) ONLY IF ANY OF THESE APPLY:
1. OUT-OF-POCKET COST: any application/programme/delegate fee, or an abroad programme where Nati must pay his own flight, visa, housing, or living costs; partial scholarships that leave major costs unpaid; pay-to-join platforms (e.g., IAPWE).
2. ETHIOPIA EXCLUDED: Ethiopia / Ethiopian citizens are not eligible, the role requires living in another specific country, or it is female-only.
3. EXPIRED: the exact deadline is earlier than {today}.
4. STRICT ANTI-AI BAN: explicitly forbids AI writing/editing/translation assistance, screens answers with AI detectors, records typing/keystrokes, or is SPAR (sparai.org) / MATS (matsprogram.org).
5. SCAM OR NOT A REAL OPPORTUNITY: asks for payment to apply or get hired, a pure news article, a video, a generic guide/listicle, or a generic channel announcement ("Join channel" / "Subscribe") with no direct application link or contact and no single concrete opportunity.
6. WRONG STUDY LEVEL (HARD REJECT, no exceptions): Master's / MSc / MA / MBA / MPhil / PhD / doctorate / doctoral / postdoc / postgraduate / graduate-school programmes, anything that requires a completed Bachelor's degree, and scholarships whose level is not clearly undergraduate/Bachelor/student. "Mastercard Foundation" and "masterclass" are NOT Master's programmes.
7. DOCUMENTS NATI DOES NOT HAVE (HARD REJECT): requires TOEFL, IELTS, Duolingo English Test, SAT or ACT scores (he only has a medium-of-instruction letter), or requires a passport number at application stage (his passport is not issued yet).
8. CLEARLY INELIGIBLE FOR NATI: a legally registered company/revenue, Senior or Mid-level roles, or any role requiring 2 or more years of experience.
9. WRONG TECH ROLE (HARD REJECT): Flutter, Dart, mobile-app, Android/iOS or React Native developer roles. Nati does not claim those skills.
10. UPFRONT PAYMENT (HARD REJECT): any job asking Nati to pay upfront for training, equipment, a starter kit, registration or access before earning.
For non-scholarship items with unclear eligibility, keep and score lower; for scholarships, unclear level means reject.

APPROVE ({{"keep": true}}) when the cost to Nati is $0 and he can realistically apply from Ethiopia (or, for tutoring, in Addis Ababa / online).

AMHARIC LANGUAGE RULE (VERY IMPORTANT):
- "amharic_summary" and "amharic_advice" must be clean, natural, correctly spelled Amharic in Ethiopic script only.
- Never mix in Latin letters inside Amharic words (write "ይህ", never "ይhi" or "ይhህ"), never use letters from any other script, and never leave half-translated English words (write "የምርምር ህብረት" or keep the official English name in full, never "ellowship").
- Official programme names may stay in English, written in full.

RETURN STRICT JSON ONLY:
{{
  "keep": true or false,
  "reason": "short reason if rejected",
  "score": integer 0 to 100,
  "category": "Scholarship" | "Volunteer" | "Tutoring" | "Remote",
  "title": "Clean concise opportunity title (official name)",
  "amharic_summary": "1-2 short natural Amharic sentences explaining the opportunity and confirming it costs 0 birr",
  "amharic_advice": "1-2 short natural Amharic sentences tailored to Nati",
  "level": "Bachelor's / Undergraduate" | "Student" | "Junior / Intern" | "Freelance / Remote" | "Volunteer" | "Tutor",
  "funding": "e.g., 100% Fully Funded (Tuition, Flights, Housing, Stipend) or Paid Remote (0 Cost)",
  "deadline": "YYYY-MM-DD if an exact date is known, otherwise 'Rolling'",
  "eligibility": "1 short English sentence on eligibility",
  "next_step": "1 short concrete English action step",
  "proposal": "2-3 short, plain, human-sounding English sentences Nati can send when applying directly by email/form. Always describe him exactly as a \"2nd-year Biotechnology undergraduate student at AASTU (3.98 CGPA)\" — never as a Computer Science student. Only mention real skills: Math/Physics/Chemistry tutoring (KG-11), Amharic/English voice and writing, translation/transcription, or fast learning in Junior Web / AI-assisted Website Development (HTML, CSS, JS, GitHub, AI tools) when relevant. Never mention Flutter or skills he does not have. Leave empty for formal scholarship portals."
}}

OPPORTUNITY DATA:
Source: {source}
Category Hint: {cat_hint}
Title: {title}
URL: {url}
Content:
{content}
"""


# ==================== TEXT CLEANING & CATEGORY MAPPING ====================
# Known garbled fragments produced by earlier AI runs -> clean replacement.
# Regexes use word boundaries so correct words (e.g. "Fellowship") are safe.
_GARBLED_FIXES = [
    (r"ይhi\b", "ይህ"),
    (r"ይhህ", "ይህ"),
    (r"ይesob\b", "የMESOB"),
    (r"^ይs\s", "ይህ "),
    (r"\bellowship\b", "fellowship"),
    (r"ከቤተክርስቲያን ው[ጪጭ]", "ከቤት ውጭ"),
    (r"ዐውደ-ርዕይ", "ዝግጅት"),
    (r"ማሽን ኒንግ", "ማሽን ለርኒንግ"),
    (r"ለናቱኤል|ለናትናኤል", "ለናቲ"),
]

# Keep Ethiopic, Latin, digits and common punctuation; drop letters from any
# other script (Cyrillic, Arabic, Devanagari, CJK, Hangul, Thai, ...) that
# sometimes leak into AI-generated Amharic text.
_ALLOWED_TEXT_RE = re.compile(
    r"[^\u1200-\u137F\u0020-\u007E\u00A0-\u00FF\u2010-\u2027\u2030-\u205E"
    r"\u20A0-\u20BF\u2190-\u21FF\u2600-\u27BF\n]"
)


def clean_amharic_text(text) -> str:
    """Clean Amharic/English text: fix known garbling, strip foreign scripts."""
    cleaned = str(text or "")
    for pattern, good in _GARBLED_FIXES:
        cleaned = re.sub(pattern, good, cleaned)
    cleaned = _ALLOWED_TEXT_RE.sub("", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([።፣፤;:,.!?])", r"\1", cleaned)
    return cleaned.strip()


def safe_score(value) -> int:
    try:
        return max(0, min(100, int(float(value))))
    except (TypeError, ValueError):
        return 0


def normalize_deadline(value) -> str:
    """Return 'YYYY-MM-DD' when a real date can be parsed, else 'Rolling'."""
    raw = str(value or "").strip()
    if not raw or raw.lower() in ("rolling", "open", "ongoing", "n/a", "none"):
        return "Rolling"
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", raw)
    if m:
        try:
            return datetime.date(
                int(m.group(1)), int(m.group(2)), int(m.group(3))
            ).isoformat()
        except ValueError:
            return "Rolling"
    for fmt in ("%d %B %Y", "%B %d, %Y", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y"):
        try:
            return datetime.datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    return "Rolling"


def is_expired(deadline_str) -> bool:
    deadline = normalize_deadline(deadline_str)
    if deadline == "Rolling":
        return False
    try:
        return datetime.date.fromisoformat(deadline) < datetime.datetime.now(
            datetime.timezone.utc
        ).date()
    except ValueError:
        return False


def guess_category(title: str = "", content: str = "", old_category: str = "") -> str:
    """Map any old/free-text category onto the 4 current categories."""
    old = str(old_category or "").strip()
    if old in CATEGORIES:
        base = old
    else:
        low_old = old.lower()
        if "transcription" in low_old or "language" in low_old:
            base = "Remote"
        elif "bachelor" in low_old or "common app" in low_old:
            base = "Scholarship"
        elif "grant" in low_old or "summit" in low_old:
            base = "Scholarship"
        elif "tech" in low_old or "hackathon" in low_old:
            base = "Remote"
        elif "volunteer" in low_old:
            base = "Volunteer"
        elif "tutor" in low_old:
            base = "Tutoring"
        else:
            base = "Remote"

    text = f"{title} {content}".lower()
    if any(k in text for k in ("tutor", "tutoring", "ማስጠናት", "አስጠኚ")):
        return "Tutoring"
    if any(k in text for k in ("volunteer", "volunteering", "unv", "በጎ ፈቃድ", "ambassador program")):
        return "Volunteer"
    if any(k in text for k in ("scholarship", "fellowship", "summer school", "exchange program")):
        return "Scholarship"
    return base



# ==================== STUDY-LEVEL FILTER (BACHELOR ONLY) ====================
# Nati is a 2nd-year undergraduate. Master's / Doctorate items must never
# reach the dashboard or Telegram. "Mastercard Foundation" (a Bachelor
# scholarship) and "masterclass" are deliberately NOT matched.
_POSTGRAD_PATTERNS = [
    r"\bmaster'?s\b", r"\bmasters\b(?!\s+foundation)",
    r"\bmaster\s+(degree|programme|program|studies|student|scholarship)\b",
    r"\bm\.?sc\.?\b", r"\bmba\b", r"\bmphil\b", r"\bmres\b",
    r"\bm\.?a\.?\s+(degree|programme|program|scholarship|in)\b",
    r"\bph\.?d\.?\b", r"\bdphil\b", r"\bdoctorate\b", r"\bdoctoral\b",
    r"\bpost-?doctoral\b", r"\bpostdoc\b", r"\bpost-?graduate\b",
    r"\bgraduate\s+(school|programme|program|studies|scholarship|student|degree|level)\b",
    r"\bfor\s+graduates\s+only\b",
    r"ማስተርስ", r"ዶክትሬት", r"ፒኤችዲ",
]
_POSTGRAD_RE = re.compile("|".join(_POSTGRAD_PATTERNS), re.I)
_UNDERGRAD_RE = re.compile(
    r"\b(undergraduate|bachelor'?s|bachelors|first[- ]degree|"
    r"b\.?sc\.?|b\.?a\.?\s+(degree|programme|program))\b", re.I)
_REQUIRES_DEGREE_RE = re.compile(
    r"(must|required to|applicants? (must|should)|candidates? (must|should))"
    r"[^.]{0,60}(hold|have|completed|obtained|earned|possess)"
    r"[^.]{0,40}(bachelor|first degree|university degree)"
    r"|bachelor'?s degree (is )?required"
    r"|completed (a |their |his |her )?bachelor"
    r"|degree holders? only", re.I)
_TEST_REQUIRED_RE = re.compile(
    r"(toefl|ielts|duolingo|sat|act)[^.]{0,50}(required|must|minimum|score of)"
    r"|(required|must)[^.]{0,50}(toefl|ielts|duolingo)"
    r"|valid (toefl|ielts) (score|certificate) (is )?required", re.I)
_PASSPORT_REQUIRED_RE = re.compile(
    r"passport (number|copy|scan)[^.]{0,40}(required|must|mandatory)"
    r"|(must|required to)[^.]{0,40}(have|hold|upload|provide)[^.]{0,30}passport", re.I)


def _level_text(*parts) -> str:
    text = " ".join(str(x or "") for x in parts).lower()
    text = text.replace("mastercard", " ").replace("masterclass", " ")
    # "undergraduate" must never trigger the "graduate" patterns.
    text = text.replace("undergraduate", " bachelorlevel ")
    text = text.replace("under-graduate", " bachelorlevel ")
    return text


def is_postgraduate_only(title: str = "", level: str = "",
                         eligibility: str = "", summary: str = "") -> bool:
    """True when an item is Master's/Doctorate/postgraduate level, or
    requires a completed Bachelor's degree. Mixed Bachelor+Master items
    that clearly include an undergraduate track are kept."""
    title_level = _level_text(title, level)
    if _POSTGRAD_RE.search(title_level):
        # Keep only if the title/level itself clearly includes Bachelor.
        return not _UNDERGRAD_RE.search(title_level)
    body = _level_text(eligibility, summary)
    if _REQUIRES_DEGREE_RE.search(body):
        return True
    if _POSTGRAD_RE.search(body) and not _UNDERGRAD_RE.search(body):
        return True
    return False


def requires_missing_documents(text: str = "") -> bool:
    """True when applying requires English tests Nati has not taken, or a
    passport he does not have yet."""
    low = str(text or "").lower()
    if "medium of instruction" in low or "medium-of-instruction" in low:
        return False
    return bool(_TEST_REQUIRED_RE.search(low) or _PASSPORT_REQUIRED_RE.search(low))



# ==================== ROLE / EXPERIENCE / EXPIRY FILTERS ====================
# Nati (31 Dec 2026): no Flutter/mobile-app roles, no Senior/Mid-level,
# nothing requiring 2+ years of experience, no expired programmes.
_EXCLUDED_ROLE_RE = re.compile(
    r"\bflutter\b|\bdart\s+(developer|development|programmer|engineer)\b"
    r"|\bmobile\s+(app\s+)?(developer|development|engineer|programmer)\b"
    r"|\b(android|ios)\s+(app\s+)?(developer|development|engineer)\b"
    r"|\breact\s+native\b|\bsenior\b|\bmid[- ]level\b|\bmidlevel\b"
    r"|\b(lead|principal|staff)\s+(web\s+|software\s+)?(developer|engineer)\b",
    re.I,
)
_EXP_YEARS_RE = re.compile(
    r"(\d+)\s*\+?\s*(?:-|\u2013|to)?\s*\d*\s*(?:years?|yrs?)\b[^.]{0,40}\bexperience\b"
    r"|\bexperience\b[^.]{0,30}(\d+)\s*\+?\s*(?:years?|yrs?)\b"
    r"|\b(two|three|four|five|six|seven|eight|nine|ten)\s*\+?\s*(?:years?|yrs?)\b[^.]{0,40}\bexperience\b",
    re.I,
)
_UPFRONT_RE = re.compile(
    r"upfront\s+(payment|fee|deposit)|pay\s+upfront|payment\s+upfront"
    r"|(training|equipment|starter kit|registration)\s+fee\s+(required|must)",
    re.I,
)
_MONTHS = {m: i + 1 for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"])}
_DATE_CTX_RE = re.compile(
    r"(deadline|apply by|applications? clos\w*|closing date|event date|"
    r"conference date|held on|takes place|starts? on|date\s*:)",
    re.I,
)


def _explicit_dates(text: str) -> list:
    dates = []
    low = str(text or "").lower()
    for d, mon, y in re.findall(
            r"\b(\d{1,2})(?:st|nd|rd|th)?\s+"
            r"(january|february|march|april|may|june|july|august|september|"
            r"october|november|december)\s+(\d{4})\b", low):
        try:
            dates.append(datetime.date(int(y), _MONTHS[mon], int(d)))
        except ValueError:
            pass
    for mon, d, y in re.findall(
            r"\b(january|february|march|april|may|june|july|august|"
            r"september|october|november|december)\s+(\d{1,2})"
            r"(?:st|nd|rd|th)?,?\s+(\d{4})\b", low):
        try:
            dates.append(datetime.date(int(y), _MONTHS[mon], int(d)))
        except ValueError:
            pass
    for y, m, d in re.findall(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", low):
        try:
            dates.append(datetime.date(int(y), int(m), int(d)))
        except ValueError:
            pass
    return dates


def has_expired_explicit_date(title: str = "", body: str = "") -> bool:
    """True when a deadline/event date written in the text has passed
    (e.g. an expired 2026 conference). Plain publication dates without
    deadline/event context do not block an item."""
    text = f"{title} {body}"
    if not _DATE_CTX_RE.search(text):
        return False
    today = datetime.datetime.now(datetime.timezone.utc).date()
    return any(d < today for d in _explicit_dates(text))


def is_excluded_role(title: str = "", body: str = "") -> bool:
    """Flutter/mobile-app, Senior/Mid-level, 2+ years experience, or
    upfront-payment roles must never reach Nati."""
    text = f"{title} {body}"
    if _EXCLUDED_ROLE_RE.search(str(title or "")):
        return True
    # In the body, only block clear role/experience requirements so a
    # passing mention (e.g. a company page) does not kill a good item.
    if re.search(r"\b(flutter|mobile app)\b[^.]{0,50}"
                 r"(developer|development|experience|required|skills?)",
                 str(body or ""), re.I):
        return True
    if _UPFRONT_RE.search(text):
        return True
    for m in _EXP_YEARS_RE.finditer(text):
        num = m.group(1) or m.group(2)
        if num and int(num) >= 2:
            return True
        if m.group(3):  # two/three/... years of experience
            return True
    return False


def is_blocked_opportunity(opp: dict) -> bool:
    """True for stored items that must never be shown: anti-AI programmes,
    Global UGRAD (Ethiopia ineligible this cycle), fee traps, expired,
    and every Master's / Doctorate / postgraduate item."""
    title = str(opp.get("title") or "")
    url = str(opp.get("url") or "")
    haystack = " ".join(
        str(opp.get(k) or "")
        for k in ("title", "url", "funding", "eligibility", "source")
    ).lower()
    if any(dom in haystack for dom in BLOCKED_DOMAINS):
        return True
    low_title = title.lower()
    if any(bad in low_title for bad in TITLE_BLOCKED_KEYWORDS):
        return True
    if any(bad in haystack for bad in ("iapwe", "pay to apply", "application fee of $")):
        return True
    if is_postgraduate_only(
        title, str(opp.get("level") or ""), str(opp.get("eligibility") or ""),
        str(opp.get("amharic_summary") or ""),
    ):
        return True
    if requires_missing_documents(
        f"{opp.get('eligibility', '')} {opp.get('amharic_summary', '')}"
    ):
        return True
    if is_excluded_role(
        title,
        f"{opp.get('level', '')} {opp.get('eligibility', '')} "
        f"{opp.get('amharic_summary', '')}",
    ):
        return True
    if is_expired(opp.get("deadline")):
        return True
    if has_expired_explicit_date(
        title, f"{opp.get('eligibility', '')} {opp.get('amharic_summary', '')}"
    ):
        return True
    return False


def sanitize_opportunity(opp) -> dict | None:
    """Return a clean copy of a stored opportunity, or None if unusable."""
    if not isinstance(opp, dict):
        return None
    title = clean_amharic_text(opp.get("title"))
    url = str(opp.get("url") or "").strip()
    if not title or not url:
        return None
    cleaned = dict(opp)
    cleaned["title"] = title
    cleaned["url"] = url
    cleaned["id"] = str(opp.get("id") or make_id(url))
    cleaned["source"] = clean_amharic_text(opp.get("source")) or "Web"
    cleaned["category"] = guess_category(
        title, str(opp.get("amharic_summary") or ""), str(opp.get("category") or "")
    )
    cleaned["score"] = safe_score(opp.get("score"))
    cleaned["deadline"] = normalize_deadline(opp.get("deadline"))
    for field in ("amharic_summary", "amharic_advice", "level", "funding",
                  "eligibility", "next_step", "proposal"):
        cleaned[field] = clean_amharic_text(opp.get(field))
    cleaned["proposal"] = fix_profile_text(cleaned.get("proposal") or "")
    cleaned["added_at"] = str(opp.get("added_at") or "")
    return cleaned


def visible_opportunities(state: dict) -> list:
    """All clean, non-blocked, non-expired opportunities, de-duplicated and
    sorted by deadline (soonest first, Rolling last), then score."""
    seen_keys = set()
    result = []
    for raw in state.get("opportunities") or []:
        try:
            opp = sanitize_opportunity(raw)
            if not opp or is_blocked_opportunity(opp):
                continue
            key = normalize_title(opp["title"]) or opp["url"].lower()
            if key in seen_keys:
                continue
            seen_keys.add(key)
            result.append(opp)
        except Exception as e:
            print(f"[WARN] Skipping unusable stored opportunity: {e}")
    result.sort(
        key=lambda o: (
            o["deadline"] == "Rolling",
            o["deadline"],
            -o["score"],
            o["title"].lower(),
        )
    )
    return result


# ==================== STATE MANAGEMENT ====================
def make_id(url: str) -> str:
    return hashlib.md5(str(url).encode("utf-8")).hexdigest()[:10]


def normalize_title(title: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", " ", str(title or "").lower()).strip()
    return cleaned[:60]


def _as_str_list(value) -> list:
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value if str(v).strip()]
    return []


def load_state() -> dict:
    """Load seen.json defensively: corrupt JSON or wrong types never crash."""
    default = {
        "seen_urls": [],
        "opportunities": [],
        "saved_ids": [],
        "applied_ids": [],
        "channels": list(DEFAULT_TG_CHANNELS),
        "removed_channels": [],
        "last_update_id": 0,
        "reminded": {},
        "telegram_alerts": {"date": "", "count": 0},
    }
    if not os.path.exists(SEEN_FILE):
        return default
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print(f"[WARN] Could not parse {SEEN_FILE}: {e}")
        return default

    try:
        if isinstance(data, list):
            default["seen_urls"] = _as_str_list(data)
            return default
        if not isinstance(data, dict):
            return default

        default["seen_urls"] = list(
            dict.fromkeys(_as_str_list(data.get("seen_urls") or data.get("seen")))
        )
        opps = data.get("opportunities") or data.get("items") or []
        default["opportunities"] = opps if isinstance(opps, list) else []
        default["saved_ids"] = list(
            dict.fromkeys(_as_str_list(data.get("saved_ids") or data.get("saved")))
        )
        default["applied_ids"] = list(
            dict.fromkeys(_as_str_list(data.get("applied_ids") or data.get("applied")))
        )
        removed = _as_str_list(data.get("removed_channels"))
        default["removed_channels"] = removed
        saved_ch = _as_str_list(data.get("channels") or data.get("telegram_channels"))
        merged, seen_low = [], set()
        for ch in DEFAULT_TG_CHANNELS + saved_ch:
            clean = ch.lstrip("@").strip()
            low = clean.lower()
            if low in DEAD_TG_CHANNELS:
                continue
            clean = RENAMED_TG_CHANNELS.get(low, clean)
            low = clean.lower()
            if low and low not in seen_low:
                seen_low.add(low)
                merged.append(clean)
        removed_low = {
            RENAMED_TG_CHANNELS.get(r.lower(), r).lower() for r in removed
        }
        default["channels"] = [c for c in merged if c.lower() not in removed_low]
        try:
            default["last_update_id"] = int(data.get("last_update_id") or 0)
        except (TypeError, ValueError):
            default["last_update_id"] = 0
        reminded = data.get("reminded")
        default["reminded"] = reminded if isinstance(reminded, dict) else {}
        alerts = data.get("telegram_alerts")
        if isinstance(alerts, dict):
            try:
                default["telegram_alerts"] = {
                    "date": str(alerts.get("date") or ""),
                    "count": int(alerts.get("count") or 0),
                }
            except (TypeError, ValueError):
                pass
    except Exception as e:
        print(f"[WARN] Unexpected state shape in {SEEN_FILE}: {e}")
    return default


def save_state(state: dict) -> None:
    """Atomic save: write to a temp file, then replace seen.json."""
    state["seen_urls"] = list(dict.fromkeys(_as_str_list(state.get("seen_urls"))))[
        -MAX_SEEN_URLS:
    ]
    opps = state.get("opportunities") or []
    state["opportunities"] = opps[-MAX_STORED_OPPORTUNITIES:] if isinstance(opps, list) else []
    tmp_file = f"{SEEN_FILE}.tmp"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp_file, SEEN_FILE)


# ==================== TEXT & PAGE HELPERS ====================
def strip_html(raw: str) -> str:
    if not raw:
        return ""
    cleaned = re.sub(
        r"<(script|style|nav|aside|footer|header)[^>]*>.*?</\1>",
        " ",
        str(raw),
        flags=re.S | re.I,
    )
    cleaned = re.sub(r"<br\s*/?>", "\n", cleaned, flags=re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n\s*\n+", "\n", cleaned)
    return cleaned.strip()


def extract_apply_url(raw_html: str, base_url: str) -> str:
    if not raw_html:
        return ""
    base_host = urllib.parse.urlparse(base_url).netloc.lower()
    skip_hosts = (
        "facebook.com", "twitter.com", "x.com", "whatsapp.com", "t.me",
        "instagram.com", "youtube.com", "youtu.be", "pinterest.com",
        "linkedin.com/share", "mailto:", "javascript:",
    )
    links = re.findall(
        r'<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>',
        raw_html, flags=re.S | re.I,
    )
    for href, inner in links:
        low_href = href.lower()
        if any(s in low_href for s in skip_hosts):
            continue
        if urllib.parse.urlparse(href).netloc.lower() == base_host:
            continue
        label = strip_html(inner).lower()
        if any(k in label for k in ("apply", "application", "official", "register", "portal", "form")):
            return href.strip()
        if any(k in low_href for k in ("apply", "forms.", "application", "airtable.com", "typeform.com")):
            return href.strip()
    return ""


def fetch_page_and_apply_text(url: str, max_chars: int = 2600) -> tuple:
    if (
        not url
        or "news.google.com/rss/articles" in url
        or "t.me/" in url
        or "linkedin.com/" in url
    ):
        return "", "", ""
    page_text, raw_html, apply_url, apply_text = "", "", "", ""
    try:
        resp = requests.get(url, headers=HTTP_HEADERS, timeout=8, allow_redirects=True)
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
                    ar = requests.get(
                        apply_url, headers=HTTP_HEADERS, timeout=6, allow_redirects=True
                    )
                    if ar.status_code == 200 and "text/html" in ar.headers.get("Content-Type", ""):
                        apply_text = strip_html(ar.text)[:1600]
                except Exception:
                    pass
    except Exception:
        pass
    return page_text, f"{apply_url} {raw_html[:12000]}", apply_text


def passes_title_prefilter(title: str, url: str = "") -> bool:
    low_title = str(title or "").lower()
    low_url = str(url or "").lower()
    if "youtu.be" in low_url or "youtube.com" in low_url:
        return False
    if any(dom in low_url for dom in BLOCKED_DOMAINS):
        return False
    if re.search(r"\b\d+\+?\s+(best|top|fully funded|scholarships|opportunities|college)\b", low_title):
        return False
    if is_postgraduate_only(title):
        print(f"  [BLOCKED Master's/PhD level] {str(title)[:70]}")
        return False
    if is_excluded_role(title):
        print(f"  [BLOCKED Flutter/mobile/senior role] {str(title)[:70]}")
        return False
    if has_expired_explicit_date(title):
        print(f"  [BLOCKED expired date] {str(title)[:70]}")
        return False
    return not any(bad in low_title for bad in TITLE_BLOCKED_KEYWORDS)


def is_generic_channel_ad(title: str, body_text: str) -> bool:
    """Generic 'Join channel' announcements with no way to apply."""
    text = f"{title} {body_text}".lower()
    join_phrases = (
        "join channel", "join our channel", "join our telegram",
        "join us on telegram", "subscribe to our channel",
        "subscribe our channel", "follow our channel",
        "ቻናሉን ይቀላቀሉ", "ቻናላችንን ይቀላቀሉ",
    )
    if not any(ph in text for ph in join_phrases):
        return False
    apply_signals = (
        "apply", "application", "deadline", "register", "registration",
        "send your cv", "send cv", "resume", "contact", "@gmail",
        "forms.gle", "google.com/forms", "ማመልከት", "ይደውሉ", "ስልክ",
    )
    if any(sig in text for sig in apply_signals):
        return False
    if re.search(r"(\+251|09\d{8}|07\d{8})", text):
        return False
    return True


def passes_body_prefilter(title: str, body_text: str) -> bool:
    if is_generic_channel_ad(title, body_text):
        print(f"  [BLOCKED generic channel ad] {title[:70]}")
        return False
    low_body = str(body_text or "").lower()
    if any(dom in low_body for dom in BLOCKED_DOMAINS):
        return False
    if is_postgraduate_only(title, "", body_text):
        print(f"  [BLOCKED Master's/PhD level] {str(title)[:70]}")
        return False
    if requires_missing_documents(body_text):
        print(f"  [BLOCKED needs test/passport Nati lacks] {str(title)[:70]}")
        return False
    if is_excluded_role(title, body_text):
        print(f"  [BLOCKED Flutter/mobile/senior/2+yr/upfront] {str(title)[:70]}")
        return False
    if has_expired_explicit_date(title, body_text):
        print(f"  [BLOCKED expired date] {str(title)[:70]}")
        return False
    return not any(bad in low_body for bad in BODY_BLOCKED_KEYWORDS)


def is_relevant_local_post(text: str) -> bool:
    low = str(text or "").lower()
    if any(b in low for b in ("female applicants only", "female only", "females only", "women only", "ሴት ብቻ", "ሴቶች ብቻ")):
        return False
    return any(term in low for term in RELEVANCE_TERMS)


def _item(title, url, content, source, cat_hint) -> dict:
    return {
        "title": str(title or "").strip()[:200],
        "url": str(url or "").strip(),
        "content": str(content or "")[:2500],
        "source": source,
        "cat_hint": cat_hint if cat_hint in CATEGORIES else guess_category(title, content),
    }


# ==================== DATA COLLECTORS ====================
# Every collector isolates failures per source/channel/item: one dead site
# or channel logs a warning and the rest of the run continues.
def fetch_telegram_channels(channels: list) -> list:
    items = []
    for ch in channels or []:
        try:
            ch_clean = str(ch).lstrip("@").strip()
            if not ch_clean:
                continue
            r = requests.get(
                f"https://t.me/s/{ch_clean}", headers=HTTP_HEADERS, timeout=12
            )
            if r.status_code != 200:
                print(f"[WARN] Telegram @{ch_clean}: HTTP {r.status_code}")
                continue
            blocks = re.findall(
                r'data-post="([^"]+)"[^>]*>.*?<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>',
                r.text, flags=re.S,
            )
            for post_id, raw_msg in blocks[-TG_POSTS_PER_CHANNEL:]:
                try:
                    text = strip_html(raw_msg)
                    if len(text) < 40:
                        continue
                    if (
                        ch_clean.lower() in BROAD_LOCAL_CHANNELS
                        and not is_relevant_local_post(text)
                    ):
                        continue
                    first_line = next(
                        (ln.strip() for ln in text.split("\n") if ln.strip()),
                        text[:110],
                    )[:140]
                    items.append(_item(
                        first_line,
                        f"https://t.me/{post_id}",
                        text,
                        f"Telegram @{ch_clean}",
                        guess_category(first_line, text),
                    ))
                except Exception as e:
                    print(f"[WARN] Telegram post parse error (@{ch_clean}): {e}")
        except Exception as e:
            print(f"[WARN] Telegram scrape error (@{ch}): {e}")
    return items


def _collect_portal_links(page_url, source, cat_hint, link_pattern,
                          skip_fragments=(), base_url=None, cap=30,
                          require_relevant=False) -> list:
    items, seen_local = [], set()
    try:
        r = requests.get(page_url, headers=HTTP_HEADERS, timeout=12)
        if r.status_code != 200:
            print(f"[WARN] {source} {page_url}: HTTP {r.status_code}")
            return items
        links = re.findall(
            r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', r.text, flags=re.S | re.I
        )
        for href, inner in links:
            try:
                full_url = urllib.parse.urljoin(base_url or page_url, href)
                if full_url in seen_local:
                    continue
                if not re.search(link_pattern, full_url):
                    continue
                if any(skip in full_url for skip in skip_fragments):
                    continue
                title = strip_html(inner)
                if len(title) < 10 or len(title) > 180:
                    continue
                if "view opportunity" in title.lower() or "read more" in title.lower():
                    continue
                if require_relevant and not is_relevant_local_post(title):
                    continue
                seen_local.add(full_url)
                items.append(_item(title, full_url, title, source, cat_hint))
                if len(items) >= cap:
                    break
            except Exception:
                continue
    except Exception as e:
        print(f"[WARN] {source} error ({page_url}): {e}")
    return items


def fetch_direct_portals() -> list:
    items = []
    portal_specs = [
        # EthioScholarship — scholarships & fellowships, all fields
        ("https://scholarship.et/type/scholarships", "EthioScholarship", "Scholarship",
         r"scholarship\.et/(scholarship|opportunity|opportunities)/[^/?#]+", (), "https://scholarship.et"),
        ("https://scholarship.et/type/fellowships", "EthioScholarship", "Scholarship",
         r"scholarship\.et/(scholarship|opportunity|opportunities)/[^/?#]+", (), "https://scholarship.et"),
        ("https://scholarship.et/country/worldwide", "EthioScholarship", "Remote",
         r"scholarship\.et/(scholarship|opportunity|opportunities|internships)/[^/?#]+", (), "https://scholarship.et"),
        # Open Opportunities — every opportunity type
        ("https://openopportunities.org/opportunity-type/scholarships/", "Open Opportunities", "Scholarship",
         r"openopportunities\.org/[^/]+/[^/?#]+", ("/opportunity-type/", "/region/", "/country/"), None),
        ("https://openopportunities.org/opportunity-type/fellowships/", "Open Opportunities", "Scholarship",
         r"openopportunities\.org/[^/]+/[^/?#]+", ("/opportunity-type/", "/region/", "/country/"), None),
        ("https://openopportunities.org/opportunity-type/internships/", "Open Opportunities", "Remote",
         r"openopportunities\.org/[^/]+/[^/?#]+", ("/opportunity-type/", "/region/", "/country/"), None),
        ("https://openopportunities.org/opportunity-type/volunteering/", "Open Opportunities", "Volunteer",
         r"openopportunities\.org/[^/]+/[^/?#]+", ("/opportunity-type/", "/region/", "/country/"), None),
        ("https://openopportunities.org/", "Open Opportunities", "Scholarship",
         r"openopportunities\.org/[^/]+/[^/?#]+",
         ("/opportunity-type/", "/region/", "/country/", "/about", "/blog", "/contact", "/privacy", "/terms"), None),
        # Ethiopian job portals (tutoring + remote + internships)
        ("https://etcareers.com/jobs", "ETcareers", "Remote",
         r"etcareers\.com/job/[^/?#]+", (), "https://etcareers.com"),
        ("https://www.ethiojobs.net/search-results-jobs/", "Ethiojobs", "Remote",
         r"ethiojobs\.net/job/[^/?#]+", (), "https://www.ethiojobs.net"),
        ("https://afriwork.et/jobs", "Afriwork", "Remote",
         r"afriwork\.et/(job|jobs)/[^/?#]+", (), "https://afriwork.et"),
        ("https://hahujobs.io/jobs", "HahuJobs", "Remote",
         r"hahujobs\.io/(job|jobs)/[^/?#]+", (), "https://hahujobs.io"),
    ]
    for page_url, source, cat_hint, pattern, skips, base in portal_specs:
        try:
            items.extend(_collect_portal_links(
                page_url, source, cat_hint, pattern,
                skip_fragments=skips, base_url=base, cap=30,
                require_relevant=source in ("ETcareers", "Ethiojobs", "Afriwork", "HahuJobs"),
            ))
        except Exception as e:
            print(f"[WARN] Portal collector error ({source}): {e}")
    return items


def fetch_linkedin_jobs() -> list:
    items = []
    for cat_hint, kw, loc, remote_only in LINKEDIN_QUERIES:
        for start in (0, 25):
            try:
                params = {"keywords": kw, "location": loc, "start": str(start)}
                if remote_only:
                    params["f_WT"] = "2"
                url = (
                    "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?"
                    + urllib.parse.urlencode(params)
                )
                r = requests.get(url, headers=HTTP_HEADERS, timeout=12)
                if r.status_code != 200:
                    break
                cards = re.findall(r"<li[^>]*>(.*?)</li>", r.text, flags=re.S)
                found = 0
                for card in cards:
                    try:
                        link_m = re.search(r'href="(https://[^"]*linkedin\.com/jobs/view/[^"?]+)', card)
                        title_m = re.search(r'base-search-card__title[^>]*>(.*?)</h3>', card, flags=re.S)
                        comp_m = re.search(r'base-search-card__subtitle[^>]*>(.*?)</h4>', card, flags=re.S)
                        loc_m = re.search(r'job-search-card__location[^>]*>(.*?)</span>', card, flags=re.S)
                        if not link_m or not title_m:
                            continue
                        jtitle = strip_html(title_m.group(1))
                        if not jtitle:
                            continue
                        jcomp = strip_html(comp_m.group(1)) if comp_m else "Company"
                        jloc = strip_html(loc_m.group(1)) if loc_m else loc
                        items.append(_item(
                            f"{jtitle} at {jcomp}",
                            link_m.group(1).strip(),
                            f"LinkedIn Job: {jtitle} | Company: {jcomp} | "
                            f"Location: {jloc} | Remote filter: {remote_only} | Query: {kw}",
                            "LinkedIn Jobs",
                            cat_hint,
                        ))
                        found += 1
                    except Exception:
                        continue
                if not found:
                    break
                time.sleep(0.6)
            except Exception as e:
                print(f"[WARN] LinkedIn guest search error ({kw}): {e}")
                break
    return items


def fetch_remotive() -> list:
    items, seen_local = [], set()
    endpoints = [
        "https://remotive.com/api/remote-jobs?search=junior%20web%20developer&limit=20",
        "https://remotive.com/api/remote-jobs?search=voice%20over&limit=20",
        "https://remotive.com/api/remote-jobs?search=intern&limit=30",
        "https://remotive.com/api/remote-jobs?search=transcription&limit=20",
        "https://remotive.com/api/remote-jobs?search=translator&limit=20",
        "https://remotive.com/api/remote-jobs?search=tutor&limit=20",
        "https://remotive.com/api/remote-jobs?category=software-dev&limit=50",
        "https://remotive.com/api/remote-jobs?category=customer-support&limit=30",
    ]
    for ep in endpoints:
        try:
            r = requests.get(ep, headers=HTTP_HEADERS, timeout=12)
            jobs = r.json().get("jobs", []) if r.status_code == 200 else []
            for job in jobs or []:
                try:
                    jurl = job.get("url", "")
                    if not jurl or jurl in seen_local:
                        continue
                    loc = (job.get("candidate_required_location") or "").lower()
                    if loc and not any(
                        w in loc for w in ("worldwide", "anywhere", "africa", "emea", "global")
                    ):
                        continue
                    seen_local.add(jurl)
                    title = job.get("title", "")
                    items.append(_item(
                        f"{title} at {job.get('company_name', 'Company')}",
                        jurl,
                        f"100% Remote Job | Location: {job.get('candidate_required_location')} | "
                        f"Salary: {job.get('salary')} | "
                        + strip_html(job.get("description", ""))[:2000],
                        "Remotive",
                        guess_category(title, job.get("category", "")),
                    ))
                except Exception:
                    continue
        except Exception as e:
            print(f"[WARN] Remotive error ({ep}): {e}")
    return items


def _parse_rss_items(xml_bytes, source, cat_hint, cap=25) -> list:
    items = []
    root = ET.fromstring(xml_bytes)
    for node in root.findall(".//item")[:cap]:
        try:
            title = (node.findtext("title") or "").strip()
            link = (node.findtext("link") or "").strip()
            desc = strip_html(node.findtext("description") or "")
            if title and link:
                items.append(_item(
                    title, link, desc, source,
                    cat_hint if cat_hint in CATEGORIES else guess_category(title, desc),
                ))
        except Exception:
            continue
    return items


def fetch_rss_feeds() -> list:
    items = []
    for source_name, feed_url in RSS_FEEDS:
        try:
            r = requests.get(feed_url, headers=HTTP_HEADERS, timeout=12)
            if r.status_code != 200:
                print(f"[WARN] RSS {source_name}: HTTP {r.status_code}")
                continue
            items.extend(_parse_rss_items(r.content, source_name, None, cap=25))
        except Exception as e:
            print(f"[WARN] RSS error ({source_name}): {e}")
    return items


def fetch_google_news() -> list:
    items = []
    for cat_hint, query in build_search_queries():
        try:
            url = (
                "https://news.google.com/rss/search?q="
                + urllib.parse.quote(query)
                + "&hl=en-US&gl=US&ceid=US:en"
            )
            r = requests.get(url, headers=HTTP_HEADERS, timeout=12)
            if r.status_code != 200:
                continue
            items.extend(_parse_rss_items(
                r.content, f"Web Search ({cat_hint})", cat_hint, cap=10
            ))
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
def evaluate_with_gemini(item: dict):
    if not GEMINI_API_KEY:
        print("[ERROR] GEMINI_API_KEY is missing.")
        return None
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    try:
        prompt = STUDENT_EVAL_PROMPT.format(
            today=today,
            source=item.get("source", ""),
            cat_hint=item.get("cat_hint", ""),
            title=item.get("title", ""),
            url=item.get("url", ""),
            content=str(item.get("content", ""))[:3000],
        )
    except Exception as e:
        print(f"[WARN] Prompt build error: {e}")
        return None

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
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent?key={GEMINI_API_KEY}"
        )
        try:
            resp = requests.post(endpoint, json=payload, timeout=35)
            if resp.status_code in (400, 404):
                print(f"  [INFO] Model {model} returned {resp.status_code}, trying fallback...")
                continue
            if resp.status_code == 429:
                print(f"  [WARN] Rate limit (429) on {model}, waiting 5s...")
                time.sleep(5)
                continue
            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates") or [{}]
            parts = (candidates[0].get("content") or {}).get("parts") or [{}]
            text = str(parts[0].get("text") or "")
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.S)
            result = json.loads(text)
            return result if isinstance(result, dict) else None
        except Exception as e:
            print(f"  [WARN] Gemini error on {model}: {e}")
    return None


# ==================== TELEGRAM BOT HELPERS ====================
def tg_api(method: str, payload: dict) -> dict:
    if not TELEGRAM_BOT_TOKEN:
        return {}
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}",
            json=payload, timeout=15,
        )
        data = r.json()
        return data if isinstance(data, dict) else {}
    except Exception as e:
        print(f"[WARN] Telegram API {method} failed: {e}")
        return {}


def build_gcal_link(title: str, deadline: str, apply_url: str) -> str:
    deadline = normalize_deadline(deadline)
    if deadline == "Rolling":
        return ""
    d_compact = deadline.replace("-", "")
    params = urllib.parse.urlencode({
        "action": "TEMPLATE",
        "text": f"Deadline: {title}",
        "dates": f"{d_compact}/{d_compact}",
        "details": f"MeritRadar AI Application Link: {apply_url}",
    })
    return f"https://calendar.google.com/calendar/render?{params}"


PROFILE_PHRASE = "2nd-year Biotechnology undergraduate student at AASTU (3.98 CGPA)"


def fix_profile_text(text: str) -> str:
    """Drafts must never call Nati a Computer Science student or claim
    skills he does not have (no Flutter/Dart/mobile-app claims)."""
    if not text:
        return text
    patterns = [
        r"2nd[- ]year computer science (?:undergraduate )?student(?: at AASTU)?(?: \(3\.98(?:/4\.00)? CGPA\))?",
        r"second[- ]year computer science (?:undergraduate )?student(?: at AASTU)?",
        r"undergraduate computer science student(?: at AASTU)?",
        r"computer science undergraduate student(?: at AASTU)?",
        r"2nd[- ]year software (?:engineering )?student(?: at AASTU)?",
        r"software engineering student at AASTU",
    ]
    out = text
    for pat in patterns:
        out = re.sub(pat, PROFILE_PHRASE, out, flags=re.I)
    # Remove false-skill claims sentence by sentence.
    kept = []
    for sent in re.split(r"(?<=[.!?])\s+", out):
        if re.search(r"\b(flutter|dart|mobile app|android app|ios app)\b",
                     sent, re.I):
            continue
        kept.append(sent)
    return " ".join(kept).strip()


def telegram_priority(opp: dict) -> float:
    """Tutoring, voice/translation/transcription and junior web jobs go
    to Telegram first; scholarships rank by score for remaining slots."""
    score = float(opp.get("score") or 0)
    cat = str(opp.get("category") or "")
    text = f"{opp.get('title', '')} {opp.get('eligibility', '')}".lower()
    if cat == "Tutoring":
        bonus = 15
        if any(k in text for k in ("addisu gebeya", "4 kilo", "6 kilo",
                                    "kazanchis", "mexico", "online", "diaspora")):
            bonus += 8
        if any(k in text for k in ("mathematics", "maths", "math", "physics",
                                    "chemistry")):
            bonus += 5
        return score + bonus
    if cat == "Scholarship" and any(
        k in text for k in ("bachelor", "undergraduate")
    ):
        return score + 10
    if cat == "Remote" and any(
        k in text
        for k in (
            "voice over", "voiceover", "news reader", "news reading",
            "narrator", "transcri", "translation", "translator", "amharic",
            "audio", "junior web", "web developer", "web development",
            "website builder", "ai website", "html", "css", "javascript",
            "entry level", "entry-level", "intern",
        )
    ):
        return score + 15
    return score


def send_opportunity_card(opp: dict) -> None:
    if not TELEGRAM_CHAT_ID:
        return
    try:
        score = safe_score(opp.get("score"))
        badge = (
            f"🔥 <b>በጣም ጥሩ ዕድል ነው፣ ሞክረው! • {score}/100</b>"
            if score >= 85
            else f"⭐ <b>ጥሩ ዕድል ነው • {score}/100</b>"
        )
        category = CATEGORY_LABELS.get(opp.get("category"), opp.get("category", ""))
        msg = (
            f"{badge}\n"
            f"🗂️ {html.escape(category)} | 📡 <i>{html.escape(str(opp.get('source', '')))}</i>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"🎯 <b>{html.escape(str(opp.get('title', '')))}</b>\n\n"
            f"🇪🇹 <b>በአጭሩ፦</b> {html.escape(str(opp.get('amharic_summary', '')))}\n\n"
            f"<blockquote>🧠 <b>ምክር ለአንተ፦</b>\n"
            f"{html.escape(str(opp.get('amharic_advice', '')))}</blockquote>\n\n"
            f"🎓 <b>ደረጃ፦</b> {html.escape(str(opp.get('level', '')))}\n"
            f"💰 <b>ክፍያ / ድጋፍ፦</b> {html.escape(str(opp.get('funding', '')))}\n"
            f"⏳ <b>የመዝጊያ ቀን፦</b> <code>{html.escape(str(opp.get('deadline', '')))}</code>\n"
            f"🌍 <b>መስፈርት፦</b> {html.escape(str(opp.get('eligibility', '')))}\n"
            f"🛡️ <b>ማረጋገጫ፦</b> ምንም ወጪ የለም (0 ብር)\n\n"
            f"📋 <b>ቀጣይ እርምጃ፦</b>\n{html.escape(str(opp.get('next_step', '')))}\n"
        )
        proposal = str(opp.get("proposal") or "").strip()
        if proposal:
            msg += (
                f"\n✍️ <b>ዝግጁ የሆነ የማመልከቻ ጽሑፍ (ቅዳና ለጥፍ)፦</b>\n"
                f"<code>{html.escape(proposal)}</code>\n"
            )
        msg += "\n👇 <i>ለማመልከት ወይም ለማስቀመጥ ከታች ያሉትን ቁልፎች ተጠቀም።</i>"

        row1 = [{"text": "🚀 አመልክት / ገጹን ክፈት", "url": opp["url"]}]
        gcal = build_gcal_link(opp["title"], opp.get("deadline", ""), opp["url"])
        if gcal:
            row1.append({"text": "📅 Calendar", "url": gcal})
        row2 = [
            {"text": "📌 አስቀምጥ", "callback_data": f"save:{opp['id']}"},
            {"text": "✅ አመልክቻለሁ", "callback_data": f"applied:{opp['id']}"},
        ]
        tg_api("sendMessage", {
            "chat_id": TELEGRAM_CHAT_ID,
            "text": msg,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": {"inline_keyboard": [row1, row2]},
        })
    except Exception as e:
        print(f"[WARN] Could not send Telegram card: {e}")


def process_telegram_updates(state: dict) -> None:
    if not TELEGRAM_BOT_TOKEN:
        return
    try:
        res = tg_api("getUpdates", {"offset": int(state.get("last_update_id") or 0) + 1, "timeout": 1})
        updates = res.get("result") or []
    except Exception as e:
        print(f"[WARN] Telegram updates failed: {e}")
        return
    if not isinstance(updates, list):
        return

    opp_map = {}
    for raw in state.get("opportunities") or []:
        opp = sanitize_opportunity(raw)
        if opp:
            opp_map[opp["id"]] = opp

    for upd in updates:
        try:
            if not isinstance(upd, dict):
                continue
            state["last_update_id"] = max(
                int(state.get("last_update_id") or 0), int(upd.get("update_id") or 0)
            )
            cb = upd.get("callback_query")
            if isinstance(cb, dict):
                data = str(cb.get("data") or "")
                cb_id = cb.get("id")
                if data.startswith("save:"):
                    oid = data.split(":", 1)[1]
                    if oid not in state["saved_ids"]:
                        state["saved_ids"].append(oid)
                    tg_api("answerCallbackQuery", {
                        "callback_query_id": cb_id,
                        "text": "📌 ተቀምጧል! የመዝጊያ ቀኑ ሲቀርብ አስታውስሃለሁ።",
                    })
                elif data.startswith("applied:"):
                    oid = data.split(":", 1)[1]
                    if oid not in state["applied_ids"]:
                        state["applied_ids"].append(oid)
                    tg_api("answerCallbackQuery", {
                        "callback_query_id": cb_id,
                        "text": "✅ እንደ አመለከትክ ተመዝግቧል! መልካም ዕድል ናቲ!",
                    })
                continue

            msg = upd.get("message") or {}
            text = str(msg.get("text") or "").strip()
            chat_id = str((msg.get("chat") or {}).get("id", ""))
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
                    tg_api("sendMessage", {
                        "chat_id": chat_id,
                        "text": f"✅ @{ch} ወደ የሚፈተሹ ቻናሎች ዝርዝር ተጨምሯል።",
                    })
            elif text.startswith("/remove "):
                ch = text.split(" ", 1)[1].strip().lstrip("@")
                state["channels"] = [
                    c for c in state["channels"] if c.lower() != ch.lower()
                ]
                if ch and ch.lower() not in {r.lower() for r in state["removed_channels"]}:
                    state["removed_channels"].append(ch)
                tg_api("sendMessage", {
                    "chat_id": chat_id,
                    "text": f"🗑️ @{ch} ከዝርዝሩ ተወግዷል።",
                })
            elif text == "/channels":
                lst = "\n".join(f"• @{c}" for c in state["channels"]) or "ምንም ቻናል የለም።"
                tg_api("sendMessage", {
                    "chat_id": chat_id,
                    "text": f"📡 የሚፈተሹ የTelegram ቻናሎች፦\n{lst}",
                })
            elif text == "/status":
                now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                tg_api("sendMessage", {
                    "chat_id": chat_id,
                    "text": (
                        "🟢 MeritRadar AI እየሠራ ነው!\n"
                        f"• የተረጋገጡ ዕድሎች፦ {len(visible_opportunities(state))}\n"
                        f"• የሚፈተሹ ቻናሎች፦ {len(state['channels'])}\n"
                        f"• የተቀመጡ፦ {len(state['saved_ids'])} | ያመለከትክባቸው፦ {len(state['applied_ids'])}\n"
                        f"• የመጨረሻ ፍተሻ፦ {now_utc}"
                    ),
                })
            elif text == "/saved":
                lines = []
                for oid in state["saved_ids"]:
                    o = opp_map.get(oid)
                    if o:
                        status = "✅" if oid in state["applied_ids"] else "📌"
                        lines.append(f"{status} {o['title']} ({o['deadline']})\n{o['url']}")
                tg_api("sendMessage", {
                    "chat_id": chat_id,
                    "text": "\n\n".join(lines) if lines else "እስካሁን የተቀመጠ ዕድል የለም።",
                    "disable_web_page_preview": True,
                })
        except Exception as e:
            print(f"[WARN] Telegram update handling error: {e}")


def send_deadline_reminders(state: dict) -> None:
    if not TELEGRAM_CHAT_ID:
        return
    today = datetime.datetime.now(datetime.timezone.utc).date()
    opp_map = {}
    for raw in state.get("opportunities") or []:
        opp = sanitize_opportunity(raw)
        if opp:
            opp_map[opp["id"]] = opp

    for oid in list(state.get("saved_ids") or []):
        try:
            if oid in (state.get("applied_ids") or []):
                continue
            opp = opp_map.get(oid)
            if not opp:
                continue
            deadline = normalize_deadline(opp.get("deadline"))
            if deadline == "Rolling":
                continue
            days_left = (datetime.date.fromisoformat(deadline) - today).days
            if days_left not in (7, 1, 0):
                continue
            key = f"{oid}_{days_left}d"
            if (state.get("reminded") or {}).get(key):
                continue
            label = "7 ቀን" if days_left == 7 else "24 ሰዓት"
            tg_api("sendMessage", {
                "chat_id": TELEGRAM_CHAT_ID,
                "text": (
                    f"⏰ <b>የመዝጊያ ቀን ማስታወሻ — {label} ብቻ ቀርቷል!</b>\n\n"
                    f"🎯 <b>{html.escape(opp['title'])}</b>\n"
                    f"⏳ የመዝጊያ ቀን፦ <code>{deadline}</code>\n"
                    f"🔗 {opp['url']}"
                ),
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            })
            state.setdefault("reminded", {})[key] = True
        except Exception as e:
            print(f"[WARN] Deadline reminder error: {e}")



SUMMARY_VERSION = "2026-12-31-profile-junior-web-voice"


def send_run_summary(state: dict, new_count: int, sent_count: int) -> None:
    """One clean Telegram summary so Nati can see the improvement:
    Bachelor-only, personalised, de-duplicated. Sent once per summary
    version (first run after an update), never on every scheduled run."""
    if not TELEGRAM_CHAT_ID:
        return
    if state.get("summary_sent_version") == SUMMARY_VERSION:
        return
    try:
        opps = visible_opportunities(state)
        counts = {c: sum(1 for o in opps if o["category"] == c) for c in CATEGORIES}
        msg = (
            "✅ <b>MeritRadar AI ተሻሽሏል፣ ናቲ!</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "🎓 <b>Master's እና Doctorate (PhD) ዕድሎች ከአሁን ጀምሮ አይመጡም።</b> "
            "ስኮላርሺፖች ለ Bachelor/undergraduate ብቻ ናቸው።\n"
            "👤 ለአንተ ብቻ የሚሆኑት ይመጣሉ፦ passport እና TOEFL/IELTS/Duolingo/SAT/ACT "
            "የሚጠይቁ ተወግደዋል፣ medium-of-instruction letter የሚቀበሉ ብቻ ቀርተዋል።\n"
            "🔁 ተመሳሳይ ዕድል ደግሞ አይደገምም፤ ከሰኞ/ረቡዕ/አርብ scout ሪፖርት የተለየ ነው።\n"
            "💻 Flutter/mobile app እና Senior/Mid-level (2+ ዓመት ልምድ) ሥራዎች "
            "አይመጡም፤ Junior/Intern Web፣ AI Website Builder፣ voice-over/"
            "news reading፣ translation/transcription እና tutoring ይመጣሉ።\n\n"
            f"📊 <b>አሁን dashboard ላይ፦ {len(opps)} ዕድሎች</b>\n"
            f"🎓 Scholarship፦ {counts['Scholarship']} · 🤝 Volunteer፦ {counts['Volunteer']}\n"
            f"📚 Tutoring፦ {counts['Tutoring']} · 💻 Remote፦ {counts['Remote']}\n"
            f"🆕 በዚህ run አዲስ የተገኙ፦ {new_count} · 📨 Telegram የተላኩ፦ {sent_count}\n\n"
            "👇 ሙሉ ዝርዝሩን dashboard ላይ እይ።"
        )
        tg_api("sendMessage", {
            "chat_id": TELEGRAM_CHAT_ID, "text": msg, "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": {"inline_keyboard": [[{
                "text": "🚀 Dashboard ክፈት",
                "url": "https://natifeyera16-byte.github.io/MeritRadar-AI/",
            }]]},
        })
        state["summary_sent_version"] = SUMMARY_VERSION
        print("📨 Run summary sent to Telegram.")
    except Exception as e:
        print(f"[WARN] Run summary failed: {e}")


# ==================== DASHBOARD & README GENERATORS ====================
def generate_dashboard(state: dict) -> None:
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    saved_set = set(_as_str_list(state.get("saved_ids")))
    applied_set = set(_as_str_list(state.get("applied_ids")))
    opps = visible_opportunities(state)
    for opp in opps:
        opp["is_saved"] = opp["id"] in saved_set
        opp["is_applied"] = opp["id"] in applied_set
        opp.pop("proposal", None)

    counts = {cat: sum(1 for o in opps if o["category"] == cat) for cat in CATEGORIES}
    safe_json = json.dumps(opps, ensure_ascii=False).replace("</", "<\\/")
    channels = ", ".join(f"@{c}" for c in state.get("channels") or [])

    html_doc = f"""<!DOCTYPE html>
<html lang="am">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>MeritRadar AI — የዕድሎች ዳሽቦርድ</title>
  <meta name="description" content="MeritRadar AI: fully funded scholarships, volunteer programmes, Addis Ababa tutoring jobs and remote work — zero application fee, open from Ethiopia." />
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Noto Sans Ethiopic", sans-serif; }}
    body {{ background: #0b1120; color: #e2e8f0; padding: 20px 14px 48px; }}
    .wrap {{ max-width: 1080px; margin: 0 auto; }}
    h1 {{ font-size: 1.8rem; color: #f8fafc; margin-bottom: 6px; }}
    .sub {{ color: #94a3b8; font-size: 0.96rem; line-height: 1.55; margin-bottom: 18px; }}
    .stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; margin-bottom: 18px; }}
    .stat {{ background: #111b2e; border: 1px solid #1e293b; border-radius: 14px; padding: 14px; }}
    .stat .val {{ font-size: 1.35rem; font-weight: 700; color: #38bdf8; margin-bottom: 4px; }}
    .stat .lbl {{ font-size: 0.82rem; color: #94a3b8; line-height: 1.4; }}
    .toolbar {{ display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 12px; }}
    .search {{ flex: 1 1 240px; background: #111b2e; border: 1px solid #263449; border-radius: 12px; padding: 12px 14px; color: #f8fafc; font-size: 0.95rem; outline: none; }}
    .search:focus {{ border-color: #38bdf8; }}
    .sort {{ background: #111b2e; border: 1px solid #263449; border-radius: 12px; padding: 12px; color: #f8fafc; font-size: 0.92rem; }}
    .filters {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }}
    .pill {{ background: #162238; color: #cbd5e1; border: 1px solid #263449; padding: 8px 14px; border-radius: 999px; font-size: 0.87rem; cursor: pointer; }}
    .pill:hover {{ border-color: #38bdf8; }}
    .pill.active {{ background: #38bdf8; color: #0b1120; font-weight: 700; border-color: #38bdf8; }}
    .pill .n {{ opacity: 0.75; font-size: 0.8em; }}
    .showing {{ color: #94a3b8; font-size: 0.88rem; margin: 10px 2px 14px; }}
    .grid {{ display: grid; grid-template-columns: 1fr; gap: 14px; }}
    @media (min-width: 720px) {{ .grid {{ grid-template-columns: 1fr 1fr; }} }}
    .card {{ background: #111b2e; border: 1px solid #1e293b; border-radius: 16px; padding: 16px; display: flex; flex-direction: column; }}
    .top {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 10px; }}
    .tag {{ background: #122d42; color: #38bdf8; font-size: 0.78rem; font-weight: 600; padding: 4px 10px; border-radius: 999px; }}
    .score {{ background: #0f3529; color: #34d399; font-size: 0.78rem; font-weight: 700; padding: 4px 10px; border-radius: 999px; }}
    .days {{ background: #3a2a10; color: #fbbf24; font-size: 0.78rem; font-weight: 700; padding: 4px 10px; border-radius: 999px; }}
    .days.urgent {{ background: #3f1d1d; color: #f87171; }}
    .days.open {{ background: #162238; color: #94a3b8; }}
    .title {{ font-size: 1.06rem; font-weight: 700; color: #f8fafc; margin-bottom: 8px; line-height: 1.4; }}
    .summary {{ font-size: 0.92rem; line-height: 1.55; color: #e2e8f0; margin-bottom: 10px; }}
    .meta {{ font-size: 0.88rem; color: #cbd5e1; margin-bottom: 5px; line-height: 1.45; overflow-wrap: anywhere; }}
    .advice {{ background: #0d1627; border-left: 3px solid #38bdf8; border-radius: 8px; padding: 10px 12px; margin: 12px 0; font-size: 0.88rem; line-height: 1.55; color: #e2e8f0; }}
    .btn {{ display: block; margin-top: auto; width: 100%; text-align: center; text-decoration: none; background: #38bdf8; color: #0b1120; font-weight: 700; padding: 11px; border-radius: 10px; font-size: 0.94rem; }}
    .btn:hover {{ background: #7dd3fc; }}
    .empty {{ text-align: center; color: #94a3b8; padding: 36px 10px; line-height: 1.6; }}
    footer {{ color: #64748b; font-size: 0.82rem; line-height: 1.6; margin-top: 28px; overflow-wrap: anywhere; }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>🚀 MeritRadar AI</h1>
    <p class="sub">ሙሉ ወጪ የሚሸፍኑ ስኮላርሺፖች፣ የበጎ ፈቃድ ፕሮግራሞች፣ በአዲስ አበባ የማስጠናት ስራዎች እና የርቀት ስራዎች — የማመልከቻ ክፍያ ሳይኖር፣ ከኢትዮጵያ ሆኖ ለማመልከት የሚቻሉ። የሠራው Natnael Feyera ነው።</p>
    <div class="stats">
      <div class="stat"><div class="val">{len(opps)}</div><div class="lbl">ሁሉም የተረጋገጡ ዕድሎች<br/>All verified opportunities</div></div>
      <div class="stat"><div class="val">{counts["Scholarship"]}</div><div class="lbl">Scholarship<br/>ስኮላርሺፕ</div></div>
      <div class="stat"><div class="val">{counts["Volunteer"]}</div><div class="lbl">Volunteer<br/>የበጎ ፈቃድ</div></div>
      <div class="stat"><div class="val">{counts["Tutoring"]}</div><div class="lbl">Tutoring<br/>የማስጠናት ስራ</div></div>
      <div class="stat"><div class="val">{counts["Remote"]}</div><div class="lbl">Remote<br/>የርቀት ስራ</div></div>
      <div class="stat"><div class="val" style="font-size:1rem">{now_utc}</div><div class="lbl">የመጨረሻ ፍተሻ<br/>Last scan</div></div>
    </div>
    <div class="toolbar">
      <input id="q" class="search" type="search" placeholder="ፈልግ — scholarship, tutoring, voice over, junior web…" aria-label="Search opportunities" />
      <select id="sort" class="sort" aria-label="Sort opportunities">
        <option value="deadline">በመዝጊያ ቀን አድርድር</option>
        <option value="score">በነጥብ አድርድር</option>
        <option value="newest">አዲሱ ቀድሞ</option>
      </select>
    </div>
    <div class="filters" role="group" aria-label="Category filters">
      <button class="pill active" data-f="all">ሁሉም <span class="n">({len(opps)})</span></button>
      <button class="pill" data-f="Scholarship">Scholarship <span class="n">({counts["Scholarship"]})</span></button>
      <button class="pill" data-f="Volunteer">Volunteer <span class="n">({counts["Volunteer"]})</span></button>
      <button class="pill" data-f="Tutoring">Tutoring <span class="n">({counts["Tutoring"]})</span></button>
      <button class="pill" data-f="Remote">Remote <span class="n">({counts["Remote"]})</span></button>
      <button class="pill" data-f="saved">📌 የተቀመጡ <span class="n">({len(saved_set)})</span></button>
    </div>
    <p class="showing" id="showing"></p>
    <div id="list" class="grid"></div>
    <footer>የሚፈተሹ ምንጮች፦ የTelegram ቻናሎች ({html.escape(channels)})፣ EthioScholarship፣ Open Opportunities፣ Ethiojobs፣ ETcareers፣ Afriwork፣ HahuJobs፣ LinkedIn፣ Remotive፣ የስኮላርሺፕ ዌብሳይቶች እና RSS ምንጮች። ጊዜያቸው ያለፈባቸው፣ ክፍያ የሚጠይቁ፣ ኢትዮጵያን የማያካትቱ፣ የማስተርስ/የዶክትሬት፣ የ Flutter/mobile app እና Senior/Mid-level (2+ ዓመት ልምድ) ዕድሎች በራስ-ሰር ይወገዳሉ፤ ስኮላርሺፖች ለ Bachelor/undergraduate ብቻ ናቸው።</footer>
  </div>
  <script>
    const DATA = {safe_json};
    const LABELS = {json.dumps(CATEGORY_LABELS, ensure_ascii=False)};
    let activeFilter = "all";
    const listEl = document.getElementById("list");
    const qEl = document.getElementById("q");
    const sortEl = document.getElementById("sort");
    const showingEl = document.getElementById("showing");

    function esc(s) {{
      return String(s == null ? "" : s).replace(/[&<>"']/g, m => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[m]));
    }}

    function daysBadge(o) {{
      if (!o.deadline || o.deadline === "Rolling") return '<span class="days open">ክፍት ነው</span>';
      const today = new Date(); today.setHours(0, 0, 0, 0);
      const dl = new Date(o.deadline + "T00:00:00");
      const days = Math.round((dl - today) / 86400000);
      if (isNaN(days)) return '<span class="days open">ክፍት ነው</span>';
      if (days < 0) return '<span class="days urgent">ጊዜው አልፏል</span>';
      if (days === 0) return '<span class="days urgent">ዛሬ ይዘጋል!</span>';
      if (days === 1) return '<span class="days urgent">ነገ ይዘጋል!</span>';
      const cls = days <= 7 ? "days urgent" : "days";
      return '<span class="' + cls + '">' + days + ' ቀን ቀርቷል</span>';
    }}

    function render() {{
      const q = qEl.value.trim().toLowerCase();
      let filtered = DATA.filter(o => {{
        if (activeFilter === "saved" && !o.is_saved) return false;
        if (activeFilter !== "all" && activeFilter !== "saved" && o.category !== activeFilter) return false;
        if (q) {{
          const hay = [o.title, o.category, o.source, o.funding, o.amharic_summary,
                       o.amharic_advice, o.eligibility, o.level].join(" ").toLowerCase();
          if (!hay.includes(q)) return false;
        }}
        return true;
      }});
      const mode = sortEl.value;
      filtered.sort((a, b) => {{
        if (mode === "score") return (b.score || 0) - (a.score || 0);
        if (mode === "newest") return String(b.added_at || "").localeCompare(String(a.added_at || ""));
        const ad = a.deadline === "Rolling" ? "9999-12-31" : a.deadline;
        const bd = b.deadline === "Rolling" ? "9999-12-31" : b.deadline;
        return ad.localeCompare(bd) || (b.score || 0) - (a.score || 0);
      }});
      showingEl.textContent = filtered.length + " ዕድሎች እየታዩ ነው";
      if (!filtered.length) {{
        listEl.innerHTML = '<div class="empty">በዚህ ምድብ እስካሁን ዕድል የለም።<br/>No matching opportunities yet.</div>';
        return;
      }}
      listEl.innerHTML = filtered.map(o => `
        <article class="card">
          <div class="top">
            <span class="tag">${{esc(LABELS[o.category] || o.category)}} • ${{esc(o.source)}}</span>
            ${{daysBadge(o)}}
            <span class="score">${{esc(o.score)}}/100</span>
          </div>
          <div class="title">${{esc(o.title)}}${{o.is_applied ? " ✅" : ""}}${{o.is_saved ? " 📌" : ""}}</div>
          ${{o.amharic_summary ? `<p class="summary">${{esc(o.amharic_summary)}}</p>` : ""}}
          <div class="meta">💰 <b>ክፍያ / ድጋፍ፦</b> ${{esc(o.funding)}}</div>
          <div class="meta">⏳ <b>የመዝጊያ ቀን፦</b> ${{esc(o.deadline === "Rolling" ? "ክፍት ነው (Rolling)" : o.deadline)}}</div>
          ${{o.level ? `<div class="meta">🎓 <b>ደረጃ፦</b> ${{esc(o.level)}}</div>` : ""}}
          ${{o.eligibility ? `<div class="meta">🌍 <b>መስፈርት፦</b> ${{esc(o.eligibility)}}</div>` : ""}}
          ${{o.amharic_advice ? `<div class="advice">🧠 ${{esc(o.amharic_advice)}}</div>` : ""}}
          ${{o.next_step ? `<div class="meta">📋 <b>ቀጣይ እርምጃ፦</b> ${{esc(o.next_step)}}</div>` : ""}}
          <a class="btn" href="${{esc(o.url)}}" target="_blank" rel="noopener">🚀 አመልክት / ገጹን ክፈት</a>
        </article>`).join("");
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
    sortEl.addEventListener("change", render);
    render();
  </script>
</body>
</html>
"""
    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html_doc)


def generate_readme(state: dict) -> None:
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    opps = visible_opportunities(state)
    counts = {cat: sum(1 for o in opps if o["category"] == cat) for cat in CATEGORIES}
    channels = ", ".join(f"@{c}" for c in state.get("channels") or [])

    sections = []
    for cat in CATEGORIES:
        cat_opps = [o for o in opps if o["category"] == cat]
        lines = [f"## {CATEGORY_LABELS[cat]} ({len(cat_opps)})", ""]
        if not cat_opps:
            lines.append("- እስካሁን በዚህ ምድብ ዕድል የለም።")
        for o in cat_opps:
            title = o["title"].replace("[", "(").replace("]", ")")
            deadline = "ክፍት ነው (Rolling)" if o["deadline"] == "Rolling" else o["deadline"]
            lines.append(
                f"- **[{title}]({o['url']})** — {o['funding']} | "
                f"የመዝጊያ ቀን፦ {deadline} | ምንጭ፦ {o['source']} | ነጥብ፦ {o['score']}/100"
            )
            if o["amharic_summary"]:
                lines.append(f"  - {o['amharic_summary']}")
        sections.append("\n".join(lines))

    readme = (
        "# 🚀 MeritRadar AI\n\n"
        "ሙሉ ወጪ የሚሸፍኑ ስኮላርሺፖችን፣ የበጎ ፈቃድ ፕሮግራሞችን፣ በአዲስ አበባ የማስጠናት ስራዎችን "
        "እና የርቀት ስራዎችን በራስ-ሰር የሚፈልግ መሣሪያ ነው። የማመልከቻ ክፍያ የሌላቸው እና ከኢትዮጵያ "
        "ሆኖ ለማመልከት የሚቻሉ ዕድሎችን ብቻ ያሳያል። የሠራው **Natnael Feyera** ነው።\n\n"
        "- **Live Dashboard:** https://natifeyera16-byte.github.io/MeritRadar-AI/\n"
        f"- **የመጨረሻ ፍተሻ (Last scan):** `{now_utc}`\n"
        f"- **ሁሉም የተረጋገጡ ዕድሎች:** `{len(opps)}` "
        f"(Scholarship: {counts['Scholarship']} · Volunteer: {counts['Volunteer']} · "
        f"Tutoring: {counts['Tutoring']} · Remote: {counts['Remote']})\n"
        f"- **የሚፈተሹ የTelegram ቻናሎች:** {channels}\n"
        "- **ሌሎች ምንጮች:** EthioScholarship, Open Opportunities, Ethiojobs, ETcareers, "
        "Afriwork, HahuJobs, LinkedIn, Remotive, የስኮላርሺፕ ዌብሳይቶች እና RSS ምንጮች\n\n"
        "ጊዜያቸው ያለፈባቸው፣ የማመልከቻ ክፍያ የሚጠይቁ፣ ኢትዮጵያን የማያካትቱ፣ AI በጥብቅ "
        "የሚከለክሉ፣ የማስተርስ/የዶክትሬት (Master's/PhD)፣ የ Flutter/mobile app እና "
        "Senior/Mid-level (2+ ዓመት ልምድ) ዕድሎች በራስ-ሰር ይወገዳሉ፤ "
        "ስኮላርሺፖች ለ Bachelor/undergraduate ብቻ ናቸው።\n\n"
        + "\n\n".join(sections)
        + "\n"
    )
    with open("README.md", "w", encoding="utf-8") as f:
        f.write(readme)


# ==================== MAIN AUTONOMOUS LOOP ====================
def _safe_collect(name: str, fn, *args) -> list:
    try:
        result = fn(*args)
        return result if isinstance(result, list) else []
    except Exception as e:
        print(f"[WARN] Collector '{name}' failed, continuing: {e}")
        return []


def main() -> None:
    print("🚀 MeritRadar AI starting (Scholarship · Volunteer · Tutoring · Remote)...")
    state = load_state()
    sent_count = 0
    ai_calls = 0
    new_opportunities = []

    try:
        try:
            process_telegram_updates(state)
        except Exception as e:
            print(f"[WARN] Telegram updates failed, continuing: {e}")
        try:
            send_deadline_reminders(state)
        except Exception as e:
            print(f"[WARN] Deadline reminders failed, continuing: {e}")

        tg_items = _safe_collect("telegram", fetch_telegram_channels, state["channels"])
        portal_items = _safe_collect("portals", fetch_direct_portals)
        linkedin_items = _safe_collect("linkedin", fetch_linkedin_jobs)
        remotive_items = _safe_collect("remotive", fetch_remotive)
        rss_items = _safe_collect("rss", fetch_rss_feeds)
        news_items = _safe_collect("web-search", fetch_google_news)

        print(
            f"📡 Collected raw candidates -> Telegram: {len(tg_items)}, "
            f"Portals: {len(portal_items)}, LinkedIn: {len(linkedin_items)}, "
            f"Remotive: {len(remotive_items)}, RSS: {len(rss_items)}, "
            f"Web search: {len(news_items)}"
        )

        candidates = interleave_buckets(
            tg_items, portal_items, linkedin_items,
            remotive_items, rss_items, news_items,
        )

        seen_set = set(_as_str_list(state.get("seen_urls")))
        seen_titles = {
            normalize_title(o.get("title", ""))
            for o in state.get("opportunities") or []
            if isinstance(o, dict)
        }

        for item in candidates:
            if ai_calls >= MAX_AI_CALLS_PER_RUN:
                print(
                    f"[INFO] AI call cap reached (ai_calls={ai_calls}); "
                    "remaining candidates will be checked on the next run."
                )
                break
            try:
                if not isinstance(item, dict):
                    continue
                url = str(item.get("url") or "").strip()
                title = str(item.get("title") or "").strip()
                raw_norm_title = normalize_title(title)
                if not url or not title or url in seen_set:
                    continue
                if raw_norm_title and raw_norm_title in seen_titles:
                    continue

                if not passes_title_prefilter(title, url) or not passes_body_prefilter(
                    title, item.get("content", "")
                ):
                    seen_set.add(url)
                    state["seen_urls"].append(url)
                    continue

                try:
                    page_text, raw_links_chunk, apply_text = fetch_page_and_apply_text(url)
                except Exception as e:
                    print(f"[WARN] Page fetch failed for {url}: {e}")
                    page_text, raw_links_chunk, apply_text = "", "", ""
                combined_fetched = f"{page_text}\n{raw_links_chunk}\n{apply_text}"
                if combined_fetched.strip():
                    if not passes_body_prefilter(title, combined_fetched):
                        seen_set.add(url)
                        state["seen_urls"].append(url)
                        continue
                    if page_text:
                        item["content"] = f"{item.get('content', '')}\n\nARTICLE TEXT:\n{page_text}"
                    if apply_text:
                        item["content"] = (
                            f"{item.get('content', '')}\n\nAPPLY FORM TEXT:\n{apply_text[:900]}"
                        )

                ai_calls += 1
                result = evaluate_with_gemini(item)
                if not result:
                    # Do not mark as seen: retry on a later run when the
                    # AI service may be available again.
                    continue

                seen_set.add(url)
                state["seen_urls"].append(url)

                if not result.get("keep"):
                    print(f"  [AI REJECTED] {title[:60]} -> {result.get('reason', '')}")
                    time.sleep(1.0)
                    continue

                score = safe_score(result.get("score"))
                deadline = normalize_deadline(result.get("deadline"))
                final_title = clean_amharic_text(result.get("title")) or title
                norm_final = normalize_title(final_title)

                if score < MIN_SCORE or is_expired(deadline):
                    print(f"  [SKIPPED score={score} deadline={deadline}] {final_title[:60]}")
                    time.sleep(1.0)
                    continue
                if norm_final and norm_final in seen_titles:
                    continue

                opp = {
                    "id": make_id(url),
                    "title": final_title,
                    "url": url,
                    "source": str(item.get("source") or "Web"),
                    "category": guess_category(
                        final_title,
                        str(item.get("content") or ""),
                        str(result.get("category") or item.get("cat_hint") or ""),
                    ),
                    "score": score,
                    "amharic_summary": clean_amharic_text(result.get("amharic_summary")),
                    "amharic_advice": clean_amharic_text(result.get("amharic_advice")),
                    "level": clean_amharic_text(result.get("level")) or "Student",
                    "funding": clean_amharic_text(result.get("funding"))
                    or "Zero cost / fully funded",
                    "deadline": deadline,
                    "eligibility": clean_amharic_text(result.get("eligibility"))
                    or "Open to applicants from Ethiopia.",
                    "next_step": clean_amharic_text(result.get("next_step"))
                    or "Open the link and review the requirements.",
                    "proposal": fix_profile_text(clean_amharic_text(result.get("proposal"))),
                    "added_at": datetime.datetime.now(
                        datetime.timezone.utc
                    ).strftime("%Y-%m-%d"),
                }

                if is_blocked_opportunity(opp):
                    print(f"  [BLOCKED] {opp['title'][:60]}")
                    continue

                state["opportunities"].append(opp)
                new_opportunities.append(opp)
                if norm_final:
                    seen_titles.add(norm_final)
                print(f"  [STORED ✅ {score}/100 {opp['category']}] {opp['title']}")
                time.sleep(1.0)
            except Exception as e:
                print(f"[WARN] Candidate processing error, continuing: {e}")
                continue
        # Telegram: only the most suitable few, never more than the daily
        # cap. Everything else stays on the dashboard (index.html).
        try:
            today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
            alerts = state.get("telegram_alerts") or {"date": "", "count": 0}
            if alerts.get("date") != today:
                alerts = {"date": today, "count": 0}
            remaining_today = max(
                0, MAX_TELEGRAM_ALERTS_PER_DAY - int(alerts.get("count") or 0)
            )
            allowance = min(MAX_NEW_ALERTS_PER_RUN, remaining_today)
            ranked = sorted(
                new_opportunities,
                key=lambda o: (
                    -telegram_priority(o),
                    str(o.get("deadline") or "9999-12-31"),
                ),
            )
            for opp in ranked[:allowance]:
                send_opportunity_card(opp)
                sent_count += 1
                time.sleep(1.5)
            alerts["count"] = int(alerts.get("count") or 0) + sent_count
            state["telegram_alerts"] = alerts
            print(
                f"📨 Telegram alerts sent: {sent_count} "
                f"(today total {alerts['count']}/{MAX_TELEGRAM_ALERTS_PER_DAY}); "
                f"{len(new_opportunities)} new opportunities stored on dashboard."
            )
        except Exception as e:
            print(f"[WARN] Telegram alert step failed, continuing: {e}")
    except Exception as e:
        print(f"[ERROR] Unexpected error in main loop: {e}")
    finally:
        # Always try to persist state and refresh the dashboard/README,
        # even if a collector or the AI step failed above.
        try:
            before = len(state.get("opportunities") or [])
            state["opportunities"] = [
                o for o in (state.get("opportunities") or [])
                if not (isinstance(o, dict) and is_blocked_opportunity(o))
            ]
            removed = before - len(state["opportunities"])
            if removed:
                print(f"🧹 Removed {removed} stored blocked items "
                      "(Master's/PhD, Flutter/mobile, senior, expired).")
        except Exception as e:
            print(f"[WARN] Blocked-item prune failed: {e}")
        try:
            send_run_summary(state, len(new_opportunities), sent_count)
        except Exception as e:
            print(f"[WARN] Run summary step failed: {e}")
        for name, fn in (
            ("save_state", save_state),
            ("generate_dashboard", generate_dashboard),
            ("generate_readme", generate_readme),
        ):
            try:
                fn(state)
            except Exception as e:
                print(f"[ERROR] {name} failed: {e}")

    print(
        f"✅ Scan complete. AI calls: {ai_calls} | "
        f"New opportunities sent: {sent_count} | "
        f"Visible on dashboard: {len(visible_opportunities(state))}"
    )


if __name__ == "__main__":
    main()
