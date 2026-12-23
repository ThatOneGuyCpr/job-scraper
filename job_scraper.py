"""
JOB SCRAPER: collection only.

This script does NOT score jobs and does NOT send email. It gathers listings,
filters them, removes duplicates, checks that every link actually works, and
writes the survivors to a JSON file. Claude reads that JSON and does the rest.

Why it's split that way: everything this script does is free. Everything Claude
does costs usage. So we do as much as possible here and hand Claude a short list.

Run it with:  python job_scraper.py
Output file:  job_results.json
Memory file:  seen_jobs.json  (do not delete unless you want repeats)
"""

import requests
from bs4 import BeautifulSoup
import html as html_lib
import hashlib, json, os, re, time, difflib, warnings
from concurrent.futures import ThreadPoolExecutor
from bs4 import XMLParsedAsHTMLWarning
warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

# ═══════════════════════════════════════════════════════════
#  SETTINGS: the only part you need to edit
# ═══════════════════════════════════════════════════════════

ADZUNA_APP_ID    = os.environ.get("ADZUNA_APP_ID",    "your-adzuna-app-id")
ADZUNA_APP_KEY   = os.environ.get("ADZUNA_APP_KEY",   "your-adzuna-app-key")
USAJOBS_API_KEY  = os.environ.get("USAJOBS_API_KEY",  "your-usajobs-api-key")
USAJOBS_EMAIL    = os.environ.get("USAJOBS_EMAIL",    "your.email@gmail.com")

# Gmail account the job newsletters land in. Use a DEDICATED address that these
# newsletters forward to, not your primary mailbox: an app password grants full
# read access to whatever account it belongs to.
GMAIL_ADDRESS  = os.environ.get("GMAIL_ADDRESS",  "your.address@gmail.com")
GMAIL_APP_PASS = os.environ.get("GMAIL_APP_PASS", "your-16-char-app-password")

# Sender address or domain -> source label.
#
# This is how boards that have no public listings page get in: you subscribe to
# their alert email, and the scraper reads it. LinkedIn matters most here, since
# its listings cannot be scraped at all.
#
# Use the most specific sender you can. "linkedin.com" would match every
# LinkedIn email you get, including network updates, so match the alert
# address instead. Comment out anything you have not signed up for.
NEWSLETTER_SENDERS = {
    "studyhall.xyz":                  "Study Hall",
    "jobalerts-noreply@linkedin.com": "LinkedIn",
    "jobs-listings@linkedin.com":     "LinkedIn",
    # "alert@indeed.com":             "Indeed",
    # "noreply@journalismjobs.com":   "JournalismJobs",
    # "jobs@mediabistro.com":         "MediaBistro",
    # "noreply@idealist.org":         "Idealist",
    # "jobs@mediajobboard.com":       "Media Job Board",
    #
    # These four block the scraper outright, so email is the only way in:
    # "noreply@inn.org":              "INN",
    # "careers@journalists.org":      "ONA",
    # "jobs@prnewsonline.com":        "PR News",
    # "alerts@workinsports.com":      "Work In Sports",
}
NEWSLETTER_LOOKBACK_DAYS = 8      # Study Hall's opportunities email is weekly
NEWSLETTER_CHAR_CAP      = 22000  # per email. Study Hall's roundup runs long and
                                  # the old 7000 cap was cutting off most of the
                                  # listings before Claude ever saw them.
NEWSLETTER_TOTAL_CAP     = 50000  # across all emails in one run, so a busy week
                                  # cannot blow up usage

# Which email sources get their full text handed to Claude. Only prose
# newsletters belong here, where listings can't be pulled out as links.
# LinkedIn alerts are structured job cards that the scraper reads directly.
# Sending their text as well made Claude pull the same jobs out a second time,
# which is why LinkedIn flooded the digest.
DIGEST_SOURCES = {"Study Hall"}

DESC_CHARS    = 900         # characters of job description kept per listing

# How many jobs one morning's digest should have to choose from. The scraper
# first takes a varied set using the per-source caps below. If that comes to
# fewer than DAILY_TARGET, it fills the gap with the best of what was left over,
# whatever the source. Anything still left waits in a queue for a later day.
DAILY_TARGET  = 15
DAILY_MAX     = 25
EMPLOYER_CAP  = 2           # per digest, so one company can't fill the list
QUEUE_DAYS    = 5           # how long a leftover job waits before it's dropped
FILL_MIN_SCORE = 5          # leftovers below this prescore are never used

# The morning digest reads this file at 7:30 AM Eastern. Every job is stamped
# with the digest it belongs to, so it doesn't matter what time GitHub gets
# around to running this. Jobs collected after the cutoff go to tomorrow's.
DIGEST_CUTOFF_HOUR = 7
EASTERN = ZoneInfo("America/New_York")

# Per-source caps, per digest.
PER_SOURCE_CAP = 3
SOURCE_CAPS = {
    "Employer feeds": 8,  # straight from the newsroom's own hiring system
    "Adzuna": 5,
    "LinkedIn": 5,
    "JournalismJobs": 5,
}

# Companies whose own hiring systems publish an open feed. These are the best
# source there is: full description, exact location, posting date, and the link
# goes straight to the application. To add one, open any job on the company's
# careers page and look at the address:
#   job-boards.greenhouse.io/NAME/...  ->  ("greenhouse", "NAME", "Display name")
#   jobs.lever.co/NAME/...             ->  ("lever", "NAME", "Display name")
#   jobs.ashbyhq.com/NAME/...          ->  ("ashby", "NAME", "Display name")
EMPLOYER_FEEDS = [
    # newsrooms and magazines
    ("greenhouse", "axios",              "Axios"),
    ("greenhouse", "semafor",            "Semafor"),
    ("greenhouse", "voxmedia",           "Vox Media"),
    ("greenhouse", "newsweek",           "Newsweek"),
    ("greenhouse", "propublica",         "ProPublica"),
    ("greenhouse", "themarshallproject", "The Marshall Project"),
    ("greenhouse", "couriernewsroom",    "Courier Newsroom"),
    ("greenhouse", "thenewyorktimes",    "The New York Times"),
    ("greenhouse", "forbes",             "Forbes"),
    ("greenhouse", "gallerymediagroup",  "Gallery Media Group"),
    ("lever",      "morningbrew",        "Morning Brew"),
    ("lever",      "slate",              "Slate"),
    ("lever",      "thefp",              "The Free Press"),
    ("lever",      "BDG",                "BDG"),
    ("lever",      "therealdeal",        "The Real Deal"),
    ("lever",      "AfarMedia",          "AFAR"),
    ("ashby",      "stacker",            "Stacker"),
    ("ashby",      "substack",           "Substack"),
    ("greenhouse", "thebaltimorebanner", "The Baltimore Banner"),
    ("greenhouse", "tegnainc",           "TEGNA"),       # stations incl. DC, Tampa
    ("greenhouse", "buzzfeed",           "BuzzFeed"),
    ("greenhouse", "crookedmedia",       "Crooked Media"),
    ("lever",      "Complex",            "Complex"),
    # sports
    ("lever",      "theathletic",        "The Athletic"),
    ("greenhouse", "nflcareers",         "NFL"),
    ("greenhouse", "excelsportsmanagement", "Excel Sports Management"),
    ("greenhouse", "majorleaguesoccer",  "Major League Soccer"),
    ("greenhouse", "barstoolsports",     "Barstool Sports"),
    ("greenhouse", "fubotv",             "Fubo"),
    ("greenhouse", "fanduel",            "FanDuel"),
    ("greenhouse", "fanaticsfbg",        "Fanatics Betting & Gaming"),
    ("greenhouse", "fanaticscollectibles", "Fanatics Collectibles"),
    ("greenhouse", "boomentertainment",  "Boom Entertainment"),
    ("ashby",      "novig",              "Novig"),
    # communications and public affairs
    ("greenhouse", "berlinrosen",        "BerlinRosen"),
    ("greenhouse", "orchestra",          "Orchestra"),
    ("greenhouse", "fgsglobal",          "FGS Global"),
    ("greenhouse", "voxglobal",          "VOX Global"),
    ("greenhouse", "wecommunications",   "WE Communications"),
    ("greenhouse", "blueroseresearch",   "Blue Rose Research"),
    ("greenhouse", "partnershipforpublicservice", "Partnership for Public Service"),
    ("greenhouse", "inkhousehq",         "Inkhouse"),
    ("greenhouse", "hillandknowlton",    "Hill & Knowlton"),
    ("greenhouse", "ketchumuscareers",   "Ketchum"),
    ("greenhouse", "prosek",             "Prosek Partners"),
    ("greenhouse", "mbooth",             "M Booth"),
    ("lever",      "launchsquad",        "LaunchSquad"),
    # Miami and South Florida
    ("greenhouse", "dorsia",             "Dorsia"),
    ("greenhouse", "m18",                "M18"),         # Miami PR firm
    ("greenhouse", "thefloridapanthers", "Florida Panthers"),
    ("greenhouse", "southernpovertylawcenter", "Southern Poverty Law Center"),
]
# These share one owner and post the same opening under each name.
SISTER_COMPANIES = {"orchestra", "berlinrosen", "m18", "inkhouse"}
FEED_MAX_AGE_DAYS = 45      # older postings on a careers page are usually stale

# TOPIC keywords. A title must match at least one of these to survive. Each one
# must start at the beginning of a word. As plain substrings, "communications"
# matched "Telecommunications Specialist" and sent you Air Force radio jobs.
TOPIC_KEYWORDS = [
    # editorial
    "reporter", "editor", "writer", "journalist", "copy editor", "copyeditor",
    "copy desk", "editorial", "correspondent", "producer", "newsroom",
    "news assistant", "news associate", "proofreader", "sportswriter",
    # communications and PR
    "communication", "public affairs", "public relations", "public information",
    "media relations", "press secretary", "press officer", "press assistant",
    "press associate", "spokesperson", "publicist", "speechwriter",
    "account coordinator", "assistant account executive",
    "associate account executive",
    # content and digital
    "content", "copywriter", "digital media", "social media", "multimedia",
    "audience", "newsletter", "publications", "media coordinator",
    "media associate", "media specialist",
    # sports
    "sports information", "sports media",
    # policy, his actual beat
    "policy", "fact-check", "fact check",
]
TOPIC_RE = re.compile(r"\b(?:" + "|".join(map(re.escape, TOPIC_KEYWORDS)) + ")", re.I)

# LEVEL keywords. These are NOT sufficient on their own: "Associate Attorney"
# and "Service Loyalty Coordinator" both passed the old flat list because of
# these words. They are used only for prescoring, never for relevance.
LEVEL_KEYWORDS = [
    "associate", "coordinator", "assistant", "specialist", "junior", "fellow",
]

