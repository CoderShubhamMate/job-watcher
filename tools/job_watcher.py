import json
import os
import re
import smtplib
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime, timezone

SIMPLIFY_URL = "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json"
JOB_RADAR_URL = "https://raw.githubusercontent.com/4ditya-sharma/job-radar/radar-data/data/jobs.json"
TRACKER_2027_URL = "https://raw.githubusercontent.com/SuryaHarikrishnan/2027-internship-tracker/master/data/listings.json"
SEEN_FILE = os.path.join(os.path.dirname(__file__), "seen_jobs.json")
STATE_FILE = os.path.join(os.path.dirname(__file__), "watcher_state.json")
SOURCES_FILE = os.path.join(os.path.dirname(__file__), "career_sources.json")
APPLIED_FILE = os.path.join(os.path.dirname(__file__), "applied_jobs.json")

ALERT_INTERVAL_HOURS = max(1, int(os.environ.get("ALERT_INTERVAL_HOURS", "2")))
SEND_EMPTY_EMAIL = os.environ.get("SEND_EMPTY_EMAIL", "true").strip().lower() in ("1", "true", "yes")
FORCE_EMAIL = os.environ.get("FORCE_EMAIL", "false").strip().lower() in ("1", "true", "yes")

PROFILE_SKILLS = [
    "python", "sql", "javascript", "typescript", "c++", "php",
    "rest api", "rest apis", "fastapi", "node.js", "nodejs", "express",
    "postgresql", "mysql", "oracle", "pandas", "numpy",
    "git", "postman", "pytest", "docker", "aws", "rag", "nlp", "machine learning"
]

TECH_ROLE_KEYWORDS = [
    "software", "backend", "full-stack", "fullstack", "developer", "engineer",
    "python", "data", "ai", "ml", "devops", "cloud", "sde", "swe", "tech"
]

INDIA_ANALYST_TITLES = [
    "junior data analyst", "mis executive", "reporting analyst",
    "operations analyst", "data quality analyst", "bi analyst trainee",
    "graduate analyst", "data analytics intern"
]

NON_TECH_EXCLUDE = [
    "annotator", "korean", "french", "spanish", "german", "product manager",
    "product operations", "sales", "marketing", "hr", "recruiter", "content",
    "writer", "voice", "customer support", "data entry", "ai trainer",
    "phd", "doctorate", "postdoc", "senior", "staff", "principal", "lead"
]

EXPERIENCE_EXCLUDE_WORDS = [
    "sr", "sr.", "sde 2", "sde-2", "sde2", "sde 3", "sde-3", "sde3",
    "swe ii", "swe iii", "engineer ii", "engineer iii", "developer ii",
    "2 years", "2+ years", "2 yrs", "2+", "3 years", "3+ years", "3 yrs", "3+",
    "4 years", "4+ years", "4 yrs", "4+", "5 years", "5+ years", "5 yrs", "5+",
]

DISPLAY_NAMES = {
    "enterpret": "Enterpret",
    "greenlandinvestmentmanagement": "Greenland Investment Management",
    "sonicwall": "SonicWall",
    "karya": "Karya",
    "zinier": "Zinier",
    "bitgo": "BitGo",
    "razorpaysoftwareprivatelimited": "Razorpay",
    "rubrik": "Rubrik",
    "secfix": "Secfix",
    "certifyos": "CertifyOS",
    "sarvam": "Sarvam",
    "bolna": "Bolna AI",
    "aiprise": "AiPrise",
    "cred": "CRED",
    "meesho": "Meesho",
    "paytm": "Paytm",
    "nium": "Nium",
    "safe": "Safe",
}

TRAINING_KEYWORDS = [
    "training", "bootcamp", "rotational", "academy", "apprentice",
    "mentorship", "onboarding", "new grad", "fresher", "trainee",
    "graduate program", "intern", "internship"
]

MAHARASHTRA_LOCS = {"pune", "mumbai", "navi mumbai", "nashik", "nagpur", "maharashtra", "thane"}
INDIA_LOCS = {"india", "bengaluru", "bangalore", "hyderabad", "chennai", "delhi", "noida", "gurgaon", "gurugram"}


