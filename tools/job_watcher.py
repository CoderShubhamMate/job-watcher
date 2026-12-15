import json
import os
import smtplib
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime

LISTINGS_URL = "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json"
SEEN_FILE = os.path.join(os.path.dirname(__file__), "seen_jobs.json")

# Profile skills from Master_Data
PROFILE_SKILLS = {
    "python", "java", "sql", "javascript", "typescript", "c++", "php",
    "rest api", "rest apis", "fastapi", "node.js", "nodejs", "express",
    "spring boot", "postgresql", "mysql", "oracle", "pandas", "numpy",
    "git", "postman", "pytest", "docker", "aws", "rag", "nlp", "machine learning"
}

TRAINING_KEYWORDS = {
    "training", "bootcamp", "rotational", "academy", "apprentice",
    "mentorship", "onboarding", "new grad", "fresher", "trainee",
    "graduate program", "intern", "internship"
}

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


def fetch_listings():
    req = urllib.request.Request(LISTINGS_URL, headers={"User-Agent": "JobWatcher/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def location_priority(locations):
    loc_str = " ".join(locations).lower() if isinstance(locations, list) else str(locations).lower()
    if any(m in loc_str for m in MAHARASHTRA_LOCS):
        return "Maharashtra (In-Office/Hybrid)"
    if "remote" in loc_str:
        return "Remote (Global/India)"
    if any(i in loc_str for i in INDIA_LOCS):
        return "India (Other)"
    return None


def score_job(job):
    title = str(job.get("title", "")).lower()
    company = str(job.get("company_name", "")).lower()
    terms = " ".join(job.get("terms", [])).lower() if isinstance(job.get("terms"), list) else ""
    text = f"{title} {company} {terms}"

    matched_skills = [s for s in PROFILE_SKILLS if s in text]
    has_training = any(k in text for k in TRAINING_KEYWORDS)
    return matched_skills, has_training


def send_email(matches):
    gmail_user = os.environ.get("GMAIL_USER")
    gmail_pass = os.environ.get("GMAIL_APP_PASSWORD")
    to_email = os.environ.get("NOTIFY_EMAIL") or gmail_user

    if not gmail_user or not gmail_pass:
        print("GMAIL_USER or GMAIL_APP_PASSWORD not set. Printing matches instead:")
        for m in matches:
            print(f"- {m['company']} | {m['title']} | {m['loc_tag']} | {m['url']}")
        return

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"[Job Alert] {len(matches)} New Grad / Fresher Match(es) Found"
    msg["From"] = gmail_user
    msg["To"] = to_email

    rows_html = ""
    for m in matches:
        skills_str = ", ".join(m["skills"]) if m["skills"] else "General New Grad / Training"
        train_badge = "Yes" if m["training"] else "Check JD"
        rows_html += f"""
        <tr>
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
      <h3>New Matching Jobs from SimplifyJobs (checked {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')})</h3>
      <table style="border-collapse:collapse;width:100%;font-family:Arial,sans-serif;font-size:13px;">
        <tr style="background:#f4f4f4;">
          <th style="padding:8px;border:1px solid #ddd;text-align:left;">Company</th>
          <th style="padding:8px;border:1px solid #ddd;text-align:left;">Role</th>
          <th style="padding:8px;border:1px solid #ddd;text-align:left;">Location</th>
          <th style="padding:8px;border:1px solid #ddd;text-align:left;">Matched Skills</th>
          <th style="padding:8px;border:1px solid #ddd;text-align:left;">Training/Program</th>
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
    listings = fetch_listings()
    matches = []

    for job in listings:
        if not job.get("active", True) or not job.get("is_visible", True):
            continue
        job_id = str(job.get("id") or f"{job.get('company_name')}_{job.get('title')}_{job.get('url')}")
        if job_id in seen:
            continue

        loc_tag = location_priority(job.get("locations", []))
        if not loc_tag:
            continue

        skills, has_training = score_job(job)
        # Match if it has training/program indicator OR at least 1 core profile skill
        if has_training or len(skills) >= 1:
            matches.append({
                "id": job_id,
                "company": job.get("company_name", "Unknown"),
                "title": job.get("title", "Unknown"),
                "loc_tag": loc_tag,
                "skills": skills,
                "training": has_training,
                "url": job.get("url", "")
            })
        seen.add(job_id)

    save_seen(seen)
    if matches:
        send_email(matches)
    else:
        print("No new matching jobs found.")


if __name__ == "__main__":
    main()