# Too senior. Whole words only.
SENIOR_RE = re.compile(
    r"\b(senior|sr|director|vp|avp|svp|evp|vice president|chief|head of|"
    r"managing editor|executive editor|executive producer|editor[- ]in[- ]chief|"
    r"principal|lead|manager|president|founder|partner|supervisory|supervising|"
    r"supervisor)\b", re.I)

# Not a job he's after, whatever else the title says
NEVER_RE = re.compile(
    r"\b(intern|interns|internship|internships|co-op|professor|lecturer|"
    r"instructor|faculty|dean|telecommunications?|future opportunit(y|ies)|"
    r"pitch form|talent (pool|community|network)|"
    # "communication" in the radio, hospital-imaging or 911 sense
    r"communications? (operators?|systems?|security)|comsec|dispatcher|"
    r"radiolog\w*|technologist|(epic|ehr) .*report writers?)\b", re.I)

# The wrong field, unless the job is covering that field. A blanket ban on
# "real estate" and "retail" was also throwing out Real Estate Reporter.
WRONG_FIELD_RE = re.compile(
    r"\b(attorney|paralegal|veterinar\w*|nurse|physician|dentist|"
    r"customer service|loyalty|sales|retail|cashier|technician|engineer|"
    r"accountant|bookkeep\w*|teacher|tutor|driver|warehouse|insurance|mortgage|"
    r"real estate|claims|therapist|counselor|caregiver|security guard|janitor)\b",
    re.I)
COVERS_IT_RE = re.compile(r"\b(reporter|editor|writer|journalist|correspondent)\b", re.I)

# Places he'd take a job. Names match in any case; state abbreviations have to
# look like one ("Tampa, FL"), so "va" in ordinary text doesn't count. Hybrid is
# not a location: it used to be on this list, which let through hybrid jobs
# anywhere in the country.
PLACE_NAMES = [
    ("Miami",      4, r"miami|coral gables|fort lauderdale|west palm|boca raton|"
                      r"south florida|doral|hialeah|key biscayne|hollywood, fl|"
                      r"sunrise, fl|aventura|coral springs|miramar, fl"),
    ("New York",   3, r"new york city|new york, (?:ny|new york)|nyc\b|brooklyn|"
                      r"manhattan|queens\b|new york"),
    ("Washington, DC", 3, r"washington,? d\.?\s?c\b|district of columbia"),
    ("Maryland",   3, r"maryland|baltimore|annapolis|bethesda|silver spring|"
                      r"rockville|college park"),
    ("Virginia",   3, r"(?<!west )virginia\b|arlington(?!,? (?:tx|texas))|alexandria, va"),
    ("Florida",    2, r"florida"),
]
PLACE_NAMES = [(n, w, re.compile(r"\b(?:" + p + ")", re.I)) for n, w, p in PLACE_NAMES]
STATE_ABBR = [("Florida", 2, "FL"), ("New York", 2, "NY"), ("New York", 2, r"N\.Y\."),
              ("Maryland", 3, "MD"), ("Virginia", 3, "VA"), ("Washington, DC", 3, "DC")]
STATE_ABBR = [(n, w, re.compile(r"(?:^|[,(/]\s*)" + a + r"(?![A-Za-z])")) for n, w, a in STATE_ABBR]
REMOTE_RE  = re.compile(r"\b(remote|work from home|telecommute|anywhere|nationwide)\b", re.I)
WHOLE_US_RE = re.compile(r"^\s*(united states( of america)?|usa?|u\.s\.a?\.?|nationwide)\s*$", re.I)
ABROAD_RE  = re.compile(
    r"\b(united kingdom|uk|london|(?<!new )england|scotland|ireland|canada|toronto|"
    r"montreal|india|argentina|germany|berlin|france|paris|spain|australia|"
    r"philippines|korea|seoul|japan|tokyo|singapore|hong kong|kenya|nairobi|"
    r"nigeria|mexico|brazil|emea|apac|europe|latam)\b", re.I)


def place_match(loc):
    """(name, weight) of the best target place in a location, or None."""
    best = None
    for name, weight, rx in PLACE_NAMES + STATE_ABBR:
        if rx.search(loc) and (best is None or weight > best[1]):
            best = (name, weight)
    return best


def location_ok(loc):
    """Is this somewhere he'd work? Blank counts as unknown and passes."""
    if not loc or not loc.strip():
        return True
    if place_match(loc):
        return True
    if ABROAD_RE.search(loc):
        return False                 # "Remote, United Kingdom"
    return bool(REMOTE_RE.search(loc) or WHOLE_US_RE.match(loc))


US_STATES = ("alabama alaska arizona arkansas california colorado connecticut delaware "
    "district-of-columbia florida georgia hawaii idaho illinois indiana iowa kansas "
    "kentucky louisiana maine maryland massachusetts michigan minnesota mississippi "
    "missouri montana nebraska nevada new-hampshire new-jersey new-mexico new-york "
    "north-carolina north-dakota ohio oklahoma oregon pennsylvania rhode-island "
    "south-carolina south-dakota tennessee texas utah vermont west-virginia virginia "
    "washington wisconsin wyoming").split()
SLUG_CITIES = ("washington-dc new-york-city new-york silver-spring college-park "
    "fort-lauderdale coral-gables boca-raton west-palm-beach st-petersburg "
    "los-angeles san-francisco san-diego las-vegas").split()

def split_slug(url):
    """
    Title and location from a posting's address. SPJ and PRSA put both there:
    /job/general-assignment-reporter-new-york-new-york-0639. Reading them means
    a New York job is recognised as one even when its page can't be opened.
    """
    parts = [p for p in url.split("?")[0].rstrip("/").split("/") if p]
    slug = next((p for p in reversed(parts)
                 if "-" in p and re.search("[a-z]", p, re.I)
                 and not p.endswith((".html", ".asp"))), "")
    slug = re.sub(r"^(?:[0-9a-f]{24,}|\d+)-", "", slug.lower())   # leading ID
    slug = re.sub(r"-\d+$", "", slug)                            # trailing ID
    title, loc = slug, ""
    if "idealist.org" in url:
        # Idealist ends with the city alone, so "washington" means D.C.
        for tail, name in (("washington", "Washington, DC"), ("new-york", "New York, NY"),
                           ("brooklyn", "New York, NY"), ("miami", "Miami, FL"),
                           ("baltimore", "Baltimore, MD"), ("arlington", "Arlington, VA"),
                           ("remote", "Remote")):
            if slug.endswith("-" + tail):
                return slug[:-len(tail) - 1].replace("-", " ").title(), name
        return slug.replace("-", " ").title(), ""
    state = next((s for s in sorted(US_STATES, key=len, reverse=True)
                  if slug.endswith("-" + s)), "")
    if state:
        head = slug[:-len(state) - 1]
        city = next((c for c in SLUG_CITIES if head.endswith("-" + c)), "") \
               or (head.rsplit("-", 1)[-1] if "-" in head else "")
        if city and head != city:
            title = head[:-len(city) - 1]
            loc = f"{city.replace('-', ' ').title()}, {state.replace('-', ' ').title()}"
            loc = loc.replace("Washington Dc, District Of Columbia", "Washington, DC")
    return title.replace("-", " ").strip().title(), loc


# A bare User-Agent is the most common reason a board returns 403. Real browsers
# send a dozen headers; sending only one is a strong bot signal. This set mimics
# Chrome closely enough to get past most basic filtering.
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"),
    "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
               "image/avif,image/webp,image/apng,*/*;q=0.8"),
    "Accept-Language": "en-US,en;q=0.9",
    # Do NOT add "br" here. It tells sites this script can read Brotli
    # compression. GitHub's runner can't, so pages came back as scrambled bytes
    # and were reported as "page loaded but no listings" for two months.
    "Accept-Encoding": "gzip, deflate",
    "Cache-Control": "max-age=0",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Sec-Ch-Ua": '"Chromium";v="122", "Not(A:Brand";v="24", "Google Chrome";v="122"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Windows"',
    "DNT": "1",
}

# One session for the whole run. Cookies persist, which matters for sites that
# set a token on first contact and reject requests that arrive without it.
SESSION = requests.Session()
SESSION.headers.update(HEADERS)


def fetch(url, timeout=20, retry_403=True):
    """
    GET a page through the shared session. On a 403 or 429, wait and retry once
    with a Referer set, which is enough for some filters. Returns the response
    either way so the caller can record the status.
    """
    r = SESSION.get(url, timeout=timeout)
    if r.status_code in (403, 429) and retry_403:
        time.sleep(3)
        host = "/".join(url.split("/")[:3])
        r = SESSION.get(url, timeout=timeout,
                        headers={"Referer": host + "/", "Sec-Fetch-Site": "same-origin"})
    return r


# Query parameters that only track the click. They change on every email and
# every API call, so a link that carries them never matches the copy already in
# seen_jobs.json, and the same job comes back day after day.
TRACKING_PARAMS = ("utm_", "trackingid", "refid", "trk", "midtoken", "midsig",
                   "otptoken", "lipi")

def normalize_link(url):
    """One canonical form per posting, so dedup can compare links reliably."""
    if not url:
        return url
    m = re.search(r"linkedin\.com/(?:comm/)?jobs/view/(\d+)", url)
    if m:
        return f"https://www.linkedin.com/jobs/view/{m.group(1)}/"
    from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
    try:
        s = urlsplit(url.replace(".gov:443/", ".gov/"))
        q = [(k, v) for k, v in parse_qsl(s.query, keep_blank_values=True)
             if not k.lower().startswith(TRACKING_PARAMS)]
        return urlunsplit((s.scheme, s.netloc, s.path, urlencode(q), ""))
    except ValueError:
        return url


def job_key(url):
    """
    A short, permanent ID for a posting. Adzuna, for one, puts a fresh session
    code in every link it hands out, so the same ad never matched itself.
    """
    url = normalize_link(url or "")
    for name, rx in (("linkedin", r"linkedin\.com/jobs/view/(\d+)"),
                     ("adzuna", r"adzuna\.com/(?:land/ad|details)/(\d+)"),
                     ("usajobs", r"usajobs\.gov.*?/job/(\d+)"),
                     ("journalismjobs", r"journalismjobs\.com/(\d+)"),
                     ("greenhouse", r"greenhouse\.io/.*?jobs/(\d+)"),
                     ("mediabistro", r"mediabistro\.com/jobs/(\d+)")):
        m = re.search(rx, url)
        if m:
            return f"{name}:{m.group(1)}"
    return url


def job_id(url):
    """The same ID, short enough to use as a record name on the Job list page."""
    return hashlib.sha1(job_key(url).encode()).hexdigest()[:12]


SEEN_FILE   = "seen_jobs.json"
SEEN_LINK_DAYS  = 180      # forget old entries so the file stops growing
SEEN_TITLE_DAYS = 60       # after this, the same title at the same employer is
                           # treated as a new opening