def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(seen), f, indent=2)


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                return {
                    "last_email_utc": data.get("last_email_utc"),
                    "pending_matches": data.get("pending_matches") or [],
                }
    return {"last_email_utc": None, "pending_matches": []}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def interval_labels(hours):
    if hours == 1:
        return "Past Hour", "past hour"
    return f"Past {hours} Hours", f"past {hours} hours"


def dedupe_matches(matches):
    seen_keys = set()
    unique = []
    for m in matches:
        key = (m.get("company", "").strip().lower(), m.get("title", "").strip().lower())
        if key not in seen_keys:
            seen_keys.add(key)
            unique.append(m)
    return unique


def sort_matches(matches):
    loc_rank = {
        "Maharashtra (In-Office/Hybrid)": 0,
        "Remote (Global/India)": 1,
        "India (Other)": 2,
    }
    return sorted(
        matches,
        key=lambda m: (
            0 if m.get("training") else 1,
            loc_rank.get(m.get("loc_tag", ""), 3),
            -len(m.get("skills") or []),
            m.get("company", "").lower(),
        ),
    )


def load_applied():
    if os.path.exists(APPLIED_FILE):
        with open(APPLIED_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return {
                "job_ids": {str(x).strip().lower() for x in data.get("job_ids", []) if x},
                "urls": {str(x).strip().split("?")[0].rstrip("/").lower() for x in data.get("urls", []) if x},
                "keys": {str(x).strip().lower() for x in data.get("keys", []) if x},
            }
    return {"job_ids": set(), "urls": set(), "keys": set()}


def is_applied(applied, job_id="", url="", company="", title=""):
    if job_id and str(job_id).strip().lower() in applied["job_ids"]:
        return True
    if url:
        norm_url = str(url).strip().split("?")[0].rstrip("/").lower()
        if norm_url in applied["urls"]:
            return True
    if company and title:
        key = f"{company.strip().lower()}|{title.strip().lower()}"
        if key in applied["keys"]:
            return True
    return False


def load_sources():
    if os.path.exists(SOURCES_FILE):
        with open(SOURCES_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def fetch_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "JobWatcher/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def post_json(url, payload, timeout=20):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "User-Agent": "JobWatcher/1.0",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


FOREIGN_REMOTE_EXCLUDE = (
    "us only", "usa only", "united states only", "uk only", "united kingdom only",
    "eu only", "europe only", "canada only", "latam only", "emea only",
    "must be located in the us", "must reside in the us", "north america only",
)


def location_priority(loc_str):
    loc_l = (loc_str or "").lower()
    if any(bad in loc_l for bad in FOREIGN_REMOTE_EXCLUDE):
        return None
    if any(has_word(loc_l, m) for m in MAHARASHTRA_LOCS):
        return "Maharashtra (In-Office/Hybrid)"
    if any(has_word(loc_l, i) for i in INDIA_LOCS):
        return "India (Other)"
    if has_word(loc_l, "remote"):
        return "Remote (Global/India)"
    return None


def has_word(text, kw):
    return re.search(r'(?<!\w)' + re.escape(kw) + r'(?!\w)', text) is not None


def evaluate_job(company, title, loc_str, extra_text=""):
    title_l = (title or "").lower()
    text = f"{title} {company} {extra_text}".lower()
    if any(bad in text for bad in NON_TECH_EXCLUDE):
        return None
    if any(has_word(title_l, bad) for bad in EXPERIENCE_EXCLUDE_WORDS):
        return None
    if has_word(title_l, "java"):
        return None

    loc_tag = location_priority(loc_str)
    if not loc_tag:
        return None

    matched_skills = [s for s in PROFILE_SKILLS if has_word(text, s)]
    has_training = any(has_word(text, k) for k in TRAINING_KEYWORDS)

    if any(has_word(title.lower(), t) for t in INDIA_ANALYST_TITLES):
        if loc_tag in ("Maharashtra (In-Office/Hybrid)", "India (Other)"):
            return loc_tag, matched_skills, has_training
        return None

    if not any(has_word(text, tk) for tk in TECH_ROLE_KEYWORDS):
        return None

    if len(matched_skills) >= 1 or has_training:
        return loc_tag, matched_skills, has_training
    return None


def send_email(matches, interval_hours=ALERT_INTERVAL_HOURS):
    gmail_user = os.environ.get("GMAIL_USER")
    gmail_pass = os.environ.get("GMAIL_APP_PASSWORD")
    to_email = (os.environ.get("NOTIFY_EMAIL") or "").strip() or (gmail_user or "").strip()

    if not gmail_user or not gmail_pass:
        print("GMAIL_USER or GMAIL_APP_PASSWORD not set. Printing matches instead:")
        for m in matches:
            print(f"- [{m['source']}] {m['company']} | {m['title']} | {m['loc_tag']} | {m['url']}")
        return False

    _, lower_label = interval_labels(interval_hours)
    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"[Job Alert] {len(matches)} New Tech Fresher/Grad Match(es)"
    msg["From"] = gmail_user
    msg["To"] = to_email

    rows_html = ""
    for m in matches:
        skills_str = ", ".join(m["skills"]) if m["skills"] else "Tech New Grad / Training"
        train_badge = "Yes" if m["training"] else "Check JD"
        rows_html += f"""
        <tr>
          <td style="padding:8px;border:1px solid #ddd;">{m['source']}</td>
          <td style="padding:8px;border:1px solid #ddd;"><b>{m['company']}</b></td>
          <td style="padding:8px;border:1px solid #ddd;">{m['title']}</td>
          <td style="padding:8px;border:1px solid #ddd;">{m['loc_tag']}</td>
          <td style="padding:8px;border:1px solid #ddd;">{skills_str}</td>
          <td style="padding:8px;border:1px solid #ddd;">{train_badge}</td>
          <td style="padding:8px;border:1px solid #ddd;"><a href="{m['url']}">Apply</a></td>
        </tr>
        """

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    html = f"""
    <html><body>
      <h3>New Tech Job Matches ({lower_label}, checked {now_str})</h3>
      <table style="border-collapse:collapse;width:100%;font-family:Arial,sans-serif;font-size:13px;">
        <tr style="background:#f4f4f4;">
          <th style="padding:8px;border:1px solid #ddd;text-align:left;">Source</th>
          <th style="padding:8px;border:1px solid #ddd;text-align:left;">Company</th>
          <th style="padding:8px;border:1px solid #ddd;text-align:left;">Role</th>
          <th style="padding:8px;border:1px solid #ddd;text-align:left;">Location</th>
          <th style="padding:8px;border:1px solid #ddd;text-align:left;">Matched Skills</th>
          <th style="padding:8px;border:1px solid #ddd;text-align:left;">Training</th>
          <th style="padding:8px;border:1px solid #ddd;text-align:left;">Link</th>
        </tr>
        {rows_html}
      </table>
    </body></html>
    """
    msg.attach(MIMEText(html, "html"))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(gmail_user, gmail_pass)
        server.sendmail(gmail_user, to_email, msg.as_string())
    print(f"Sent email alert for {len(matches)} job(s) to {to_email}.")
    return True


def scan_all(seen=None, applied=None):
    if seen is None:
        seen = set()
    if applied is None:
        applied = load_applied()
    matches = []
    source_counts = {}

    def try_add(source, seen_id, company, title, loc_str, url, extra_text="", raw_job_id=""):
        source_counts[source] = source_counts.get(source, 0) + 1
        if seen_id in seen:
            return
        display_company = DISPLAY_NAMES.get((company or "").strip().lower(), company or "Unknown")
        if is_applied(applied, job_id=raw_job_id, url=url, company=display_company, title=title):
            seen.add(seen_id)
            return
        res = evaluate_job(display_company, title, loc_str, extra_text)
        if res:
            loc_tag, skills, has_training = res
            matches.append({
                "source": source,
                "company": display_company,
                "title": title or "Unknown",
                "loc_tag": loc_tag,
                "skills": skills,
                "training": has_training,
                "url": url or "",
            })
        seen.add(seen_id)

    # 1. SimplifyJobs & 2027-tracker (same JSON schema)
    for src_name, url in [("SimplifyJobs", SIMPLIFY_URL), ("2027-tracker", TRACKER_2027_URL)]:
        try:
            listings = fetch_json(url)
            for job in listings:
                if not job.get("active", True) or not job.get("is_visible", True):
                    continue
                job_id = str(job.get("id") or f"{src_name}:{job.get('company_name')}:{job.get('title')}")
                loc_str = " ".join(job.get("locations", [])) if isinstance(job.get("locations"), list) else str(job.get("locations", ""))
                try_add(
                    src_name, job_id,
                    job.get("company_name", ""), job.get("title", ""),
                    loc_str, job.get("url", ""),
                    " ".join(job.get("terms", [])), raw_job_id=job.get("id", ""),
                )
        except Exception as e:
            print(f"Error fetching {src_name}: {e}")

    # 2. job-radar (India & Remote fresher/intern JSON)
    try:
        data = fetch_json(JOB_RADAR_URL)
        for job in data.get("jobs", []):
            raw_id = str(job.get("id", ""))
            extra = " ".join(job.get("skills", []) + job.get("why", [])) + " " + str(job.get("kind", ""))
            try_add(
                "job-radar", f"job-radar:{raw_id}",
                job.get("company", ""), job.get("title", ""),
                job.get("loc", ""), job.get("url", ""),
                extra, raw_job_id=raw_id,
            )
    except Exception as e:
        print(f"Error fetching job-radar: {e}")

    # 3. Direct ATS boards from career_sources.json
    sources = load_sources()

    # 3a. Greenhouse
    for slug in sources.get("greenhouse", []):
        try:
            data = fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
            for job in data.get("jobs", []):
                jid = str(job.get("id", ""))
                loc = (job.get("location") or {}).get("name", "")
                try_add(
                    "Greenhouse", f"gh:{slug}:{jid}",
                    slug, job.get("title", ""),
                    loc, job.get("absolute_url", ""),
                    raw_job_id=jid,
                )
        except Exception as e:
            print(f"Error fetching Greenhouse/{slug}: {e}")

    # 3b. Ashby
    for slug in sources.get("ashby", []):
        try:
            data = fetch_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
            for job in data.get("jobs", []):
                jid = str(job.get("id", ""))
                loc = job.get("location") or ""
                if job.get("isRemote"):
                    loc = f"{loc} Remote".strip()
                try_add(
                    "Ashby", f"ashby:{slug}:{jid}",
                    slug, job.get("title", ""),
                    loc, job.get("jobUrl", ""),
                    job.get("department", "") or "", raw_job_id=jid,
                )
        except Exception as e:
            print(f"Error fetching Ashby/{slug}: {e}")

    # 3c. Lever
    for slug in sources.get("lever", []):
        try:
            jobs = fetch_json(f"https://api.lever.co/v0/postings/{slug}?mode=json")
            if not isinstance(jobs, list):
                continue
            for job in jobs:
                jid = str(job.get("id", ""))
                cats = job.get("categories") or {}
                loc = cats.get("location", "")
                extra = " ".join(filter(None, [cats.get("team", ""), cats.get("commitment", "")]))
                try_add(
                    "Lever", f"lever:{slug}:{jid}",
                    slug, job.get("text", ""),
                    loc, job.get("hostedUrl", ""),
                    extra, raw_job_id=jid,
                )
        except Exception as e:
            print(f"Error fetching Lever/{slug}: {e}")

    # 3d. Workday CXS POST API
    for board in sources.get("workday", []):
        comp = board.get("company", "")
        endpoint = board.get("endpoint", "")
        base_url = board.get("base_url", "").rstrip("/")
        if not endpoint:
            continue
        try:
            payload = {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": "India"}
            data = post_json(endpoint, payload)
            for job in data.get("jobPostings", []):
                ext_path = job.get("externalPath", "")
                url = f"{base_url}{ext_path}" if ext_path.startswith("/") else ext_path
                bullet_fields = " ".join(job.get("bulletFields") or [])
                jid = ext_path.split("_")[-1] if "_" in ext_path else ext_path
                try_add(
                    "Workday", f"wd:{comp}:{jid}",
                    comp, job.get("title", ""),
                    job.get("locationsText", "") or "India", url,
                    bullet_fields, raw_job_id=jid,
                )
        except Exception as e:
            print(f"Error fetching Workday/{comp}: {e}")

    # 3e. SmartRecruiters
    for comp_id in sources.get("smartrecruiters", []):
        try:
            data = fetch_json(f"https://api.smartrecruiters.com/v1/companies/{comp_id}/postings?limit=50")
            for job in data.get("content", []):
                jid = str(job.get("id", ""))
                loc_obj = job.get("location") or {}
                loc_parts = [loc_obj.get("city", ""), loc_obj.get("region", ""), loc_obj.get("country", "")]
                if loc_obj.get("remote"):
                    loc_parts.append("Remote")
                loc = " ".join(p for p in loc_parts if p)
                comp_name = (job.get("company") or {}).get("name", comp_id)
                url = f"https://jobs.smartrecruiters.com/{comp_id}/{jid}"
                try_add(
                    "SmartRecruiters", f"sr:{comp_id}:{jid}",
                    comp_name, job.get("name", ""),
                    loc, url,
                    raw_job_id=jid,
                )
        except Exception as e:
            print(f"Error fetching SmartRecruiters/{comp_id}: {e}")

    if source_counts:
        summary = ", ".join(f"{k}: {v}" for k, v in sorted(source_counts.items()))
        print(f"Scanned jobs by source -> {summary}")
    return matches, seen


def send_empty_email(interval_hours=ALERT_INTERVAL_HOURS):
    title_label, lower_label = interval_labels(interval_hours)
    gmail_user = os.environ.get("GMAIL_USER")
    gmail_pass = os.environ.get("GMAIL_APP_PASSWORD")
    to_email = (os.environ.get("NOTIFY_EMAIL") or "").strip() or (gmail_user or "").strip()
    if not gmail_user or not gmail_pass:
        print(f"No new matching tech jobs found in the {lower_label}.")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"[Job Alert] No New Matching Jobs in {title_label}"
    msg["From"] = gmail_user
    msg["To"] = to_email
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    html = f"<p>No new matching tech jobs were posted in the {lower_label} (checked {now_str}).</p>"
    msg.attach(MIMEText(html, "html"))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(gmail_user, gmail_pass)
        server.sendmail(gmail_user, to_email, msg.as_string())
    print(f"Sent 'no new jobs ({lower_label})' email to {to_email}.")
    return True


def should_send_email(last_email_utc, now_utc, interval_hours=ALERT_INTERVAL_HOURS, force=FORCE_EMAIL):
    if force or not last_email_utc:
        return True
    try:
        last_dt = datetime.fromisoformat(last_email_utc)
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    # 10-minute grace so fixed-minute triggers (e.g., :01 every 2h) never drift or skip.
    cooldown_seconds = max(0, interval_hours * 3600 - 600)
    return (now_utc - last_dt).total_seconds() >= cooldown_seconds


def main():
    seen = load_seen()
    state = load_state()
    matches, seen = scan_all(seen)
    save_seen(seen)

    combined_matches = sort_matches(dedupe_matches(state["pending_matches"] + matches))
    now_utc = datetime.now(timezone.utc)

    if not should_send_email(state["last_email_utc"], now_utc):
        state["pending_matches"] = combined_matches
        save_state(state)
        print(
            f"Cooldown active ({ALERT_INTERVAL_HOURS}h window); skipped email "
            f"and buffered {len(combined_matches)} pending match(es)."
        )
        return

    sent = False
    if combined_matches:
        sent = send_email(combined_matches, ALERT_INTERVAL_HOURS)
    elif SEND_EMPTY_EMAIL:
        sent = send_empty_email(ALERT_INTERVAL_HOURS)
    else:
        print("No new matching tech jobs found; empty-run email disabled.")

    if sent or (not combined_matches and not SEND_EMPTY_EMAIL):
        state["last_email_utc"] = now_utc.isoformat()
        state["pending_matches"] = []
    else:
        state["pending_matches"] = combined_matches
    save_state(state)


if __name__ == "__main__":
    main()
