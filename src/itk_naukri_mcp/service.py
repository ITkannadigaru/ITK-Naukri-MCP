"""Business operations shared by the dashboard and MCP transport."""
from __future__ import annotations

import json
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .db import Account, ActiveResume, Application, ApplicationEvent, Job, Profile, Resume, ResumeVersion, Settings
from .documents import parse_resume

STATUSES = (
    "Saved", "Matched", "Ready to Apply", "Applied", "Application Confirmed",
    "Recruiter Contacted", "Interview Scheduled", "Interview Completed",
    "Offer Received", "Rejected", "Withdrawn", "No Response", "Closed",
)


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    role: str = Field(default="", max_length=200)
    experience_years: float = Field(default=0, ge=0, le=80)
    skills: list[str] = Field(default_factory=list, max_length=200)
    locations: list[str] = Field(default_factory=list, max_length=100)
    salary_min: float | None = Field(default=None, ge=0)

    @field_validator("skills", "locations")
    @classmethod
    def clean_lists(cls, values):
        if any(not isinstance(v, str) or not v.strip() or len(v) > 150 for v in values):
            raise ValueError("List items must be nonempty strings of at most 150 characters.")
        return list(dict.fromkeys(v.strip() for v in values))


class JobInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=250)
    company: str = Field(default="", max_length=250)
    location: str = Field(default="", max_length=250)
    url: str = Field(default="", max_length=2048)
    source: str = Field(default="manual", min_length=1, max_length=100)
    platform_job_id: str | None = Field(default=None, min_length=1, max_length=250)
    description: str = Field(default="", max_length=100_000)
    required_skills: list[str] = Field(default_factory=list, max_length=200)
    preferred_skills: list[str] = Field(default_factory=list, max_length=200)
    experience_min: float | None = Field(default=None, ge=0, le=80)
    salary_min: float | None = Field(default=None, ge=0)
    work_mode: str = Field(default="", max_length=40)

    @field_validator("required_skills", "preferred_skills")
    @classmethod
    def clean_skills(cls, values):
        return ProfileInput.clean_lists(values)

    @field_validator("url")
    @classmethod
    def valid_url(cls, value):
        if value:
            p = urlsplit(value)
            if p.scheme.lower() not in ("http", "https") or not p.hostname or p.username or p.password:
                raise ValueError("URL must be HTTP(S), without credentials.")
        return value


def canonical_url(url: str) -> str | None:
    if not url:
        return None
    parts = urlsplit(url)
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    port = parts.port
    netloc = host if not port or (parts.scheme.lower(), port) in (("http", 80), ("https", 443)) else f"{host}:{port}"
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in {"gclid", "fbclid"}]
    return urlunsplit((parts.scheme.lower(), netloc, parts.path.rstrip("/") or "/", urlencode(sorted(query)), ""))


def profile_dict(p: Profile) -> dict:
    return {"id": p.id, "name": p.name, "role": p.role, "experience_years": p.experience_years,
            "skills": json.loads(p.skills), "locations": json.loads(p.locations), "salary_min": p.salary_min}


def job_dict(j: Job) -> dict:
    return {"id": j.id, "profile_id": j.profile_id, "title": j.title, "company": j.company,
            "location": j.location, "url": j.url, "source": j.source, "platform_job_id": j.platform_job_id,
            "description": j.description, "required_skills": json.loads(j.required_skills),
            "preferred_skills": json.loads(j.preferred_skills), "experience_min": j.experience_min,
            "salary_min": j.salary_min, "work_mode": j.work_mode}


def app_dict(a: Application) -> dict:
    return {"id": a.id, "profile_id": a.profile_id, "job_id": a.job_id, "resume_id": a.resume_id,
            "status": a.status, "notes": a.notes, "confirmation": a.confirmation,
            "updated_at": a.updated_at.isoformat()}


