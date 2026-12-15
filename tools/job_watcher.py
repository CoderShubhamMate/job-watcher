import json
import os
import re
import smtplib
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime

SIMPLIFY_URL = "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json"
JOB_RADAR_URL = "https://raw.githubusercontent.com/4ditya-sharma/job-radar/main/README.md"
TRACKER_2027_URL = "https://raw.githubusercontent.com/SuryaHarikrishnan/2027-internship-tracker/master/README.md"
SEEN_FILE = os.path.join(os.path.dirname(__file__), "seen_jobs.json")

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

NON_TECH_EXCLUDE = [
    "annotator", "korean", "french", "spanish", "german", "product manager",
    "product operations", "sales", "marketing", "hr", "recruiter", "content",
    "writer", "voice", "customer support", "data entry", "ai trainer"
]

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


def fetch_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": "JobWatcher/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def location_priority(loc_str):
    loc_l = loc_str.lower()
    if any(m in loc_l for m in MAHARASHTRA_LOCS):
        return "Maharashtra (In-Office/Hybrid)"
    if "remote" in loc_l:
        return "Remote (Global/India)"
    if any(i in loc_l for i in INDIA_LOCS):
        return "India (Other)"
    return None


def has_word(text, kw):
    return re.search(r'(?<!\w)' + re.escape(kw) + r'(?!\w)', text) is not None


def evaluate_job(company, title, loc_str, extra_text=""):
    text = f"{title} {company} {extra_text}".lower()
    if any(bad in text for bad in NON_TECH_EXCLUDE):
        return None
    if not any(has_word(text, tk) for tk in TECH_ROLE_KEYWORDS):
        return None

    loc_tag = location_priority(loc_str)
    if not loc_tag:
        return None

    matched_skills = [s for s in PROFILE_SKILLS if has_word(text, s)]
    has_training = any(has_word(text, k) for k in TRAINING_KEYWORDS)

    if len(matched_skills) >= 1 or has_training:
        return loc_tag, matched_skills, has_training
    return None


def parse_markdown_table(md_text, source_name):
    jobs = []
    for line in md_text.splitlines():
        line = line.strip()
        if not line.startswith("|") or "---" in line:
            continue
        cols = [c.strip() for c in line.strip("|").split("|")]
        if len(cols) < 3:
            continue
        # Extract first markdown link if present
        url_match = re.search(r'\[.*?\]\((https?://[^\)]+)\)', line)
        if not url_match:
            continue
        url = url_match.group(1)
        clean_cols = [re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', c) for c in cols]
        company = clean_cols[0]
        title = clean_cols[1]
        loc = clean_cols[2] if len(clean_cols) > 2 else "India"
        if company.lower() in {"company", "organization", "name"}:
            continue
        jobs.append({
            "id": f"{source_name}:{company}:{title}:{url}",
            "company": company,
            "title": title,
            "loc": loc,
            "url": url,
            "source": source_name
        })
    return jobs


def send_email(matches):
    gmail_user = os.environ.get("GMAIL_USER")
    gmail_pass = os.environ.get("GMAIL_APP_PASSWORD")
    to_email = (os.environ.get("NOTIFY_EMAIL") or "").strip() or (gmail_user or "").strip()

    if not gmail_user or not gmail_pass:
        print("GMAIL_USER or GMAIL_APP_PASSWORD not set. Printing matches instead:")
        for m in matches:
            print(f"- [{m['source']}] {m['company']} | {m['title']} | {m['loc_tag']} | {m['url']}")
        return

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

    html = f"""
    <html><body>
      <h3>New Tech Job Matches (checked {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')})</h3>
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


def main():
    seen = load_seen()
    matches = []

    # 1. SimplifyJobs
    try:
        listings = json.loads(fetch_text(SIMPLIFY_URL))
        for job in listings:
            if not job.get("active", True) or not job.get("is_visible", True):
                continue
            job_id = str(job.get("id") or f"simplify:{job.get('company_name')}:{job.get('title')}")
            if job_id in seen:
                continue
            loc_str = " ".join(job.get("locations", [])) if isinstance(job.get("locations"), list) else str(job.get("locations", ""))
            res = evaluate_job(job.get("company_name", ""), job.get("title", ""), loc_str, " ".join(job.get("terms", [])))
            if res:
                loc_tag, skills, has_training = res
                matches.append({
                    "source": "SimplifyJobs",
                    "company": job.get("company_name", "Unknown"),
                    "title": job.get("title", "Unknown"),
                    "loc_tag": loc_tag,
                    "skills": skills,
                    "training": has_training,
                    "url": job.get("url", "")
                })
            seen.add(job_id)
    except Exception as e:
        print(f"Error fetching SimplifyJobs: {e}")

    # 2. India-focused repos
    for src_name, url in [("job-radar", JOB_RADAR_URL), ("2027-tracker", TRACKER_2027_URL)]:
        try:
            md_jobs = parse_markdown_table(fetch_text(url), src_name)
            for job in md_jobs:
                if job["id"] in seen:
                    continue
                res = evaluate_job(job["company"], job["title"], job["loc"])
                if res:
                    loc_tag, skills, has_training = res
                    matches.append({
                        "source": src_name,
                        "company": job["company"],
                        "title": job["title"],
                        "loc_tag": loc_tag,
                        "skills": skills,
                        "training": has_training,
                        "url": job["url"]
                    })
                seen.add(job["id"])
        except Exception as e:
            print(f"Error fetching {src_name}: {e}")

    save_seen(seen)
    if matches:
        send_email(matches)
    else:
        print("No new matching tech jobs found.")


if __name__ == "__main__":
    main()
