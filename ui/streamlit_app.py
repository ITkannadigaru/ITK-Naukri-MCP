"""Local dashboard; run only on a trusted machine and network."""
import json

import streamlit as st

from itk_naukri_mcp.db import make_session_factory
from itk_naukri_mcp.documents import to_docx, to_pdf
from itk_naukri_mcp.digest import build_digest
from itk_naukri_mcp.resume_intelligence import ResumeIntelligence
from itk_naukri_mcp.service import CareerService, STATUSES

st.set_page_config(page_title="ITKannadigaru Naukri MCP", page_icon="💼", layout="wide")


@st.cache_resource
def get_service():
    return CareerService(make_session_factory())


svc = get_service()
intelligence = ResumeIntelligence(svc)
st.title("ITKannadigaru Naukri MCP")
st.caption("Your AI Career Assistant. Find Better Jobs. Apply Smarter.")
st.info("Local-first preview: import jobs yourself. No platform login, live search, or automatic submission is provided.")
profiles = svc.list_profiles()
choices = {f"{p['name']} · {p['role']} · {p['id'][:8]}": p["id"] for p in profiles}
selection = st.sidebar.selectbox("Candidate profile", ["Select a profile"] + list(choices))
profile_id = choices.get(selection)
section = st.sidebar.radio("Workspace", [
    "Overview", "Candidate Profiles", "Connected Accounts", "Resume Studio", "Job Search",
    "Recommended Jobs", "Application Assistant", "Application Tracker", "Daily Digest", "Security and Privacy",
])


def csv_list(value):
    return [x.strip() for x in value.split(",") if x.strip()]


def show_error(exc):
    st.error(str(exc))


if section == "Candidate Profiles":
    st.subheader("Create a candidate")
    with st.form("create-profile"):
        name = st.text_input("Name")
        role = st.text_input("Primary role")
        exp = st.number_input("Years of experience", min_value=0.0, max_value=80.0, step=0.5)
        skills = st.text_input("Skills, comma separated")
        locations = st.text_input("Preferred locations, comma separated")
        salary = st.number_input("Minimum salary (0 = not specified)", min_value=0.0)
        if st.form_submit_button("Create profile"):
            try:
                svc.create_profile(name=name, role=role, experience_years=exp, skills=csv_list(skills),
                                   locations=csv_list(locations), salary_min=salary or None)
                st.rerun()
            except ValueError as exc:
                show_error(exc)
    if profile_id:
        p = svc.get_profile(profile_id)
        st.subheader("Edit selected candidate")
        with st.form("edit-profile"):
            name = st.text_input("Name", p["name"])
            role = st.text_input("Role", p["role"])
            exp = st.number_input("Experience in years", min_value=0.0, max_value=80.0, value=p["experience_years"])
            skills = st.text_input("Skills", ", ".join(p["skills"]))
            locations = st.text_input("Locations", ", ".join(p["locations"]))
            salary = st.number_input("Minimum salary", min_value=0.0, value=float(p["salary_min"] or 0))
            if st.form_submit_button("Save changes"):
                try:
                    svc.update_profile(profile_id, {"name": name, "role": role, "experience_years": exp,
                                                   "skills": csv_list(skills), "locations": csv_list(locations),
                                                   "salary_min": salary or None})
                    st.rerun()
                except ValueError as exc:
                    show_error(exc)
        if st.button("Set as active for MCP"):
            svc.switch_profile(profile_id)
            st.success("Active profile updated.")
        confirm = st.checkbox("I understand deletion permanently removes this profile and its records.")
        if st.button("Delete profile", disabled=not confirm):
            svc.delete_profile(profile_id)
            st.rerun()
elif not profile_id:
    st.write("Create a profile under **Candidate Profiles**, then select it in the sidebar.")
elif section == "Overview":
    p = svc.get_profile(profile_id)
    a, b, c = st.columns(3)
    a.metric("Saved jobs", len(svc.list_jobs(profile_id)))
    b.metric("Resumes", len(svc.list_resumes(profile_id)))
    c.metric("Applications", len(svc.list_applications(profile_id)))
    st.json(p)
elif section == "Connected Accounts":
    st.warning("These are labels only. No account is connected and no credentials are stored.")
    with st.form("account"):
        platform = st.text_input("Platform", "Naukri")
        label = st.text_input("Account label (do not enter passwords or tokens)")
        if st.form_submit_button("Add label"):
            try:
                svc.add_account(profile_id, platform, label)
                st.rerun()
            except ValueError as exc:
                show_error(exc)
    for account in svc.list_accounts(profile_id):
        st.write(f"{account['platform']} — {account['label']} — {account['status']}")
        if st.button("Remove", key=account["id"]):
            svc.remove_account(profile_id, account["id"])
            st.rerun()