def fingerprint(job):
    """
    A source-independent identity for a job, so the same posting is recognised
    whether it arrives from LinkedIn, Adzuna, or a board scrape. Links differ
    between sources, which is why link-only deduplication let the same role
    reappear on consecutive days.

    Returns None when there is no employer to anchor on. Title alone is unsafe:
    fingerprinting on "Associate Editor" would suppress every future Associate
    Editor posting anywhere.
    """
    emp = re.sub(r"[^a-z0-9]", "", (job.get("employer") or "").lower())
    # Drop suffixes that vary between sources for the same company
    for tail in ("digital", "media", "inc", "llc", "group", "company", "corp",
                 "news", "magazine", "publishing"):
        if emp.endswith(tail) and len(emp) > len(tail) + 3:
            emp = emp[:-len(tail)]
    if not emp or len(emp) < 3:
        return None

    title = re.sub(r"[^a-z0-9 ]", " ", (job.get("title") or "").lower())
    title = " ".join(title.split())
    if not title:
        return None
    return f"{title}|{emp}"


def seen_before(job, seen_fp):
    """
    True if this job matches something already sent. Exact match first, then a
    tolerant comparison, because sources write employer names differently:
    "Newsweek" against "Newsweek Digital", "Vox" against "Vox Media".
    """
    fp = fingerprint(job)
    if not fp:
        return False
    if fp in seen_fp:
        return True

    title, emp = fp.split("|", 1)
    for old in seen_fp:
        o_title, o_emp = old.split("|", 1)
        if o_title != title:
            continue
        # Same title. Treat the employers as the same if one contains the
        # other, or they are close enough to be a naming variant.
        if emp.startswith(o_emp) or o_emp.startswith(emp):
            return True
        if difflib.SequenceMatcher(None, emp, o_emp).ratio() > 0.85:
            return True
    return False


OUTPUT_FILE = "job_results.json"

# Per-source diagnostics. Written into job_results.json so failures are
# visible without digging through Actions logs. Every source records why it
# returned what it returned.
DIAG = {}

# Problems worth a line in the morning digest, in plain English
ALERTS = []

def diag(source, **kw):
    DIAG.setdefault(source, {}).update(kw)


# ═══════════════════════════════════════════════════════════
#  FILTERING
# ═══════════════════════════════════════════════════════════

def clean_title(raw):
    """
    Anchor-scan grabs whatever text sits inside a link, which on card-based
    boards is the entire listing: employer, posting age, title, location, and
    the first line of the description all run together. Salvage the title or
    return empty to drop it.
    """
    t = re.sub(r"\s+", " ", raw).strip()

    # Strip a leading "N days ago" / "NEW" / "Featured" badge anywhere early
    t = re.sub(r"\b\d+\s*(?:days?|hours?|weeks?|months?)\s*ago\b", " ", t, flags=re.I)
    t = re.sub(r"^\s*(?:NEW|Featured|Urgent|Hot)\b[\s:-]*", "", t, flags=re.I)
    t = re.sub(r"\s+", " ", t).strip(" -|,")

    # A real job title is short. Anything long is a mashed-up card.
    if len(t) > 90 or len(t) < 4:
        return ""
    return t


# URLs that are category or search pages rather than a single posting
CATEGORY_URL_HINTS = (
    "/jobs/copywriter", "/jobs/editor", "/jobs/writer", "/jobs/reporter",
    "/search", "/category", "/browse", "/all-jobs", "?page=", "/tag/",
)

def is_job_url(url):
    """
    Reject links that point at a list of jobs instead of one job. A real posting
    URL almost always carries an ID: digits, or a long hyphenated slug.
    """
    u = url.lower().rstrip("/")
    if any(h in u for h in CATEGORY_URL_HINTS):
        return False
    # Media Job Board ends every posting in /apply, IRE in /job-detail. The ID
    # is the part before that.
    if re.search(r"/jobs/[A-Za-z0-9]{8}(/apply)?/?$", url.split("?")[0]) \
            and re.search(r"[A-Z0-9]", url.split("?")[0].split("/jobs/")[-1].split("/")[0]):
        return True
    u = re.sub(r"/(apply|job-detail|details?|view)$", "", u.split("?")[0]) + \
        ("?" + u.split("?", 1)[1] if "?" in u else "")
    tail = u.split("/")[-1].split("?")[0]
    query = u.split("?", 1)[1] if "?" in u else ""
    if not tail:
        return False
    has_digits = any(c.isdigit() for c in tail) or bool(re.search(r"=\d{3,}", query))
    long_slug  = tail.count("-") >= 2     # "reporter-oklahoma-voice"
    return has_digits or long_slug


ANY_STATE_RE = re.compile(
    r"([A-Z][\w.'’-]*(?: [A-Z][\w.'’-]*){0,3}), ?("
    + "|".join(s.replace("-", " ").title().replace(" Of ", " of ") for s in US_STATES)
    + r"|A[LKZR]|C[AOT]|D[CE]|FL|GA|HI|I[DLNA]|K[SY]|LA|M[EDAINSOT]|N[EVHJMYCD]|"
      r"O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[TA]|W[AVIY])\b")

def locate(text, title="", employer=""):
    """
    Work out where a job is from the text of its page, or return "".

    Two things used to go wrong here. A posting in Maine was filed under New
    York because the page mentioned New York further down. And JournalismJobs
    labels hybrid roles "Remote / Telecommute: Hybrid", so in-person jobs in
    Pittsburgh and Berkeley were passed along as remote.
    """
    head = text[:1500]
    jj = re.match(r"JournalismJobs\.com - Job Listing - (.*?)(?:See other jobs|Save Share)", head)
    if jj:
        remote = bool(re.search(r"Remote / Telecommute:? (?:Telecommute|Remote|Yes)", head))
        spot = jj.group(1).strip()
        for known in (title, employer):          # they come first on the page
            at = spot.lower().rfind(known.lower()) if known else -1
            if at >= 0:
                spot = spot[at + len(known):].strip()
        if re.search(r"nationwide|all locations", spot, re.I):
            return "Remote"
        return f"{spot} (Remote)" if remote and spot else spot

    head = re.sub(r"Remote\s*/\s*Telecommute:?\s*(?:Hybrid|No)", " ", head)
    if title:                # "Editor, Florida Phoenix" read as a town called Editor
        head = re.sub(re.escape(title), " ", head, flags=re.I)
    first = ANY_STATE_RE.search(head[:900])
    if first:
        remote = REMOTE_RE.search(head[max(0, first.start() - 60):first.end() + 60])
        spot = re.sub(r"^.*\b(?:Street|St\.|Avenue|Ave\.?|Road|Rd\.?|Blvd\.?)[^A-Za-z]*(?=[A-Z])", "",
                      first.group(0).replace("\u00c2", " "))
        return re.sub(r"\s+", " ", spot).strip() + (" (Remote)" if remote else "")
    place = place_match(head)
    if place:
        return place[0]
    return "Remote" if REMOTE_RE.search(head) else ""


def is_relevant(title, location=""):
    """
    A title must contain a TOPIC word. Level words like "associate" and
    "coordinator" are never sufficient on their own: that bug is what let
    "Associate Attorney" and "Service Loyalty Coordinator" through.
    """
    if NEVER_RE.search(title) or SENIOR_RE.search(title):
        return False
    if WRONG_FIELD_RE.search(title) and not COVERS_IT_RE.search(title):
        return False
    if not TOPIC_RE.search(title):
        return False
    return location_ok(location)


def fuzzy_dedupe(jobs):
    """Collapse the same job posted on several boards."""
    out = []
    for job in jobs:
        ta, ea = job["title"].lower().strip(), job.get("employer", "").lower().strip()
        dupe = False
        for kept in out:
            tb, eb = kept["title"].lower().strip(), kept.get("employer", "").lower().strip()
            if ta == tb and ea in SISTER_COMPANIES and eb in SISTER_COMPANIES:
                dupe = True
            elif ea and eb:
                dupe = (difflib.SequenceMatcher(None, ta, tb).ratio() >= 0.92 and
                        difflib.SequenceMatcher(None, ea, eb).ratio() > 0.8)
            else:
                # No employer to compare, so only an identical and fairly
                # specific title counts. Otherwise every board's plain
                # "Reporter" would be folded into one.
                dupe = ta == tb and len(ta.split()) >= 4
            if dupe:
                # Prefer the copy that arrived with a description
                if job.get("description") and not kept.get("description"):
                    kept.update(job)
                break
        if not dupe:
            out.append(job)
    removed = len(jobs) - len(out)
    if removed:
        print(f"  Removed {removed} cross-board duplicates")
    return out


def excerpt(text):
    """
    The part of a posting worth reading: how it opens, plus any sentence about
    experience, pay, deadlines or where you have to live. Those usually sit far
    below the first 900 characters, so scoring used to miss "5+ years required".
    """
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= DESC_CHARS:
        return text
    lead = text[:420].rsplit(" ", 1)[0]
    want = re.compile(r"\b\d+\s*(?:\+|to|-|–)?\s*\d*\s*years?\b|years of|experience (?:in|with|required)|"
                      r"\$\s?\d|salary|deadline|apply by|must (?:be based|live|reside)|"
                      r"based in|hybrid|remote", re.I)
    extra, used = [], len(lead)
    for sent in re.split(r"(?<=[.!?;:])\s+|\s[•·]\s", text[len(lead):]):
        s = sent.strip()[:220]
        if len(s) > 12 and want.search(s) and used + len(s) < DESC_CHARS:
            extra.append(s)
            used += len(s) + 5
    return lead + (" ... " + " | ".join(extra) if extra else text[len(lead):DESC_CHARS])


def prescore(job):
    """
    A cheap guess at quality, used only to decide which jobs are worth one of
    the day's slots. This is NOT the real score. Claude does that later against
    the description.
    """
    t = job["title"].lower()
    loc = job.get("location", "")
    s = 2 if re.search(r"\b(editor|editorial|writer|reporter|communication|content|"
                       r"copy|media relations|public affairs)", t) else 0
    if any(re.search(rf"\b{lv}\b", t) for lv in LEVEL_KEYWORDS):
        s += 2
    if re.search(r"\bsports?\b", t):
        s += 1
    if re.search(r"\b(video|photo|motion|audio) editor\b", t):
        s -= 2                       # a different craft from text editing

    place = place_match(loc)
    if place:
        s += place[1]
    elif REMOTE_RE.search(loc) or WHOLE_US_RE.match(loc):
        # "Madison, WI - Remote" usually still means living in Madison
        s += 1 if re.search(r",\s*[A-Z]{2}\b", loc) else 3

    if job.get("employer"):
        s += 1
    if job.get("source") == "Employer feeds":
        s += 1
    return s


# ═══════════════════════════════════════════════════════════
#  LINK CHECKING
# ═══════════════════════════════════════════════════════════

DEAD_PAGE_SIGNS = [
    "no longer accepting", "position has been filled", "job has expired",
    "posting is closed", "this job is no longer", "no longer available",
    "page not found", "error 404", "404 error", "404 not found",
    "position filled",
]