class CareerService:
    def __init__(self, factory):
        self.factory = factory

    @staticmethod
    def _profile(s, profile_id):
        p = s.get(Profile, profile_id)
        if not p:
            raise ValueError("Profile not found.")
        return p

    @staticmethod
    def _owned(s, model, item_id, profile_id):
        item = s.scalar(select(model).where(model.id == item_id, model.profile_id == profile_id))
        if not item:
            raise ValueError(f"{model.__name__} not found for this profile.")
        return item

    def create_profile(self, **data):
        p = ProfileInput(**data)
        with self.factory.begin() as s:
            obj = Profile(**{**p.model_dump(exclude={"skills", "locations"}), "skills": json.dumps(p.skills),
                             "locations": json.dumps(p.locations)})
            s.add(obj)
            s.flush()
            return profile_dict(obj)

    def list_profiles(self):
        with self.factory() as s:
            return [profile_dict(p) for p in s.scalars(select(Profile).order_by(Profile.created_at))]

    def get_profile(self, profile_id):
        with self.factory() as s:
            return profile_dict(self._profile(s, profile_id))

    def update_profile(self, profile_id, changes):
        with self.factory.begin() as s:
            obj = self._profile(s, profile_id)
            existing = profile_dict(obj)
            existing.pop("id")
            existing.update(changes)
            p = ProfileInput(**existing)
            for key, value in p.model_dump().items():
                setattr(obj, key, json.dumps(value) if key in ("skills", "locations") else value)
            s.flush()
            return profile_dict(obj)

    def delete_profile(self, profile_id):
        with self.factory.begin() as s:
            p = self._profile(s, profile_id)
            active = s.get(Settings, "active_profile")
            if active and active.value == profile_id:
                s.delete(active)
            s.delete(p)
        return {"deleted": True}

    def switch_profile(self, profile_id):
        with self.factory.begin() as s:
            self._profile(s, profile_id)
            s.merge(Settings(key="active_profile", value=profile_id))
        return {"active_profile_id": profile_id}

    def active_profile(self):
        with self.factory() as s:
            setting = s.get(Settings, "active_profile")
            return {"active_profile_id": setting.value if setting else None}

    def import_resume(self, profile_id, name, data):
        if len(name) > 255 or not name.strip():
            raise ValueError("Invalid resume name.")
        text = parse_resume(name, data)
        with self.factory.begin() as s:
            self._profile(s, profile_id)
            r = Resume(profile_id=profile_id, name=name, text=text)
            s.add(r)
            s.flush()
            version = ResumeVersion(profile_id=profile_id, resume_id=r.id, number=1, text=text,
                                    kind="master", changes="[]", keywords="[]",
                                    reason="Original extracted resume.")
            s.add(version)
            s.flush()
            if not s.get(ActiveResume, profile_id):
                s.add(ActiveResume(profile_id=profile_id, version_id=version.id))
            return {"id": r.id, "profile_id": profile_id, "name": r.name, "characters": len(text)}

    def list_resumes(self, profile_id):
        with self.factory() as s:
            self._profile(s, profile_id)
            return [{"id": r.id, "name": r.name, "created_at": r.created_at.isoformat()}
                    for r in s.scalars(select(Resume).where(Resume.profile_id == profile_id).order_by(Resume.created_at))]

    def get_resume(self, profile_id, resume_id):
        with self.factory() as s:
            r = self._owned(s, Resume, resume_id, profile_id)
            return {"id": r.id, "profile_id": profile_id, "name": r.name, "text": r.text}

    def add_job(self, profile_id, **data):
        job = JobInput(**data)
        values = job.model_dump()
        values["canonical_url"] = canonical_url(job.url)
        for field in ("required_skills", "preferred_skills"):
            values[field] = json.dumps(values[field])
        values["source"] = values["source"].lower()
        try:
            with self.factory.begin() as s:
                self._profile(s, profile_id)
                obj = Job(profile_id=profile_id, **values)
                s.add(obj)
                s.flush()
                return job_dict(obj)
        except IntegrityError as exc:
            raise ValueError("This job is already saved for this profile (URL or platform ID).") from exc

    def list_jobs(self, profile_id, title="", skills=None, location="", company="", work_mode=""):
        with self.factory() as s:
            self._profile(s, profile_id)
            jobs = [job_dict(j) for j in s.scalars(select(Job).where(Job.profile_id == profile_id).order_by(Job.created_at.desc()))]
        def contains(haystack, needle):
            return needle.casefold() in haystack.casefold()
        return [j for j in jobs if contains(j["title"], title) and contains(j["location"], location)
                and contains(j["company"], company) and contains(j["work_mode"], work_mode)
                and all(any(contains(x, skill) for x in j["required_skills"] + j["preferred_skills"])
                        for skill in (skills or []))]

    def get_job(self, profile_id, job_id):
        with self.factory() as s:
            return job_dict(self._owned(s, Job, job_id, profile_id))

    def match(self, profile_id, job_id):
        with self.factory() as s:
            p = self._profile(s, profile_id)
            j = self._owned(s, Job, job_id, profile_id)
            have = {x.casefold() for x in json.loads(p.skills)}
            required, preferred = json.loads(j.required_skills), json.loads(j.preferred_skills)
            matching = [x for x in required + preferred if x.casefold() in have]
            missing = [x for x in required if x.casefold() not in have]
            components = []
            if required:
                components.append(("required skills", 60, (len(required) - len(missing)) / len(required)))
            if preferred:
                components.append(("preferred skills", 15, sum(x.casefold() in have for x in preferred) / len(preferred)))
            if j.experience_min is not None:
                components.append(("experience", 15, 1 if p.experience_years >= j.experience_min else 0))
            locations = json.loads(p.locations)
            if locations and j.location:
                components.append(("location", 10, int(any(x.casefold() in j.location.casefold() for x in locations))))
            score = round(100 * sum(w * v for _, w, v in components) / sum(w for _, w, _ in components)) if components else None
            return {"job_id": job_id, "score": score, "matching_skills": matching, "missing_required_skills": missing,
                    "components": [{"name": n, "weight": w, "fraction": v} for n, w, v in components],
                    "note": "Heuristic based only on supplied fields; not a prediction of selection. Missing data is excluded."}

    def prepare_application(self, profile_id, job_id, resume_id=None):
        with self.factory.begin() as s:
            self._profile(s, profile_id)
            job = self._owned(s, Job, job_id, profile_id)
            resume = self._owned(s, Resume, resume_id, profile_id) if resume_id else None
            existing = s.scalar(select(Application).where(Application.profile_id == profile_id, Application.job_id == job_id))
            if existing:
                raise ValueError("An application already exists for this job and profile.")
            a = Application(profile_id=profile_id, job_id=job_id, resume_id=resume_id, status="Ready to Apply")
            s.add(a)
            s.flush()
            s.add(ApplicationEvent(application_id=a.id, status=a.status))
            return {"application": app_dict(a), "job": job_dict(job),
                    "resume": {"id": resume.id, "name": resume.name} if resume else None,
                    "next_step": "Review details and apply yourself on the platform. This tool does not submit."}

    def update_application(self, profile_id, application_id, status, notes="", confirmation=""):
        if status not in STATUSES:
            raise ValueError("Invalid application status.")
        if status == "Application Confirmed" and not confirmation.strip():
            raise ValueError("Provide the user's confirmation evidence or reference.")
        if len(notes) > 10000 or len(confirmation) > 2000:
            raise ValueError("Application notes or confirmation are too long.")
        with self.factory.begin() as s:
            a = self._owned(s, Application, application_id, profile_id)
            a.status, a.notes, a.confirmation = status, notes, confirmation
            s.add(ApplicationEvent(application_id=a.id, status=status))
            s.flush()
            return app_dict(a)

    def list_applications(self, profile_id):
        with self.factory() as s:
            self._profile(s, profile_id)
            return [app_dict(a) for a in s.scalars(select(Application).where(Application.profile_id == profile_id))]

    def review_application(self, profile_id, application_id):
        with self.factory() as s:
            p = self._profile(s, profile_id)
            a = self._owned(s, Application, application_id, profile_id)
            j = self._owned(s, Job, a.job_id, profile_id)
            r = self._owned(s, Resume, a.resume_id, profile_id) if a.resume_id else None
            return {"profile": profile_dict(p), "job": job_dict(j), "application": app_dict(a),
                    "resume": {"id": r.id, "name": r.name, "text": r.text} if r else None,
                    "limitations": "Local preview only; platform requirements and submission are not verified."}

    def application_history(self, profile_id, application_id):
        with self.factory() as s:
            self._owned(s, Application, application_id, profile_id)
            return [{"status": e.status, "created_at": e.created_at.isoformat()}
                    for e in s.scalars(select(ApplicationEvent).where(
                        ApplicationEvent.application_id == application_id).order_by(ApplicationEvent.created_at))]

    def export_profile(self, profile_id):
        from .resume_intelligence import ResumeIntelligence

        applications = self.list_applications(profile_id)
        resumes = self.list_resumes(profile_id)
        intelligence = ResumeIntelligence(self)
        return {"profile": self.get_profile(profile_id),
                "resumes": [self.get_resume(profile_id, r["id"]) for r in resumes],
                "resume_versions": {r["id"]: intelligence.history(profile_id, r["id"], include_text=True)
                                    for r in resumes},
                "active_resume": intelligence.active(profile_id) if resumes else None,
                "jobs": self.list_jobs(profile_id),
                "applications": applications,
                "application_history": {a["id"]: self.application_history(profile_id, a["id"])
                                        for a in applications},
                "account_labels": self.list_accounts(profile_id)}

    def add_account(self, profile_id, platform, label):
        if not platform.strip() or not label.strip() or len(platform) > 100 or len(label) > 150:
            raise ValueError("Platform and account label are required.")
        with self.factory.begin() as s:
            self._profile(s, profile_id)
            a = Account(profile_id=profile_id, platform=platform.strip(), label=label.strip())
            s.add(a)
            s.flush()
            return {"id": a.id, "platform": a.platform, "label": a.label, "status": "manual only; not connected"}

    def list_accounts(self, profile_id):
        with self.factory() as s:
            self._profile(s, profile_id)
            return [{"id": a.id, "platform": a.platform, "label": a.label, "status": "manual only; not connected"}
                    for a in s.scalars(select(Account).where(Account.profile_id == profile_id))]

    def remove_account(self, profile_id, account_id):
        with self.factory.begin() as s:
            s.delete(self._owned(s, Account, account_id, profile_id))
        return {"removed": True}