elif section == "Resume Studio":
    upload = st.file_uploader("Upload PDF or DOCX (maximum 5 MiB)", type=["pdf", "docx"])
    if upload and st.button("Import resume"):
        try:
            svc.import_resume(profile_id, upload.name, upload.getvalue())
            st.rerun()
        except Exception as exc:
            show_error(exc)
    resumes = svc.list_resumes(profile_id)
    if resumes:
        options = {f"{r['name']} · {r['id'][:8]}": r["id"] for r in resumes}
        rid = options[st.selectbox("Resume", list(options))]
        text = svc.get_resume(profile_id, rid)["text"]
        st.text_area("Original master text (check for parsing errors)", text, height=200, disabled=True)
        st.caption("Drafts add only relevant self-reported skills. Review every claim; no rewriting is automated.")
        if st.button("Generate optimized draft"):
            st.json(intelligence.generate(profile_id, rid))
        jobs = svc.list_jobs(profile_id)
        if jobs:
            job_options = {f"{j['title']} · {j['company']} · {j['id'][:8]}": j["id"] for j in jobs}
            target = job_options[st.selectbox("Job for tailored draft", list(job_options))]
            if st.button("Generate job-specific draft"):
                st.json(intelligence.generate(profile_id, rid, target))
        history = intelligence.history(profile_id, rid)
        active = intelligence.active(profile_id)
        st.caption(f"Active resume: version {active['version']} · {active['resume_id'][:8]}")
        version_options = {f"Version {v['version']} · {v['kind']} · {v['id'][:8]}": v for v in history}
        selected = version_options[st.selectbox("Version to review", list(version_options))]
        st.text_area("Version text", selected["text"], height=200, disabled=True)
        st.json({k: selected[k] for k in ("created_at", "changes", "keywords", "reason")})
        st.json(intelligence.readiness(profile_id, rid, selected["id"]))
        with st.expander("Keyword intelligence"):
            st.json(intelligence.keywords(profile_id, rid))
        if len(history) > 1:
            other = version_options[st.selectbox("Compare against", list(version_options))]
            st.code(intelligence.compare(profile_id, other["id"], selected["id"])["diff"] or "No differences")
        approve = st.checkbox("I reviewed this version and want it to become active.")
        if st.button("Activate selected version", disabled=not approve):
            intelligence.activate(profile_id, selected["id"])
            st.rerun()
        st.download_button("Download DOCX", to_docx(selected["text"]), file_name="resume.docx")
        st.download_button("Download PDF", to_pdf(selected["text"]), file_name="resume.pdf")
elif section == "Job Search":
    st.caption("Add jobs from permitted exports, links, or descriptions. No website is queried.")
    with st.form("add-job"):
        title = st.text_input("Job title")
        company = st.text_input("Company")
        location = st.text_input("Location")
        url = st.text_input("Job URL")
        description = st.text_area("Job description (untrusted)")
        skills = st.text_input("Required skills, comma separated")
        preferred = st.text_input("Preferred skills, comma separated")
        source = st.text_input("Source", "manual")
        if st.form_submit_button("Save job"):
            try:
                svc.add_job(profile_id, title=title, company=company, location=location, url=url,
                            source=source, description=description, required_skills=csv_list(skills),
                            preferred_skills=csv_list(preferred))
                st.rerun()
            except ValueError as exc:
                show_error(exc)
    query = st.text_input("Filter saved jobs by title")
    st.dataframe(svc.list_jobs(profile_id, title=query), hide_index=True)
elif section == "Recommended Jobs":
    for job in svc.list_jobs(profile_id):
        result = svc.match(profile_id, job["id"])
        with st.expander(f"{job['title']} — {job['company']} · {result['score'] if result['score'] is not None else 'N/A'}"):
            st.json(result)
elif section == "Application Assistant":
    jobs = svc.list_jobs(profile_id)
    resumes = svc.list_resumes(profile_id)
    if jobs:
        job_options = {f"{j['title']} · {j['company']} · {j['id'][:8]}": j["id"] for j in jobs}
        job_id = job_options[st.selectbox("Job", list(job_options))]
        resume_options = {"No resume selected": None} | {f"{r['name']} · {r['id'][:8]}": r["id"] for r in resumes}
        resume_id = resume_options[st.selectbox("Resume", list(resume_options))]
        st.json(svc.match(profile_id, job_id))
        st.warning("Preparing creates a local record only. Apply manually after reviewing the platform's requirements.")
        if st.button("Prepare application"):
            try:
                st.json(svc.prepare_application(profile_id, job_id, resume_id))
            except ValueError as exc:
                show_error(exc)
    else:
        st.write("Save a job first.")
elif section == "Application Tracker":
    apps = svc.list_applications(profile_id)
    st.dataframe(apps, hide_index=True)
    if apps:
        options = {f"{a['id'][:8]} · {a['status']}": a["id"] for a in apps}
        aid = options[st.selectbox("Application", list(options))]
        with st.expander("Review full application"):
            st.json(svc.review_application(profile_id, aid))
        with st.expander("Status history"):
            st.json(svc.application_history(profile_id, aid))
        with st.form("application-update"):
            status = st.selectbox("User-reported status", STATUSES)
            notes = st.text_area("Notes")
            confirmation = st.text_input("Confirmation evidence/reference (required for Application Confirmed)")
            if st.form_submit_button("Update"):
                try:
                    svc.update_application(profile_id, aid, status, notes, confirmation)
                    st.rerun()
                except ValueError as exc:
                    show_error(exc)
elif section == "Daily Digest":
    st.caption("Prepare an email file for review. It contains sensitive resume attachments and is not sent automatically.")
    if svc.list_resumes(profile_id):
        sender = st.text_input("From email address")
        recipient = st.text_input("Recipient email address")
        if st.button("Prepare email for download"):
            st.session_state.pop(f"digest_{profile_id}", None)
            try:
                message = build_digest(svc, profile_id, sender, recipient)
                st.session_state[f"digest_{profile_id}"] = message.as_bytes()
            except ValueError as exc:
                show_error(exc)
        if f"digest_{profile_id}" in st.session_state:
            st.download_button("Download email (.eml)", st.session_state[f"digest_{profile_id}"],
                               file_name="itk-daily-digest.eml", mime="message/rfc822")
    else:
        st.write("Import a resume first.")
elif section == "Security and Privacy":
    st.warning("Only run on a trusted local machine. This preview has no login or multi-user authorization; "
               "all local MCP clients can access all profiles. The database is not encrypted.")
    export = svc.export_profile(profile_id)
    st.download_button("Export profile data as JSON", json.dumps(export, indent=2), file_name="itk-profile.json",
                       mime="application/json")