# If the link lands on one of these, it's a careers homepage, not a posting
GENERIC_ENDINGS = ("/jobs", "/jobs/", "/careers", "/careers/", "/search", "/search/")


PAGE_FACTS = {}     # employer and location a posting's own page declares


def employer_from_page(url, title, text):
    """The employer, from the page's structured data or MediaBistro's heading."""
    name = (PAGE_FACTS.get(url) or {}).get("employer", "")
    if name:
        return html_text(name)[:80]
    if "mediabistro.com" in url:
        # "Local News Reporter Job in Baltimore, MD USA at Hearst Television Local News Reporter"
        m = re.match(re.escape(title) + r" Job in .{2,60}? at (.{2,80}?) " + re.escape(title), text, re.I)
        return m.group(1).strip() if m else ""
    if "statesnewsroom.com" in url:
        return "States Newsroom"
    return ""


def link_is_good(url):
    """
    Returns (True, description_text) if the link loads a real, live posting.
    Returns (False, reason) otherwise.
    """
    if not url or not url.startswith("http"):
        return False, "no url"
    try:
        r = fetch(url, timeout=12, retry_403=False)
    except Exception as e:
        return False, f"unreachable ({type(e).__name__})"

    if r.status_code >= 400:
        return False, f"http {r.status_code}"

    final = r.url.lower().rstrip("/")
    if final.endswith(GENERIC_ENDINGS):
        return False, "redirected to careers index"

    soup = BeautifulSoup(r.text, "html.parser")
    facts = _from_jsonld(soup, url, need_link=False)
    if facts:
        PAGE_FACTS[url] = facts[0]
    for tag in soup(["nav", "header", "footer", "script", "style", "aside"]):
        tag.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))

    low = text[:3000].lower()
    for sign in DEAD_PAGE_SIGNS:
        if sign in low:
            return False, "posting closed"

    if len(text) < 300:
        return False, "page too thin to be a posting"

    return True, text


# Reasons that mean "couldn't look", as opposed to "looked, and it's gone"
COULD_NOT_LOOK = ("page too thin", "unreachable", "http 401", "http 403",
                  "http 429", "http 5")


# ═══════════════════════════════════════════════════════════
#  GENERIC HTML BOARD SCRAPER
# ═══════════════════════════════════════════════════════════

# Links that point at a single posting, used when a board has no recognisable
# listing markup. "/staff-openings/" is States Newsroom; "bulpreview" is
# Maryland's state jobs system.
JOB_LINK_HINTS = ("/job", "/jobs/", "-job/", "/career", "/position", "/opening",
                  "/staff-openings/", "bulpreview", "/vacanc", "/posting")

# Anchor text that says nothing about the job. When a board links each listing
# with "Learn more", the title has to come from the heading above the link.
GENERIC_ANCHORS = {"learn more", "read more", "apply", "apply now", "view job",
                   "details", "more", "view", "see details", "view details",
                   "more info", "view posting", "continue reading"}

JOB_URL_IN_SITEMAP = re.compile(r"/jobs?/[a-z0-9][a-z0-9-]{6,}/?(\d+)?/?$", re.I)


def _abs(link, base):
    if not link:
        return ""
    if link.startswith("//"):
        return "https:" + link
    if not link.startswith("http"):
        return base.rstrip("/") + "/" + link.lstrip("/")
    return link


def _slug_title(url):
    return split_slug(url)[0]


def _from_jsonld(soup, base, need_link=True):
    """
    schema.org JobPosting data. Job boards embed it so Google for Jobs can index
    their listings, and it is in the page even when the visible list is drawn
    by JavaScript.
    """
    out = []
    def walk(node):
        if isinstance(node, list):
            for n in node:
                walk(n)
        elif isinstance(node, dict):
            kind = node.get("@type")
            kinds = kind if isinstance(kind, list) else [kind]
            if "JobPosting" in kinds and node.get("title"):
                org = node.get("hiringOrganization") or {}
                loc = node.get("jobLocation") or {}
                if isinstance(loc, list):
                    loc = loc[0] if loc else {}
                addr = (loc.get("address") or {}) if isinstance(loc, dict) else {}
                place = ", ".join(x for x in (addr.get("addressLocality"),
                                              addr.get("addressRegion")) if isinstance(x, str) and x)
                if node.get("jobLocationType") == "TELECOMMUTE":
                    place = f"{place} (Remote)" if place else "Remote"
                out.append({"title": node["title"],
                            "employer": org.get("name", "") if isinstance(org, dict) else "",
                            "location": place,
                            "link": _abs(node.get("url") or node.get("@id") or "", base)})
            for v in node.values():
                if isinstance(v, (dict, list)):
                    walk(v)
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            walk(json.loads(tag.string or tag.get_text() or "null"))
        except (ValueError, TypeError):
            continue
    return [j for j in out if j["link"] or not need_link]


def _from_embedded_json(soup, base):
    """
    Data that JavaScript-built sites ship inside the page (Next.js puts it in
    __NEXT_DATA__). Looks for objects with a job title and a link to a posting.
    """
    out, seen = [], set()
    def walk(node, depth=0):
        if depth > 14:
            return
        if isinstance(node, list):
            for n in node:
                walk(n, depth + 1)
        elif isinstance(node, dict):
            title = next((node[k] for k in ("jobTitle", "title", "name")
                          if isinstance(node.get(k), str)), "")
            link = next((node[k] for k in ("url", "absolute_url", "applyUrl", "link", "href")
                         if isinstance(node.get(k), str)), "")
            if title and link and any(h in link.lower() for h in JOB_LINK_HINTS):
                link = _abs(link, base)
                if link not in seen:
                    seen.add(link)
                    emp = node.get("orgName") or node.get("companyName") or node.get("company") or ""
                    out.append({"title": title,
                                "employer": emp if isinstance(emp, str) else "",
                                "location": "", "link": link})
            for v in node.values():
                if isinstance(v, (dict, list)):
                    walk(v, depth + 1)
    for tag in soup.find_all("script"):
        raw = (tag.string or "").strip()
        if tag.get("id") == "__NEXT_DATA__" or tag.get("type") == "application/json" \
                or raw.startswith(("{", "[")):
            try:
                walk(json.loads(raw))
            except (ValueError, TypeError):
                continue
    return out


def _parse_feed(xml):
    out = []
    soup = BeautifulSoup(xml, "html.parser")
    for item in soup.find_all(["item", "entry"]):
        t = item.find("title")
        l = item.find("link")
        link = ""
        if l is not None:
            link = l.get("href") or l.get_text(strip=True) or (l.next_sibling or "").strip()
        if t and link:
            out.append({"title": t.get_text(strip=True), "employer": "",
                        "location": "", "link": link.strip()})
    return out


def _from_feed(soup, url, base):
    """An RSS or Atom feed: the one the page advertises, else a few common paths."""
    tried = []
    for tag in soup.find_all("link", href=True):
        if "rss" in (tag.get("type") or "") or "atom" in (tag.get("type") or ""):
            tried.append(_abs(tag["href"], base))
    root = url.split("?")[0].rstrip("/")
    tried += [root + "/feed/", base.rstrip("/") + "/jobs/feed/", base.rstrip("/") + "/rss"]
    for feed in dict.fromkeys(tried):
        try:
            r = fetch(feed, timeout=12, retry_403=False)
        except Exception:
            continue
        if r.status_code == 200 and ("<rss" in r.text[:500] or "<feed" in r.text[:500]):
            # Plenty of sites have a feed of blog posts. Only keep entries whose
            # address looks like a job, or articles get reported as listings.
            jobs = [j for j in _parse_feed(r.text)
                    if any(h in j["link"].lower() for h in JOB_LINK_HINTS)
                    and is_job_url(j["link"])]
            if jobs:
                return jobs
    return []


def _from_sitemap(base):
    """
    The site's sitemap, which lists every page including each posting, and is
    plain XML that needs no JavaScript. Posting URLs usually carry the title as
    a slug, which is enough to filter on; the link check fills in the rest.
    """
    try:
        r = fetch(base.rstrip("/") + "/sitemap.xml", timeout=15, retry_403=False)
    except Exception:
        return []
    if r.status_code != 200:
        return []
    locs = re.findall(r"<loc>\s*([^<]+?)\s*</loc>", r.text)
    # A sitemap index points at further sitemaps; follow the job-related ones
    if locs and all(l.endswith(".xml") for l in locs[:5]):
        sub = [l for l in locs if "job" in l.lower()][:3] or locs[:2]
        locs = []
        for sm in sub:
            try:
                rr = fetch(sm, timeout=15, retry_403=False)
                if rr.status_code == 200:
                    locs += re.findall(r"<loc>\s*([^<]+?)\s*</loc>", rr.text)
            except Exception:
                continue
    out = []
    for loc in locs:
        if JOB_URL_IN_SITEMAP.search(loc.split("?")[0]):
            title, place = split_slug(loc)
            if title:
                out.append({"title": title, "employer": "", "location": place, "link": loc})
    return out[-400:]     # newest postings are usually listed last


def row_place(row):
    """A line in a listing that is nothing but a place: "Miami, FL", "United States"."""
    lines = [l.strip() for l in row.get_text("\n", strip=True).split("\n")]
    spot = next((l for l in lines if re.fullmatch(r"[A-Z][\w .'’-]{1,40}, [A-Z]{2}|United States", l)), "")
    if "Remote" in lines:
        return f"{spot} (Remote)" if spot else "Remote"
    return spot


def too_old(row):
    """Media Job Board keeps listings up for a year or more. Skip the stale ones."""
    t = row.find("time")
    if not t:
        return False
    if t.get("datetime"):
        return _age_days(t["datetime"]) > FEED_MAX_AGE_DAYS
    m = re.search(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4})", t.get_text(" "))
    if m:
        try:
            return _age_days(datetime.strptime(" ".join(m.groups()), "%b %d %Y").date().isoformat()) > FEED_MAX_AGE_DAYS
        except ValueError:
            return False
    return bool(re.search(r"\b([2-9]|1\d) months? ago|years? ago", t.get_text(" ")))


