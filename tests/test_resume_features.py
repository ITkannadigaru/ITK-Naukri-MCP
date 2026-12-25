from email import policy
from email.parser import BytesParser
from io import BytesIO

import pytest
from docx import Document

from itk_naukri_mcp.db import Resume, make_session_factory
from itk_naukri_mcp.digest import build_digest, send_digest
from itk_naukri_mcp.documents import parse_resume
from itk_naukri_mcp.resume_intelligence import ResumeIntelligence, contains
from itk_naukri_mcp.service import CareerService


@pytest.fixture
def data(tmp_path):
    svc = CareerService(make_session_factory(f"sqlite:///{tmp_path / 'test.db'}"))
    profile = svc.create_profile(name="Candidate", role="Cloud Engineer", skills=["AWS", "Python", "Go"])
    doc = Document()
    doc.add_paragraph("Summary\nExperienced Python developer.\nExperience\nBuilt services with Django.")
    stream = BytesIO()
    doc.save(stream)
    resume = svc.import_resume(profile["id"], "master.docx", stream.getvalue())
    job = svc.add_job(profile["id"], title="Cloud Engineer", company="Example",
                      description="AWS and Terraform; Python required.",
                      required_skills=["AWS", "Terraform"], preferred_skills=["Python"])
    return svc, profile["id"], resume["id"], job["id"]


def test_keyword_analysis_and_version_lifecycle(data):
    svc, pid, rid, job_id = data
    i = ResumeIntelligence(svc)
    master = svc.get_resume(pid, rid)["text"]
    original = i.active(pid)
    assert original["kind"] == "master"
    report = i.keywords(pid, rid)
    assert report["missing_candidate_confirmed_skills"] == ["AWS"]
    assert report["skills_to_consider_learning"] == ["Terraform"]
    assert report["keyword_trends"] == [
        {"keyword": "AWS", "job_count": 1},
        {"keyword": "Python", "job_count": 1},
        {"keyword": "Terraform", "job_count": 1},
    ]
    assert not contains("Django", "Go")
    assert contains("C++ and C#", "C++")
    result = i.generate(pid, rid)
    draft = result["version"]
    assert result["created"] and draft["version"] == 2
    assert "AWS" in draft["text"] and "Terraform" not in draft["text"]
    assert svc.get_resume(pid, rid)["text"] == master
    assert i.active(pid)["id"] == original["id"]
    assert not i.generate(pid, rid)["created"]
    assert "AWS" in i.compare(pid, original["id"], draft["id"])["diff"]
    i.activate(pid, draft["id"])
    assert i.active(pid)["id"] == draft["id"]
    i.activate(pid, original["id"])
    assert i.active(pid)["text"] == master
    tailored = i.generate(pid, rid, job_id)
    assert tailored["version"]["kind"] == "job_specific"
    assert tailored["version"]["job_id"] == job_id
    assert [v["version"] for v in i.history(pid, rid)] == [1, 2, 3]
    export = svc.export_profile(pid)
    assert len(export["resume_versions"][rid]) == 3
    assert export["active_resume"]["id"] == original["id"]
    score = i.readiness(pid, rid)
    assert 0 <= score["score"] <= 100
    assert len(score["components"]) == 8
    assert score["method"].startswith("Equal-weight")


def test_keyword_trends_count_each_job_once_in_unstructured_descriptions(data):
    svc, pid, rid, _ = data
    svc.add_job(pid, title="DevOps Engineer", description="Terraform, Kubernetes and Terraform.")
    report = ResumeIntelligence(svc).keywords(pid, rid)
    counts = {x["keyword"]: x["job_count"] for x in report["keyword_trends"]}
    assert counts["Terraform"] == 2
    assert counts["Kubernetes"] == 1
    assert "Kubernetes" in report["skills_to_consider_learning"]


