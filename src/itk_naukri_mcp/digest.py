"""Opt-in daily digest composition and SMTP delivery."""
from __future__ import annotations

import argparse
import os
import smtplib
import ssl
from email.headerregistry import Address
from email.message import EmailMessage

from .db import make_session_factory
from .documents import to_docx, to_pdf
from .resume_intelligence import ResumeIntelligence
from .service import CareerService


def _address(value):
    try:
        address = Address(addr_spec=value)
    except (ValueError, TypeError) as exc:
        raise ValueError("Provide a single valid email address.") from exc
    if not address.username or not address.domain:
        raise ValueError("Provide a single valid email address.")
    return str(address)


def build_digest(career, profile_id, sender, recipient, auto_draft=False):
    """Build, but do not send, one profile's digest. Draft creation is explicitly opt-in."""
    sender, recipient = _address(sender), _address(recipient)
    profile = career.get_profile(profile_id)
    intelligence = ResumeIntelligence(career)
    active = intelligence.active(profile_id)
    draft = intelligence.generate(profile_id, active["resume_id"]) if auto_draft else None
    keywords = intelligence.keywords(profile_id, active["resume_id"])
    readiness = intelligence.readiness(profile_id, active["resume_id"], active["id"])
    jobs = career.list_jobs(profile_id)
    scored = [(job, career.match(profile_id, job["id"])) for job in jobs]
    scored.sort(key=lambda pair: (pair[1]["score"] is not None, pair[1]["score"] or 0), reverse=True)

    def joined(items):
        return ", ".join(items) if items else "None identified"

    lines = [
        f"Hello {profile['name']},",
        "",
        "Your ITKannadigaru career digest (based only on your locally saved jobs).",
        f"Active resume: version {active['version']} ({active['kind']})",
        f"Readiness: {readiness['score']}/100 (heuristic; not an ATS guarantee)",
        f"Active version changes: {joined(active['changes'])}",
        f"Candidate-provided profile or resume keywords: {joined(keywords['naukri_keywords'])}",
        f"Recommended job titles: {joined([x['title'] for x in keywords['recommended_job_titles'][:10]])}",
        f"Skills to consider learning: {joined(keywords['skills_to_consider_learning'])}",
        "",
        "Saved matching opportunities (not a live search):",
    ]
    for job, match in scored[:10]:
        score = f"{match['score']}%" if match["score"] is not None else "not scored"
        lines.append(f"- {job['title']} | {job['company']} | {score} | {job['url']}")
    if not scored:
        lines.append("- No saved jobs.")
    if draft:
        lines.extend(["", "Automatic draft: " + ("created; review and approve before activation."
                                                  if draft["created"] else draft["reason"])])
    lines.extend(["", "Review all information before use. No Naukri profile or application was modified."])
    msg = EmailMessage()
    msg["From"], msg["To"] = sender, recipient
    msg["Subject"] = "ITKannadigaru daily career digest"
    msg.set_content("\n".join(lines))
    msg.add_attachment(to_pdf(active["text"]), maintype="application", subtype="pdf", filename="active-resume.pdf")
    msg.add_attachment(to_docx(active["text"]),
                       maintype="application",
                       subtype="vnd.openxmlformats-officedocument.wordprocessingml.document",
                       filename="active-resume.docx")
    return msg


def send_digest(message, host, port, username, password):
    """Send only via TLS, raising on delivery errors; SMTP acceptance is not final delivery."""
    if not host or not username or not password or not 1 <= port <= 65535:
        raise ValueError("SMTP host, port, username and password are required.")
    with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=30) as smtp:
        smtp.login(username, password)
        refused = smtp.send_message(message)
        if refused:
            raise RuntimeError("SMTP server rejected a recipient.")


def main():
    parser = argparse.ArgumentParser(description="Send one opt-in ITKannadigaru digest over TLS.")
    parser.add_argument("--profile-id", required=True)
    parser.add_argument("--recipient", required=True)
    parser.add_argument("--auto-draft", action="store_true", help="Create a draft if meaningful changes are found; never activate it.")
    args = parser.parse_args()
    host = os.environ.get("ITK_SMTP_HOST", "")
    port = int(os.environ.get("ITK_SMTP_PORT", "465"))
    sender = os.environ.get("ITK_SMTP_FROM", "")
    username = os.environ.get("ITK_SMTP_USERNAME", "")
    password = os.environ.get("ITK_SMTP_PASSWORD", "")
    if not host or not sender or not username or not password or not 1 <= port <= 65535:
        raise SystemExit("Set ITK_SMTP_HOST, ITK_SMTP_FROM, ITK_SMTP_USERNAME, ITK_SMTP_PASSWORD and a valid port.")
    career = CareerService(make_session_factory())
    message = build_digest(career, args.profile_id, sender, args.recipient, args.auto_draft)
    send_digest(message, host, port, username, password)
    print("SMTP server accepted the digest; final delivery is not guaranteed.")


if __name__ == "__main__":
    main()