def _from_html(soup, url, base):
    """Listing markup first, then any link that looks like a single posting."""
    rows = (soup.select("article, .job, .job-listing, .job-result, .job-card, "
                        ".jb-job-list-row, li.job, tr.data-row, .views-row")
            or soup.find_all("div", class_=lambda c: c and "job" in c.lower()))
    out = []
    if len(rows) >= 2:
        for row in rows:
            t_tag = row.find(["h2", "h3", "h4"]) or row.find("a")
            if not t_tag:
                continue
            l_tag = row.find(class_=lambda c: c and "location" in c.lower())
            e_tag = row.find(class_=lambda c: c and any(
                k in c.lower() for k in ("company", "employer", "organization", "department")))
            a_tag = t_tag.find("a", href=True) or row.find("a", href=True)
            e_tag = row.find("a", href=re.compile("/company/")) or e_tag
            place = l_tag.get_text(strip=True) if l_tag else row_place(row)
            if too_old(row):
                continue
            out.append({"title": t_tag.get_text(strip=True),
                        "employer": e_tag.get_text(strip=True) if e_tag else "",
                        "location": place,
                        "link": _abs(a_tag["href"] if a_tag else url, base)})
        # One stray <article> wrapping the whole page is not a listing. Only
        # trust the markup when it yields several distinct postings.
        good = [j for j in out if j["link"] != url and is_job_url(j["link"])]
        if len({j["link"] for j in good}) >= 2:
            return good, "selectors"
        out = []

    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not any(k in href.lower() for k in JOB_LINK_HINTS):
            continue
        link = _abs(href, base)
        if not is_job_url(link):
            continue
        # When the link wraps a whole card, the heading inside it is the
        # title; otherwise the first line is, before employer and location.
        inner = a.find(["h1", "h2", "h3", "h4", "h5", "strong"])
        lines = [l for l in a.get_text("\n", strip=True).split("\n") if l.strip()]
        text = inner.get_text(" ", strip=True) if inner else (lines[0] if lines else "")
        if text.lower().strip(" »›>→") in GENERIC_ANCHORS or len(text) < 4:
            head = a.find_previous(["h1", "h2", "h3", "h4"])
            text = head.get_text(" ", strip=True) if head else _slug_title(link)
        out.append({"title": text, "employer": "", "location": "", "link": link})
    return out, "anchor-scan"


def employer_from_link(link, title):
    """JournalismJobs addresses read NUMBER-job-title-employer-name."""
    m = re.search(r"journalismjobs\.com/\d+-([a-z0-9-]+)$", link.lower())
    if not m:
        return ""
    # The site drops punctuation when it builds the address, so compare
    # letters only and take whatever follows the title.
    want = re.sub(r"[^a-z0-9]", "", title.lower())
    got = ""
    slug = m.group(1)
    for i, ch in enumerate(slug):
        if ch.isalnum():
            got += ch
        if got == want:
            return slug[i + 1:].strip("-").replace("-", " ").title()
        if not want.startswith(got):
            break
    return ""


def widget_clues(soup, raw):
    """
    What a page loads its listings with, when they aren't in the page itself.
    IRE's board looked empty for months because a widget draws it afterward.
    """
    want = re.compile(r"job|career|widget|membersuite|posting", re.I)
    srcs = [t.get("src") or "" for t in soup.find_all(["script", "iframe"])]
    urls = re.findall(r"https?:(?:\\?/){2}[^\s\"'<>]{6,140}", raw)
    hits = [u for u in dict.fromkeys(srcs + [x.replace("\\/", "/") for x in urls]) if want.search(u)]
    return "; loads from: " + ", ".join(h[:140] for h in hits[:14]) if hits else ""


def scrape_ire(url):
    """
    IRE's page is drawn by a widget that reads this public data file, so read
    the file. The postings themselves are drawn by a script too, which is why
    they skip the link check.
    """
    try:
        r = fetch(url)
        rows = r.json() if r.status_code == 200 else None
    except Exception as e:
        r, rows = None, None
        print(f"  IRE: {type(e).__name__}")
    if not isinstance(rows, list):
        diag("IRE", http=str(r.status_code) if r is not None else "error", raw=0, kept=0,
             note="IRE's data file didn't load; the widget on ire.org/jobs may have changed")
        print("  IRE: 0  (data file didn't load)")
        return []
    jobs = []
    for p in rows:
        title = clean_title(p.get("job_title") or "")
        spot = ", ".join(x for x in (p.get("city"), p.get("state")) if x)
        mode = p.get("location") or ""
        if mode == "Remote":
            spot = f"{spot} (Remote)" if spot else "Remote"
        ends = str(p.get("expires_on") or "")[:10]
        # With no city, "Hybrid" means somewhere it doesn't say
        if title and p.get("posting_url") and is_relevant(title, spot or mode):
            jobs.append({"title": title, "employer": p.get("company") or "",
                         "location": spot, "link": p["posting_url"], "source": "IRE",
                         "description": f"Listing expires {ends}." if ends else "",
                         "trusted": True})
    diag("IRE", http="200", raw=len(rows), kept=len(jobs), method="data file")
    print(f"  IRE: {len(jobs)}  (via data file, {len(rows)} listings read)")
    return jobs


def scrape_board(name, urls):
    """
    Collect listings from a job board, trying several ways in until one works.

    Many boards send a near-empty page and draw the listings with JavaScript,
    which this script can't run. The listings still exist somewhere readable:
    structured data embedded for Google, data bundled into the page, an RSS
    feed, or the sitemap. The first method that turns anything up wins, and the
    diagnostics record which one, so a board going quiet shows why.
    """
    if name == "IRE":
        return scrape_ire(urls)
    if isinstance(urls, str):
        urls = [urls]
    jobs, methods, statuses, raw_total = [], [], [], 0
    seen_links = set()
    sample = ""

    for url in urls:
        base = "/".join(url.split("/")[:3])
        try:
            r = fetch(url)
        except Exception as e:
            statuses.append(f"error {type(e).__name__}")
            continue
        statuses.append(str(r.status_code))
        if r.status_code in (202, 403, 429) and not methods:
            break            # it said no; asking for the other pages won't help
        if r.status_code != 200:
            continue

        soup = BeautifulSoup(r.text, "html.parser")
        page_title = soup.title.get_text(strip=True)[:60] if soup.title else "no title"
        sample = f"{len(r.text)} chars, {len(soup.find_all('a'))} links, '{page_title}'"
        # Structured data and the visible links are read together, since a
        # page can carry structured data for only a featured job or two.
        ld = _from_jsonld(soup, base)
        html_jobs, method = _from_html(soup, url, base)
        found = ld + [j for j in html_jobs if j["link"] not in {x["link"] for x in ld}]
        if ld:
            method = "structured data" + ("+" + method if html_jobs else "")
        if not found:
            found = [j for j in _from_embedded_json(soup, base) if is_job_url(j["link"])]
            method = "page data"
        if not found:
            found, method = _from_feed(soup, url, base), "rss feed"
        if not found:
            found, method = _from_sitemap(base), "sitemap"
        if not found:
            sample += widget_clues(soup, r.text)
            continue

        methods.append(method)
        raw_total += len(found)
        for j in found:
            title = clean_title(j["title"])
            link = j["link"]
            if not title or not link or link in seen_links:
                continue
            if link.rstrip("/") == url.rstrip("/") or not is_job_url(link):
                continue
            j["employer"] = j.get("employer") or employer_from_link(link, title)
            if is_relevant(title, j.get("location", "")):
                seen_links.add(link)
                jobs.append({"title": title, "employer": j.get("employer", ""),
                             "location": j.get("location", ""), "link": link,
                             "source": name})
        time.sleep(0.3)

    method = "/".join(dict.fromkeys(methods)) or "none"
    http = ",".join(dict.fromkeys(statuses))
    if not methods:
        if statuses and all(s in ("202", "403", "429") for s in statuses):
            note = "the site refuses requests from GitHub's servers"
        elif statuses and all(s == "404" for s in statuses):
            note = "page not found (404): the board moved its listings"
        elif statuses and not any(s == "200" for s in statuses):
            note = f"http {http}"
        else:
            note = "page loaded but no listings found by any method"
        # What the site actually sent, so the next fix isn't a guess
        diag(name, http=http, raw=0, kept=0, method="none", note=note, page=sample)
        print(f"  {name}: 0  ({note})")
    else:
        diag(name, http=http, raw=raw_total, method=method, kept=len(jobs))
        print(f"  {name}: {len(jobs)}  (via {method}, {raw_total} listings read)")
    return jobs


# Job boards. Each entry is a name and one or more listing pages.
#
# Dropped in December 2026: The Muse closed its public API in November, and
# Ragan's TalentHub page is a stream of articles with no listings on it.
HTML_BOARDS = [
    ("JournalismJobs",   ["https://www.journalismjobs.com/job-listings",
                          "https://www.journalismjobs.com/job-listings?location=7",   # DC
                          "https://www.journalismjobs.com/"]),
    ("IRE",              "https://ire-assets.s3.us-west-1.amazonaws.com/widgets/ire-approved-job-postings.json"),
    ("MediaBistro",      ["https://www.mediabistro.com/jobs?category=Writing+%26+Editing",
                          "https://www.mediabistro.com/jobs?category=Marketing+%26+Communications"]),
    # Moved in 2026. The old jobs.mediajobboard.com address refused every request.
    ("Media Job Board",  ["https://mediajobboard.com/search?q=" + q for q in (
                          "communications&location=Miami%2C+FL", "editor&location=Miami%2C+FL",
                          "writer&location=Miami%2C+FL",
                          "communications&location=New+York%2C+NY", "editor&location=New+York%2C+NY",
                          "communications&location=Washington%2C+DC", "editor&location=Washington%2C+DC",
                          "communications&workplace=3", "editor&workplace=3")]),
    ("SPJ",              ["https://jobs.spj.org/q-reporter-jobs.html",
                          "https://jobs.spj.org/q-editor-jobs.html"]),
    ("PRSA",             ["https://jobs.prsa.org/jobs",
                          "https://jobs.prsa.org/l-remote-jobs.html"]),
    ("States Newsroom",  "https://statesnewsroom.com/staff-openings/"),
    ("Idealist",         "https://www.idealist.org/en/jobs?q=communications"),
    ("MD State Jobs",    "https://www.jobapscloud.com/MD/"),
    ("ONA Career Center","https://journalists.careerwebsite.com/jobs/"),
]


# ═══════════════════════════════════════════════════════════
#  EMPLOYER FEEDS
# ═══════════════════════════════════════════════════════════

def html_text(raw):
    """Plain text from HTML that may have been escaped once already."""
    raw = html_lib.unescape(raw or "")
    return re.sub(r"\s+", " ", BeautifulSoup(raw, "html.parser").get_text(" ")).strip()


def _age_days(stamp):
    """Days since a posting date, given ISO text or epoch milliseconds."""
    try:
        if isinstance(stamp, (int, float)):
            when = datetime.fromtimestamp(stamp / 1000, timezone.utc)
        else:
            when = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - when).days
    except (ValueError, TypeError, OverflowError):
        return 0