def test_trend_order_changes_do_not_create_redundant_resume(data):
    svc, _, _, _ = data
    pid = svc.create_profile(name="Another candidate", skills=["AWS", "Python"])["id"]
    doc = Document()
    doc.add_paragraph("A factual master resume without the candidate's listed skills.")
    stream = BytesIO()
    doc.save(stream)
    rid = svc.import_resume(pid, "master.docx", stream.getvalue())["id"]
    svc.add_job(pid, title="Engineer", required_skills=["AWS", "Python"])
    i = ResumeIntelligence(svc)
    assert i.generate(pid, rid)["created"]
    svc.add_job(pid, title="Python role", required_skills=["Python"])
    assert not i.generate(pid, rid)["created"]


def test_versions_are_isolated_and_legacy_resumes_are_upgraded(data):
    svc, pid, rid, jid = data
    other = svc.create_profile(name="Other")
    with svc.factory.begin() as s:
        legacy = Resume(profile_id=other["id"], name="old.pdf", text="Original legacy text")
        s.add(legacy)
        s.flush()
        legacy_id = legacy.id
    i = ResumeIntelligence(svc)
    other_master = i.active(other["id"])
    assert other_master["text"] == "Original legacy text"
    assert len(i.history(other["id"], legacy_id)) == 1
    draft = i.generate(pid, rid)["version"]
    for action in [
        lambda: i.history(other["id"], rid),
        lambda: i.activate(other["id"], draft["id"]),
        lambda: i.compare(other["id"], other_master["id"], draft["id"]),
        lambda: i.generate(other["id"], legacy_id, jid),
        lambda: i.readiness(other["id"], legacy_id, draft["id"]),
    ]:
        with pytest.raises(ValueError):
            action()
    svc.delete_profile(pid)
    assert i.active(other["id"])["id"] == other_master["id"]


def test_digest_contains_active_documents_and_opt_in_draft(data):
    svc, pid, rid, _ = data
    i = ResumeIntelligence(svc)
    original = i.active(pid)
    msg = build_digest(svc, pid, "sender@example.com", "candidate@example.com", auto_draft=True)
    assert i.active(pid)["id"] == original["id"]
    assert len(i.history(pid, rid)) == 2
    again = build_digest(svc, pid, "sender@example.com", "candidate@example.com", auto_draft=True)
    assert len(i.history(pid, rid)) == 2
    parsed = BytesParser(policy=policy.default).parsebytes(again.as_bytes())
    body = parsed.get_body(preferencelist=("plain",)).get_content()
    assert "Terraform" in body and "Cloud Engineer" in body and "Readiness:" in body
    attachments = {part.get_filename(): part.get_payload(decode=True) for part in parsed.iter_attachments()}
    assert set(attachments) == {"active-resume.pdf", "active-resume.docx"}
    assert "Django" in parse_resume("active.docx", attachments["active-resume.docx"])
    assert "AWS" not in parse_resume("active.docx", attachments["active-resume.docx"])
    assert "Python" in parse_resume("active.pdf", attachments["active-resume.pdf"])
    draft = i.history(pid, rid)[1]
    i.activate(pid, draft["id"])
    approved = build_digest(svc, pid, "sender@example.com", "candidate@example.com")
    approved_docx = next(part for part in approved.iter_attachments() if part.get_filename().endswith(".docx"))
    assert "AWS" in parse_resume("approved.docx", approved_docx.get_payload(decode=True))
    with pytest.raises(ValueError):
        build_digest(svc, pid, "sender@example.com", "victim@example.com\nBcc: extra@example.com")


def test_smtp_tls_and_errors(data, monkeypatch):
    svc, pid, _, _ = data
    msg = build_digest(svc, pid, "sender@example.com", "candidate@example.com")
    calls = []

    class FakeSMTP:
        def __init__(self, host, port, context, timeout):
            calls.append((host, port, bool(context), timeout))

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def login(self, username, password):
            calls.append(("login", username, password))

        def send_message(self, message):
            calls.append(("send", message["To"]))
            return {}

    monkeypatch.setattr("itk_naukri_mcp.digest.smtplib.SMTP_SSL", FakeSMTP)
    send_digest(msg, "smtp.example.com", 465, "user", "password")
    assert calls[-1] == ("send", "candidate@example.com")
    with pytest.raises(ValueError):
        send_digest(msg, "", 465, "user", "password")
