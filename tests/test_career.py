import asyncio
import base64
import os
import sys
from io import BytesIO

import pytest
from docx import Document
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from itk_naukri_mcp.db import make_session_factory
from itk_naukri_mcp.documents import parse_resume, to_docx, to_pdf
from itk_naukri_mcp.service import CareerService


@pytest.fixture
def svc(tmp_path):
    return CareerService(make_session_factory(f"sqlite:///{tmp_path / 'test.db'}"))


def docx_bytes(text="Python Engineer"):
    d = Document()
    d.add_paragraph(text)
    out = BytesIO()
    d.save(out)
    return out.getvalue()


def test_profiles_and_isolation(svc):
    a = svc.create_profile(name="A", skills=["Python"])
    b = svc.create_profile(name="B", skills=["AWS"])
    r = svc.import_resume(a["id"], "resume.docx", docx_bytes())
    j = svc.add_job(a["id"], title="Engineer")
    with pytest.raises(ValueError):
        svc.get_resume(b["id"], r["id"])
    with pytest.raises(ValueError):
        svc.prepare_application(b["id"], j["id"], r["id"])
    assert svc.list_jobs(b["id"]) == []
    assert svc.list_resumes(b["id"]) == []
    svc.switch_profile(a["id"])
    svc.delete_profile(a["id"])
    assert svc.active_profile()["active_profile_id"] is None
    assert svc.get_profile(b["id"])["skills"] == ["AWS"]


def test_resume_validation_and_exports():
    original = "Python Engineer\nAWS and Kubernetes"
    assert "Python Engineer" in parse_resume("cv.docx", docx_bytes(original))
    assert "Python Engineer" in parse_resume("export.docx", to_docx(original))
    assert "Python Engineer" in parse_resume("export.pdf", to_pdf(original))
    with pytest.raises(ValueError):
        parse_resume("cv.txt", b"test")
    with pytest.raises(ValueError):
        parse_resume("cv.docx", b"x" * (5 * 1024 * 1024 + 1))


def test_job_dedup_filter_match_and_applications(svc):
    p = svc.create_profile(name="A", skills=["AWS", "Python"], locations=["Bengaluru"], experience_years=5)
    pid = p["id"]
    j = svc.add_job(pid, title="Cloud Engineer", location="Bengaluru", url="https://example.com/job/1?utm_source=x",
                    required_skills=["AWS", "Terraform"], experience_min=4)
    with pytest.raises(ValueError, match="already saved"):
        svc.add_job(pid, title="Cloud", url="https://example.com/job/1")
    assert len(svc.list_jobs(pid, title="cloud", skills=["AWS"])) == 1
    assert svc.list_jobs(pid, skills=["Kubernetes"]) == []
    result = svc.match(pid, j["id"])
    assert result["score"] == 65
    assert result["missing_required_skills"] == ["Terraform"]
    a = svc.prepare_application(pid, j["id"])
    assert a["application"]["status"] == "Ready to Apply"
    with pytest.raises(ValueError, match="already exists"):
        svc.prepare_application(pid, j["id"])
    with pytest.raises(ValueError, match="confirmation"):
        svc.update_application(pid, a["application"]["id"], "Application Confirmed")
    updated = svc.update_application(pid, a["application"]["id"], "Application Confirmed", confirmation="User saw receipt")
    assert updated["confirmation"] == "User saw receipt"
    assert [e["status"] for e in svc.application_history(pid, a["application"]["id"])] == [
        "Ready to Apply", "Application Confirmed"]
    assert svc.export_profile(pid)["jobs"][0]["id"] == j["id"]
    assert svc.review_application(pid, a["application"]["id"])["job"]["id"] == j["id"]


def test_accounts_are_manual_and_scoped(svc):
    a = svc.create_profile(name="A")
    b = svc.create_profile(name="B")
    account = svc.add_account(a["id"], "Naukri", "Personal")
    assert "not connected" in account["status"]
    assert svc.list_accounts(b["id"]) == []
    with pytest.raises(ValueError):
        svc.remove_account(b["id"], account["id"])


def test_real_mcp_stdio(tmp_path):
    async def run():
        env = os.environ.copy()
        env["ITK_DATA_DIR"] = str(tmp_path)
        params = StdioServerParameters(command=sys.executable, args=["-m", "itk_naukri_mcp.server"], env=env)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                tools = await client.list_tools()
                assert "create_candidate_profile" in [t.name for t in tools.tools]
                result = await client.call_tool("create_candidate_profile", {"name": "MCP user", "skills": ["AWS"]})
                assert not result.isError
                assert result.structuredContent["name"] == "MCP user"
                pid = result.structuredContent["id"]
                job = await client.call_tool("save_job", {"profile_id": pid, "title": "Engineer", "required_skills": ["AWS"]})
                assert not job.isError
                resume = await client.call_tool("import_candidate_resume", {
                    "profile_id": pid, "filename": "cv.docx",
                    "content_base64": base64.b64encode(docx_bytes()).decode()})
                assert not resume.isError
                rid = resume.structuredContent["id"]
                draft = await client.call_tool("generate_optimized_resume", {"profile_id": pid, "resume_id": rid})
                assert draft.structuredContent["created"]
                vid = draft.structuredContent["version"]["id"]
                denied = await client.call_tool("approve_active_resume", {"profile_id": pid, "version_id": vid})
                assert denied.isError
                approved = await client.call_tool("approve_active_resume",
                                                  {"profile_id": pid, "version_id": vid, "confirmed": True})
                assert not approved.isError
                active = await client.call_tool("get_active_resume", {"profile_id": pid})
                assert active.structuredContent["id"] == vid
                app = await client.call_tool("prepare_job_application",
                                             {"profile_id": pid, "job_id": job.structuredContent["id"]})
                assert not app.isError
                aid = app.structuredContent["application"]["id"]
                submission = await client.call_tool("submit_job_application", {"profile_id": pid, "application_id": aid})
                assert submission.structuredContent["submitted"] is False
                invalid = await client.call_tool("create_candidate_profile", {"name": "", "experience_years": -1})
                assert invalid.isError
                resources = await client.list_resources()
                assert str(resources.resources[0].uri) == "itk://profiles"
                prompts = await client.list_prompts()
                assert prompts.prompts[0].name == "job_search_workflow"
    asyncio.run(run())


def test_dashboard_creates_profile(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("ITK_DATA_DIR", str(tmp_path))
    app = AppTest.from_file("../ui/streamlit_app.py").run()
    assert not app.exception
    app.sidebar.radio[0].set_value("Candidate Profiles").run()
    app.text_input[0].set_value("Dashboard candidate")
    app.text_input[1].set_value("Cloud Engineer")
    app.button[0].click().run()
    assert not app.exception
    assert any("Dashboard candidate" in item for item in app.sidebar.selectbox[0].options)