def read_feed(kind, token, name):
    """One company's open jobs as (jobs, total listed, error)."""
    url = {"greenhouse": f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true",
           "lever":      f"https://api.lever.co/v0/postings/{token}?mode=json",
           "ashby":      f"https://api.ashbyhq.com/posting-api/job-board/{token}"}[kind]
    try:
        r = requests.get(url, timeout=25, headers={"Accept": "application/json"})
        if r.status_code != 200:
            return [], 0, f"{name} (http {r.status_code})"
        data = r.json()
    except Exception as e:
        return [], 0, f"{name} ({type(e).__name__})"

    postings = data if isinstance(data, list) else data.get("jobs", [])
    out = []
    for p in postings:
        if kind == "greenhouse":
            title = p.get("title", "")
            loc   = (p.get("location") or {}).get("name", "")
            link, posted, body = p.get("absolute_url", ""), p.get("first_published"), p.get("content", "")
        elif kind == "lever":
            cats  = p.get("categories") or {}
            title = p.get("text", "")
            loc   = "; ".join(cats.get("allLocations") or [cats.get("location") or ""])
            if p.get("workplaceType") == "remote" and "remote" not in loc.lower():
                loc = f"{loc} (Remote)".strip()
            link, posted = p.get("hostedUrl", ""), p.get("createdAt")
            # Lever keeps the requirements in separate lists
            body = (p.get("descriptionPlain") or "") + " " + " ".join(
                f"{l.get('text', '')}: {l.get('content', '')}" for l in p.get("lists") or [])
        else:
            if p.get("isListed") is False:
                continue
            title = p.get("title", "")
            others = [s.get("location", "") for s in p.get("secondaryLocations") or []]
            loc   = "; ".join(x for x in [p.get("location") or ""] + others if x)
            if p.get("isRemote") and "remote" not in loc.lower():
                loc = f"{loc} (Remote)".strip()
            link, posted, body = p.get("jobUrl", ""), p.get("publishedAt"), p.get("descriptionPlain", "")

        title = clean_title(title)
        if not title or not link or not loc or not is_relevant(title, loc):
            continue
        if _age_days(posted) > FEED_MAX_AGE_DAYS:
            continue
        out.append({"title": title, "employer": name, "location": loc, "link": link,
                    "source": "Employer feeds", "trusted": True,
                    "description": excerpt(html_text(body))})
    return out, len(postings), ""


def scrape_employer_feeds():
    jobs, listed, errors = [], 0, []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for found, total, err in pool.map(lambda f: read_feed(*f), EMPLOYER_FEEDS):
            jobs += found
            listed += total
            if err:
                errors.append(err)
    ok = len(EMPLOYER_FEEDS) - len(errors)
    note = f"{ok} of {len(EMPLOYER_FEEDS)} company feeds read"
    if errors:
        note += "; failed: " + ", ".join(errors)
    diag("Employer feeds", raw=listed, kept=len(jobs), note=note)
    print(f"  Employer feeds: {len(jobs)}  ({listed} listings read, {note})")
    return jobs


# ═══════════════════════════════════════════════════════════
#  API SOURCES
# ═══════════════════════════════════════════════════════════

BOILERPLATE_MARKERS = (
    "unsubscribe", "manage your preferences", "update your preferences",
    "view this email in your browser", "you are receiving this",
    "you're receiving this", "copyright ©", "all rights reserved",
    "sent to you by", "privacy policy", "terms of service",
    "was this forwarded to you", "add us to your address book",
    "no longer wish to receive",
)

def strip_newsletter_boilerplate(text):
    """
    Newsletters carry a lot of text that is not a job: header navigation at the
    top, and an unsubscribe and legal block at the bottom. Cut both so the
    character budget goes to listings.
    """
    lines = [l.rstrip() for l in text.splitlines()]

    # Drop everything from the first footer marker onward
    for i, l in enumerate(lines):
        low = l.lower()
        if any(m in low for m in BOILERPLATE_MARKERS):
            lines = lines[:i]
            break

    out, blanks = [], 0
    for l in lines:
        if not l.strip():
            blanks += 1
            if blanks > 1:
                continue
        else:
            blanks = 0
        # Drop bare social and nav links
        if l.strip().lower() in ("twitter", "facebook", "instagram", "linkedin",
                                 "share", "forward", "web version", "view online"):
            continue
        out.append(l)

    return "\n".join(out).strip()


# Lines inside a LinkedIn job card that are badges, not the title
LINKEDIN_BADGE = re.compile(
    r"^(actively recruiting|easy apply|promoted|new|be an early applicant|"
    r"view job|apply|save|see all jobs|\d+\s+(connections?|school alum(ni|nus)?|"
    r"company alum(ni|nus)?|applicants?)|.*\$.*|.*/\s*(hour|hr|year|yr))$", re.I)


def parse_linkedin_alert(soup, label):
    """
    Read job cards out of a LinkedIn alert email.

    Each card links to the same posting more than once (the title, the logo,
    the whole card), and every link carries a tracking code that changes from
    email to email. Grouping by LinkedIn's job ID collapses those into one job.
    Reading the card's lines separately gives a clean title plus the
    "Employer · Location" line, which the old anchor-text approach mashed
    together into one long title with no employer.
    """
    cards = {}
    for a in soup.find_all("a", href=True):
        m = re.search(r"linkedin\.com/(?:comm/)?jobs/view/(\d+)", a["href"])
        if not m:
            continue
        card = cards.setdefault(m.group(1), {"title": "", "employer": "", "location": ""})
        lines = [l.strip() for l in a.get_text("\n", strip=True).split("\n") if l.strip()]
        for line in lines:
            if re.search(r"\s·\s", line):
                if not card["employer"]:
                    emp, loc = re.split(r"\s+·\s+", line, maxsplit=1)
                    card["employer"], card["location"] = emp.strip(), loc.strip()
            elif not card["title"] and len(line) > 3 and not LINKEDIN_BADGE.match(line):
                card["title"] = line

    jobs = []
    for job_id, card in cards.items():
        title = clean_title(card["title"])
        if not title or not is_relevant(title, card["location"]):
            continue
        jobs.append({"title": title, "employer": card["employer"],
                     "location": card["location"],
                     "link": f"https://www.linkedin.com/jobs/view/{job_id}/",
                     "from_email": True, "source": label})
    return jobs, len(cards)


def generic_email_jobs(soup, label):
    """Anchors that read like job titles, for newsletters without a known format."""
    jobs = []
    for a in soup.find_all("a", href=True):
        anchor = a.get_text(strip=True)
        href   = a["href"]
        if (len(anchor) > 8 and href.startswith("http")
                and "unsubscribe" not in href.lower()
                and is_relevant(anchor)):
            # Newsletter anchors usually read "Title at Employer" or "Title |
            # Employer". Splitting them gives each job an employer, which is
            # what makes cross-source dedup possible.
            raw = clean_title(anchor) or anchor
            emp = ""
            mm = re.match(r"^(.*?)\s+(?:at|@|\||–|,)\s+(.+)$", raw)
            if mm and len(mm.group(1)) > 3:
                raw, emp = mm.group(1).strip(), mm.group(2).strip()
            jobs.append({"title": raw, "employer": emp, "location": "",
                         "from_email": True, "link": href, "source": label})
    return jobs


# Invisible characters that marketing emails pad their preview text with.
# Study Hall's opens with hundreds of them, which ate into the character cap.
INVISIBLE = re.compile(r"[͏​-‏ ­﻿]")


def open_mailbox():
    """
    Log in to Gmail, retrying with a pause. Logins from GitHub's shared servers
    get turned away now and then and work again a minute later. Opened
    read-only, so this never marks his mail as read.

    On December 23 Gmail answered "Failed to parse your command", meaning the
    login line reached it malformed. Python sends the address exactly as it is
    stored, so a stray space or line break breaks the line. Both values are now
    trimmed and the address is quoted. The second try sends the login encoded,
    which has no punctuation in it to misread.
    """
    import imaplib
    user, password = GMAIL_ADDRESS.strip(), re.sub(r"\s", "", GMAIL_APP_PASS)
    for wait, encoded in ((15, False), (45, True), (None, False)):
        try:
            mail = imaplib.IMAP4_SSL("imap.gmail.com")
            if encoded:
                mail.authenticate("PLAIN", lambda _: f"\0{user}\0{password}".encode())
            else:
                mail.login(f'"{user}"', password)
            mail.select("inbox", readonly=True)
            diag("Gmail", note="logged in on try " + {15: "1", 45: "2 (encoded)"}.get(wait, "3"))
            print(f"  Gmail: {DIAG['Gmail']['note']}")
            return mail
        except Exception:
            if wait is None:
                raise
            time.sleep(wait)


def scrape_newsletters(seen_emails=frozenset()):
    """
    Read job newsletters out of Gmail over IMAP.

    Study Hall's opportunities email is a paid weekly roundup of freelance calls,
    staff openings, fellowships, and grants. There is no public page to scrape and
    no API, so email is the only route in.

    Rather than guess at the newsletter's markup, this pulls two things:
      1. Any hyperlink whose anchor text reads like a job title, which goes
         straight into the normal pipeline.
      2. The email's plain text, which is handed to Claude to read properly.

    Newsletter prose is too irregular for a regex and Claude is good at exactly
    this, so the split follows the usual rule: Python does the mechanical part,
    Claude does the judgment.
    """
    import email as email_lib
    from email.header import decode_header

    jobs, digests, processed = [], [], set()

    if GMAIL_APP_PASS.startswith("your-"):
        diag("Newsletters", kept=0, note="SKIPPED: GMAIL_APP_PASS not set")
        print("  Newsletters: skipped (no Gmail app password)")
        return jobs, digests, set()

    since = (datetime.now() - timedelta(days=NEWSLETTER_LOOKBACK_DAYS)).strftime("%d-%b-%Y")

    try:
        mail = open_mailbox()

        # Counts are kept per source, not per sender address. LinkedIn sends
        # alerts from two addresses; reporting each address separately let the
        # empty one overwrite the one that had mail, so the diagnostics said no
        # LinkedIn email arrived on days when three had.
        stats = {}
        for domain, label in NEWSLETTER_SENDERS.items():
            st = stats.setdefault(label, {"new": 0, "seen": 0, "links": 0,
                                          "cards": 0, "error": ""})
            try:
                _, data = mail.search(None, f'(FROM "{domain}" SINCE {since})')
                ids = data[0].split()

                # LinkedIn sends about three a day. Reading only the newest four
                # meant two missed runs lost a day of alerts.
                for num in ids[-24:]:
                    _, head = mail.fetch(num, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
                    msg_id = (email_lib.message_from_bytes(head[0][1])
                              .get("Message-ID") or "").strip()
                    if msg_id and msg_id in seen_emails:
                        st["seen"] += 1
                        continue
                    _, raw = mail.fetch(num, "(BODY.PEEK[])")
                    msg = email_lib.message_from_bytes(raw[0][1])
                    st["new"] += 1

                    subject = ""
                    for part, enc in decode_header(msg.get("Subject", "")):
                        subject += part.decode(enc or "utf-8", "ignore") if isinstance(part, bytes) else part

                    html = text = ""
                    if msg.is_multipart():
                        for part in msg.walk():
                            ctype = part.get_content_type()
                            if ctype == "text/html" and not html:
                                html = part.get_payload(decode=True).decode("utf-8", "ignore")
                            elif ctype == "text/plain" and not text:
                                text = part.get_payload(decode=True).decode("utf-8", "ignore")
                    else:
                        payload = msg.get_payload(decode=True)
                        if payload:
                            body = payload.decode("utf-8", "ignore")
                            if msg.get_content_type() == "text/html":
                                html = body
                            else:
                                text = body

                    if html:
                        soup = BeautifulSoup(html, "html.parser")
                        for tag in soup(["script", "style"]):
                            tag.decompose()
                        if label == "LinkedIn":
                            found, cards = parse_linkedin_alert(soup, label)
                            st["cards"] += cards
                        elif label in DIGEST_SOURCES:
                            found = []       # Claude reads the text instead
                        else:
                            found = generic_email_jobs(soup, label)
                        jobs += found
                        st["links"] += len(found)
                        text = soup.get_text("\n", strip=True)

                    # The readable text goes to Claude only for prose
                    # newsletters. Boilerplate and invisible padding are
                    # stripped first so the character budget goes to listings.
                    if label in DIGEST_SOURCES and text:
                        text = INVISIBLE.sub("", text).replace("\xa0", " ")
                        text = re.sub(r"[ \t]{2,}", " ", text)
                        clean = strip_newsletter_boilerplate(text)
                        clean = re.sub(r"\n{3,}", "\n\n", clean)[:NEWSLETTER_CHAR_CAP]
                        used = sum(len(d.get("body", "")) for d in digests)
                        if used + len(clean) > NEWSLETTER_TOTAL_CAP:
                            clean = clean[:max(0, NEWSLETTER_TOTAL_CAP - used)]
                        digests.append({"source": label, "subject": subject,
                                        "id": msg_id,
                                        "date": msg.get("Date", ""), "body": clean})

                    # Only now is the email safely read. Marking it earlier
                    # would lose it if anything above failed.
                    if msg_id:
                        processed.add(msg_id)

            except Exception as e:
                st["error"] = type(e).__name__

        for label, st in stats.items():
            if st["error"]:
                note = f"error: {st['error']}"
            elif st["new"] == 0 and st["seen"] == 0:
                note = f"no email in the last {NEWSLETTER_LOOKBACK_DAYS} days"
            elif st["new"] == 0:
                note = (f"no new email ({st['seen']} already read in an "
                        f"earlier run)")
            else:
                note = (f"{st['new']} new email(s)" if label in DIGEST_SOURCES else
                        f"{st['new']} new email(s), {st['links']} relevant job(s)")
                if label == "LinkedIn":
                    note += f" out of {st['cards']} in the alerts"
                if label in DIGEST_SOURCES:
                    note += ", full text sent to Claude"
                if label == "LinkedIn" and st["cards"] == 0:
                    note += ". No job cards found: LinkedIn may have changed its email layout"
            diag(label, kept=st["links"], note=note)
            print(f"  {label}: {note}")

        mail.logout()

    except Exception as e:
        # This file is public, so strip any address out of Gmail's message
        why = re.sub(r"\S+@\S+", "[address]", str(e))[:140]
        diag("Newsletters", kept=0, note=f"Gmail error: {why or type(e).__name__}")
        ALERTS.append("Couldn't read Gmail, so no LinkedIn or Study Hall today. The "
                      f"emails will be picked up next time it works. Gmail said: {why}")
        print(f"  Newsletters: Gmail error ({why})")

    return jobs, digests, processed


def scrape_adzuna():
    """
    Aggregates hundreds of sources. The free plan allows 25 calls a minute and
    1,000 a week. This makes 33 per run, spaced out; two runs a day is 462 a week.
    """
    jobs, errors, read, miami = [], 0, 0, 0
    if ADZUNA_APP_ID.startswith("your-"):
        diag("Adzuna", kept=0, note="SKIPPED: no API key set")
        print("  Adzuna: skipped (no key)")
        return jobs
    queries = ["communications", "editor", "content writer", "public affairs",
               "journalist", "social media"]
    searches = [(q, where) for q in queries
                for where in ("miami", "new york", "washington dc", "maryland")]
    searches += [(q, "miami") for q in ("public relations", "reporter", "producer",
                                        "copywriter", "digital content")]
    searches += [(q + " remote", "") for q in ("editor", "writer", "communications", "reporter")]

    for what, where in searches:
        params = {"app_id": ADZUNA_APP_ID, "app_key": ADZUNA_APP_KEY,
                  "results_per_page": 50, "what": what, "sort_by": "date",
                  "max_days_old": 5}
        if where:
            params["where"] = where
        try:
            r = requests.get("https://api.adzuna.com/v1/api/jobs/us/search/1",
                             params=params, timeout=20)
            if r.status_code != 200:
                errors += 1
                diag("Adzuna", http=r.status_code)
                if r.status_code in (401, 403) or errors >= 4:
                    break
                time.sleep(8)
                continue
            for it in r.json().get("results", []):
                read += 1
                miami += where == "miami"
                title = clean_title(html_text(it.get("title", "")))
                desc  = html_text(it.get("description", ""))
                loc   = (it.get("location") or {}).get("display_name", "")
                if not where:
                    if not re.search(r"\bremote\b", f"{title} {desc}", re.I):
                        continue
                    loc = f"{loc} (Remote)".strip()
                if title and is_relevant(title, loc):
                    jobs.append({
                        "title": title,
                        "employer": (it.get("company") or {}).get("display_name", ""),
                        "location": loc,
                        "link": it.get("redirect_url", ""),
                        "description": excerpt(desc),
                        # Adzuna only returns live ads, and it blocks GitHub's
                        # servers from opening them. The old link check read
                        # that as a dead link and threw out 94% of its jobs.
                        "trusted": True,
                        "source": "Adzuna"})
        except Exception:
            errors += 1
        time.sleep(2.6)
    diag("Adzuna", raw=read, kept=len(jobs), miami_read=miami,
         miami_kept=sum("miami" in j["location"].lower() for j in jobs))
    if errors >= len(searches) // 2 or (errors and not jobs):
        diag("Adzuna", note=f"{errors} of its searches failed")
        ALERTS.append(f"Adzuna failed on {errors} searches, last status "
                      f"{DIAG['Adzuna'].get('http', 'no response')}.")
    print(f"  Adzuna: {len(jobs)}  ({errors} failed searches)")
    return jobs


def usajobs_summary(p):
    """Grade, pay, closing date and duties, from the official record."""
    pay = (p.get("PositionRemuneration") or [{}])[0]
    details = (p.get("UserArea") or {}).get("Details") or {}
    grade = "/".join(x for x in (details.get("LowGrade"), details.get("HighGrade")) if x)
    bits = [f"Grade {grade}." if grade else "",
            f"Pay ${pay.get('MinimumRange')} to ${pay.get('MaximumRange')}." if pay.get("MinimumRange") else "",
            f"Application deadline {str(p.get('ApplicationCloseDate'))[:10]}." if p.get("ApplicationCloseDate") else "",
            details.get("JobSummary") or "", p.get("QualificationSummary") or ""]
    return excerpt(html_text(" ".join(b for b in bits if b)))


def scrape_usajobs():
    """Federal roles, from the free official API."""
    jobs, read = [], 0
    if USAJOBS_API_KEY.startswith("your-"):
        diag("USAJobs", kept=0,
             note="SKIPPED: USAJOBS_API_KEY secret not set in the repo")
        print("  USAJobs: skipped (no key)")
        return jobs
    for kw in ["communications", "public affairs", "writer editor"]:
        for state in ["FL", "NY", "MD", "DC"]:
            try:
                r = requests.get("https://data.usajobs.gov/api/search",
                                 headers={"Host": "data.usajobs.gov",
                                          "User-Agent": USAJOBS_EMAIL,
                                          "Authorization-Key": USAJOBS_API_KEY},
                                 params={"Keyword": kw, "LocationName": state,
                                         "ResultsPerPage": 20},
                                 timeout=15)
                if r.status_code != 200:
                    diag("USAJobs", http=r.status_code, kept=0,
                         note="check USAJOBS_API_KEY and USAJOBS_EMAIL secrets")
                    print(f"  USAJobs: 0  (http {r.status_code})")
                    return jobs
                for it in r.json().get("SearchResult", {}).get("SearchResultItems", []):
                    p = it.get("MatchedObjectDescriptor", {})
                    read += 1
                    title = p.get("PositionTitle", "")
                    loc = p.get("PositionLocationDisplay", "")
                    if is_relevant(title, loc):
                        jobs.append({"title": title,
                                     "employer": p.get("OrganizationName", ""),
                                     "location": loc,
                                     "link": p.get("PositionURI", ""),
                                     "description": usajobs_summary(p),
                                     "trusted": True,
                                     "source": "USAJobs"})
                time.sleep(0.6)
            except Exception:
                pass
    diag("USAJobs", raw=read, kept=len(jobs))
    print(f"  USAJobs: {len(jobs)}")
    return jobs


# ═══════════════════════════════════════════════════════════
#  MAIN
# ═══════════════════════════════════════════════════════════

def preflight():
    """
    Confirm we can actually reach the open internet before doing anything.
    Without this the script quietly writes an empty result file when it is
    running somewhere with a restricted network, and the digest looks fine
    while being silently empty every day.
    """
    probes = ["https://www.journalismjobs.com/", "https://www.usajobs.gov/",
              "https://api.lever.co/v0/postings/slate?mode=json"]
    for url in probes:
        try:
            r = fetch(url, timeout=10, retry_403=False)
            if r.status_code < 500:
                return
        except Exception:
            continue
    raise SystemExit(
        "\nFATAL: no network access to job boards from this environment.\n"
        "Every source would return nothing and the digest would be silently\n"
        "empty. Refusing to write a misleading result file.\n"
        "This script must run somewhere with open outbound network access,\n"
        "such as GitHub Actions. It cannot run inside the Cowork sandbox.\n")


def tally(jobs):
    out = {}
    for j in jobs:
        out[j["source"]] = out.get(j["source"], 0) + 1
    return out


def digest_date_for(now):
    """The morning digest a job collected right now belongs to."""
    local = now.astimezone(EASTERN)
    day = local.date()
    if local.hour >= DIGEST_CUTOFF_HOUR:
        day += timedelta(days=1)
    return day.isoformat()


def load_seen(today):
    """History from earlier runs. Reads every format this file has ever had."""
    state = {"links": {}, "fingerprints": {}, "emails": {}, "queue": [], "health": {}}
    if not os.path.exists(SEEN_FILE):
        return state
    with open(SEEN_FILE) as f:
        raw = json.load(f)
    if isinstance(raw, list):                      # the original: a list of links
        raw = {"links": raw}
    for part, clean in (("links", job_key), ("fingerprints", str), ("emails", str)):
        old = raw.get(part, {})
        if isinstance(old, list):                  # no dates yet: start from today
            old = {x: today for x in old}
        state[part] = {clean(k): d for k, d in old.items()}
    state["queue"]  = raw.get("queue", [])
    state["health"] = raw.get("health", {})
    return state


def save_seen(state, today):
    def since(days):
        return (datetime.fromisoformat(today) - timedelta(days=days)).date().isoformat()
    for part, days in (("links", SEEN_LINK_DAYS), ("fingerprints", SEEN_TITLE_DAYS),
                       ("emails", 60)):
        limit = since(days)
        state[part] = {k: d for k, d in sorted(state[part].items()) if d >= limit}
    with open(SEEN_FILE, "w") as f:
        json.dump(state, f, indent=1)


def vet(job, dropped):
    """
    Final check on one job. Returns "ok", "gone" (never show it), or "later"
    (couldn't tell today, so try again on the next run).
    """
    def drop(reason, verdict="gone"):
        per = dropped.setdefault(job["source"], {})
        per[reason] = per.get(reason, 0) + 1
        return verdict

    # Straight from an employer, an official API, or an alert email. These are
    # current by definition, and several of the sites block GitHub's servers.
    if job.get("trusted") or job.get("from_email"):
        job.setdefault("description", "")
        job["link_checked"] = False
        return "ok"

    ok, result = link_is_good(job["link"])
    time.sleep(0.3)
    if not ok:
        if not result.startswith(COULD_NOT_LOOK):
            return drop(result)
        # The page wouldn't open for us, but the board lists it right now.
        # If we know where the job is, that's enough to pass it along.
        if job.get("location"):
            job["description"] = ""
            job["link_checked"] = False
            return "ok"
        return drop(result, "later")

    if not job.get("employer"):
        job["employer"] = employer_from_page(job["link"], job["title"], result)
    if not job.get("location"):
        where = locate(result, job["title"], job.get("employer", ""))
        if not where or not location_ok(where):
            return drop("outside target areas")
        job["location"] = where
    job["description"] = excerpt(result)
    job["link_checked"] = True
    return "ok"


def choose(pool, already, dropped):
    """
    Pick this run's jobs for the upcoming digest.

    First pass is varied: one job per source in turn, up to each source's cap.
    Second pass only runs if the digest would still be short of DAILY_TARGET,
    and takes the best leftovers from anywhere. Even then no source goes past
    twice its cap, so a slow day can't turn into a list of LinkedIn links.
    Returns (picked, gone, left).
    """
    picked, gone, left = [], [], []
    per_source, per_employer = tally(already), {}

    def employer(j):
        return re.sub(r"[^a-z0-9]", "", (j.get("employer") or "").lower())
    for j in already:
        if employer(j):
            per_employer[employer(j)] = per_employer.get(employer(j), 0) + 1

    def take(job):
        """True if the job was used up, whether it was picked or thrown out."""
        e = employer(job)
        if e and per_employer.get(e, 0) >= EMPLOYER_CAP:
            return False
        verdict = vet(job, dropped)
        if verdict == "ok":
            picked.append(job)
            per_source[job["source"]] = per_source.get(job["source"], 0) + 1
            if e:
                per_employer[e] = per_employer.get(e, 0) + 1
        elif verdict == "gone":
            gone.append(job)
        return True

    def room(limit):
        return len(already) + len(picked) < limit

    buckets = {}
    for job in sorted(pool, key=prescore, reverse=True):
        buckets.setdefault(job["source"], []).append(job)
    while any(buckets.values()) and room(DAILY_MAX):
        for src in sorted(buckets, key=lambda s: len(buckets[s])):
            cap = SOURCE_CAPS.get(src, PER_SOURCE_CAP)
            while buckets[src] and room(DAILY_MAX):
                if per_source.get(src, 0) >= cap:
                    left += buckets[src]
                    buckets[src] = []
                    break
                before = len(picked)
                job = buckets[src].pop(0)
                if not take(job):
                    left.append(job)
                if len(picked) > before:
                    break                          # next source's turn
    for rest in buckets.values():
        left += rest

    still_left = []
    for job in sorted(left, key=prescore, reverse=True):
        ceiling = 2 * SOURCE_CAPS.get(job["source"], PER_SOURCE_CAP)
        if not (room(DAILY_TARGET) and prescore(job) >= FILL_MIN_SCORE
                and per_source.get(job["source"], 0) < ceiling and take(job)):
            still_left.append(job)
    return picked, gone, still_left


def record_funnel(found, new, final, dropped):
    """
    Where each source's jobs went.
      found    matched the filters this run
      new      not sent on an earlier day
      final    added to the file this run
      dropped  thrown out at the final check, with reasons
    """
    for src in sorted(set(found) | set(new) | set(final)):
        diag(src, found=found.get(src, 0), new=new.get(src, 0), final=final.get(src, 0))
        if dropped.get(src):
            diag(src, dropped=dropped[src])
    print("\n  Source funnel (found > new > final):")
    for src in sorted(found, key=lambda s: -found[s]):
        print(f"    {src:18} {found.get(src,0):>4} > {new.get(src,0):>4} > "
              f"{final.get(src,0):>3}   {dropped.get(src) or ''}")


def check_health(health, today):
    """
    Notice a source that has quietly stopped working. Several boards returned
    nothing for two months and nobody could tell, because a zero looks the same
    on a slow day and on a broken one. Reported once a week, on Mondays.
    """
    names = [n for n, _ in HTML_BOARDS] + ["Employer feeds", "Adzuna", "USAJobs"] + \
            sorted(set(NEWSLETTER_SENDERS.values()) - DIGEST_SOURCES)
    now = datetime.fromisoformat(today)
    quiet = []
    for name in names:
        h = health.setdefault(name, {"last_found": today, "last_used": today})
        d = DIAG.get(name, {})
        # "raw" counts listings read before filtering, so a board that works
        # but has nothing for him this week isn't called broken
        if d.get("raw") or d.get("found") or d.get("kept"):
            h["last_found"] = today
        if d.get("final"):
            h["last_used"] = today
        dark = (now - datetime.fromisoformat(h["last_found"])).days
        if dark >= 7:
            quiet.append(f"{name} ({dark} days)")
    for gone in set(health) - set(names):
        del health[gone]
    feeds = DIAG.get("Employer feeds", {}).get("note", "")
    if "failed:" in feeds and now.weekday() == 0:
        ALERTS.append("Company feeds that didn't load (the company may have changed "
                      "hiring systems): " + feeds.split("failed: ")[1] + ".")
    if quiet and now.weekday() == 0:
        ALERTS.append("These sources have found nothing lately and may be broken: "
                      + ", ".join(quiet) + ".")


def main():
    now = datetime.now(timezone.utc)
    today = now.astimezone(EASTERN).date().isoformat()
    digest = digest_date_for(now)
    print(f"\nJob collection starting, {now:%Y-%m-%d %H:%M} UTC, for the {digest} digest\n")
    preflight()

    state = load_seen(today)
    print(f"{len(state['links'])} jobs on record, {len(state['queue'])} waiting in the queue\n")

    # Jobs from recent runs stay in the file, so a second run on the same day
    # adds to the digest and never wipes it
    kept_jobs, kept_news = [], []
    if os.path.exists(OUTPUT_FILE):
        try:
            with open(OUTPUT_FILE) as f:
                old = json.load(f)
            keep_from = (datetime.fromisoformat(digest) - timedelta(days=1)).date().isoformat()
            kept_jobs = [j for j in old.get("jobs", []) if j.get("digest_date", "") >= keep_from]
            kept_news = [n for n in old.get("newsletters", []) if n.get("digest_date", "") >= keep_from]
        except ValueError:
            pass

    print("Collecting:")
    jobs = []
    for name, urls in HTML_BOARDS:
        jobs += scrape_board(name, urls)
        time.sleep(0.3)
    jobs += scrape_employer_feeds()
    jobs += scrape_adzuna()
    jobs += scrape_usajobs()
    news_jobs, news, read_emails = scrape_newsletters(state["emails"])
    jobs += news_jobs
    found = tally(jobs)
    print(f"\nRaw matches: {len(jobs)}")

    if not jobs and not news:
        raise SystemExit("FATAL: every source came back empty. Keeping the last good file.")

    # Leftovers from earlier runs compete with today's finds
    limit = (datetime.fromisoformat(today) - timedelta(days=QUEUE_DAYS)).date().isoformat()
    jobs += [j for j in state["queue"] if j.get("queued", "") >= limit]

    unique, keys = [], set()
    for j in jobs:
        j["link"] = normalize_link(j["link"])
        key = job_key(j["link"])
        if key in keys or key in state["links"] or not is_relevant(j["title"], j.get("location", "")):
            continue
        keys.add(key)
        unique.append(j)
    fresh = [j for j in fuzzy_dedupe(unique) if not seen_before(j, state["fingerprints"])]
    new = tally(fresh)
    print(f"Not sent before: {len(fresh)}")

    already = [j for j in kept_jobs if j["digest_date"] == digest]
    dropped = {}
    picked, gone, left = choose(fresh, already, dropped)

    for j in picked:
        j["digest_date"] = digest
        for k in ("queued", "trusted", "from_email"):
            j.pop(k, None)
    for n in news:
        n["digest_date"] = digest

    # Only jobs that were shown, or are gone for good, count as seen. The rest
    # wait their turn. Before this, anything over the cap in a LinkedIn email
    # was lost, because the email itself is only read once.
    for j in picked + gone:
        state["links"][job_key(j["link"])] = today
        if fingerprint(j):
            state["fingerprints"][fingerprint(j)] = today
    for j in left:
        j.setdefault("queued", today)
        j["description"] = (j.get("description") or "")[:500]
    # An alert email is read once, so its jobs can't be found again. Boards and
    # company feeds list theirs again tomorrow. Email jobs get their places first.
    mailed = [j for j in left if j.get("from_email")][:150]
    others = [j for j in left if not j.get("from_email")]
    state["queue"] = mailed + others[:max(20, 80 - len(mailed))]
    for e in read_emails:
        state["emails"][e] = today

    final = tally(picked)
    record_funnel(found, new, final, dropped)
    check_health(state["health"], today)

    everything = kept_jobs + picked
    for j in everything:
        j["id"] = job_id(j["link"])
    n_today = sum(1 for j in everything if j["digest_date"] == digest)
    with open(OUTPUT_FILE, "w") as f:
        json.dump({"generated": now.isoformat(timespec="seconds"),
                   "digest_date": digest,
                   "count": n_today,
                   "alerts": ALERTS,
                   "waiting_in_queue": len(state["queue"]),
                   "diagnostics": DIAG,
                   "newsletters": kept_news + news,
                   "jobs": everything}, f, indent=1)
    save_seen(state, today)

    for a in ALERTS:
        print(f"\nALERT: {a}")
    print(f"\nDone. Added {len(picked)}; the {digest} digest now has {n_today} jobs. "
          f"{len(state['queue'])} waiting.")


if __name__ == "__main__":
    main()
