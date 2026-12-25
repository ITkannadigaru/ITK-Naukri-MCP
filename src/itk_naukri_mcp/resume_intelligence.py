"""Conservative resume versioning and keyword analysis over locally saved jobs."""
from __future__ import annotations

import difflib
import json
import re
from collections import Counter

from sqlalchemy import func, select

from .db import ActiveResume, Resume, ResumeVersion

KNOWN_TECHNOLOGIES = (
    "AWS", "Azure", "GCP", "Kubernetes", "EKS", "Docker", "Terraform", "Ansible",
    "Jenkins", "ArgoCD", "Python", "Java", "JavaScript", "TypeScript", "Linux",
    "SQL", "PostgreSQL", "Django", "FastAPI", "Kafka", "Git", "CI/CD",
)


def contains(text: str, keyword: str) -> bool:
    return bool(re.search(r"(?<!\w)" + re.escape(keyword.strip()) + r"(?!\w)", text, re.IGNORECASE))


def version_dict(v, include_text=True):
    result = {"id": v.id, "profile_id": v.profile_id, "resume_id": v.resume_id, "version": v.number,
              "kind": v.kind, "job_id": v.job_id, "created_at": v.created_at.isoformat(),
              "changes": json.loads(v.changes), "keywords": json.loads(v.keywords), "reason": v.reason}
    if include_text:
        result["text"] = v.text
    return result


class ResumeIntelligence:
    def __init__(self, career):
        self.career = career
        self.factory = career.factory

    def _ensure_versions(self, profile_id):
        """Upgrade pre-versioning resumes without altering their original text."""
        with self.factory.begin() as s:
            self.career._profile(s, profile_id)
            resumes = list(s.scalars(select(Resume).where(Resume.profile_id == profile_id).order_by(Resume.created_at, Resume.id)))
            for resume in resumes:
                exists = s.scalar(select(ResumeVersion.id).where(ResumeVersion.resume_id == resume.id,
                                                                ResumeVersion.number == 1))
                if exists is None:
                    s.add(ResumeVersion(profile_id=profile_id, resume_id=resume.id, number=1, text=resume.text,
                                        kind="master", changes="[]", keywords="[]",
                                        reason="Original extracted resume."))
            s.flush()
            if resumes and not s.get(ActiveResume, profile_id):
                first = s.scalar(select(ResumeVersion).where(ResumeVersion.resume_id == resumes[0].id,
                                                              ResumeVersion.number == 1))
                s.add(ActiveResume(profile_id=profile_id, version_id=first.id))

    def history(self, profile_id, resume_id, include_text=True):
        self._ensure_versions(profile_id)
        with self.factory() as s:
            self.career._owned(s, Resume, resume_id, profile_id)
            return [version_dict(v, include_text) for v in s.scalars(
                select(ResumeVersion).where(ResumeVersion.profile_id == profile_id,
                                            ResumeVersion.resume_id == resume_id).order_by(ResumeVersion.number))]

    def active(self, profile_id):
        self._ensure_versions(profile_id)
        with self.factory() as s:
            pointer = s.get(ActiveResume, profile_id)
            if not pointer:
                raise ValueError("This profile has no resume. Import one first.")
            return version_dict(self.career._owned(s, ResumeVersion, pointer.version_id, profile_id))

    def activate(self, profile_id, version_id):
        self._ensure_versions(profile_id)
        with self.factory.begin() as s:
            v = self.career._owned(s, ResumeVersion, version_id, profile_id)
            s.merge(ActiveResume(profile_id=profile_id, version_id=v.id))
            return version_dict(v)

    def compare(self, profile_id, first_id, second_id):
        self._ensure_versions(profile_id)
        with self.factory() as s:
            first = self.career._owned(s, ResumeVersion, first_id, profile_id)
            second = self.career._owned(s, ResumeVersion, second_id, profile_id)
            return {"first_version_id": first_id, "second_version_id": second_id,
                    "diff": "\n".join(difflib.unified_diff(first.text.splitlines(), second.text.splitlines(),
                                                            fromfile=f"version-{first.number}",
                                                            tofile=f"version-{second.number}", lineterm=""))}

    def keywords(self, profile_id, resume_id, job_id=None):
        profile = self.career.get_profile(profile_id)
        resume = self.career.get_resume(profile_id, resume_id)
        jobs = [self.career.get_job(profile_id, job_id)] if job_id else self.career.list_jobs(profile_id)
        # A skill is counted at most once per job, whether tagged or in its description.
        labels, counts = {}, Counter()
        titles = Counter()
        for job in jobs:
            titles[job["title"]] += 1
            tags = job["required_skills"] + job["preferred_skills"]
            candidates = tags + [skill for skill in (*profile["skills"], *KNOWN_TECHNOLOGIES)
                                 if contains(job["description"], skill)]
            seen = set()
            for item in candidates:
                key = item.casefold()
                if key not in seen:
                    seen.add(key)
                    labels.setdefault(key, item)
                    counts[key] += 1
        declared = {skill.casefold(): skill for skill in profile["skills"]}
        ranked = sorted(counts, key=lambda x: (-counts[x], x))
        present = [labels[k] for k in ranked if contains(resume["text"], labels[k])]
        missing_verified = [declared[k] for k in ranked if k in declared and not contains(resume["text"], declared[k])]
        learn = [labels[k] for k in ranked if k not in declared and not contains(resume["text"], labels[k])]
        return {"resume_id": resume_id, "job_count": len(jobs),
                "recommended_job_titles": [{"title": t, "job_count": n} for t, n in titles.most_common()],
                "role_search_phrases": list(dict.fromkeys(
                    f"{job['title']} {job['location']}".strip() for job in jobs)),
                "industry_keywords": [],
                "keyword_trends": [{"keyword": labels[k], "job_count": counts[k]} for k in ranked],
                "skills_present_in_resume": present, "missing_candidate_confirmed_skills": missing_verified,
                "skills_to_consider_learning": learn,
                "naukri_keywords": [declared.get(k, labels[k]) for k in ranked
                                    if k in declared or contains(resume["text"], labels[k])],
                "limitations": "Based on saved job skill tags and a limited technology vocabulary plus candidate skills "
                               "found in descriptions; industry is not classified. Candidate-confirmed means self-reported, "
                               "not independently verified. Text matches do not establish proficiency or context. Not live Naukri data."}

    def readiness(self, profile_id, resume_id, version_id=None):
        profile = self.career.get_profile(profile_id)
        text = self.career.get_resume(profile_id, resume_id)["text"]
        if version_id:
            with self.factory() as s:
                v = self.career._owned(s, ResumeVersion, version_id, profile_id)
                if v.resume_id != resume_id:
                    raise ValueError("Version does not belong to this master resume.")
                text = v.text
        report = self.keywords(profile_id, resume_id)
        heading = lambda pattern: bool(re.search(r"(?im)^\s*(?:" + pattern + r")\b", text))
        skills = profile["skills"]
        verified_coverage = (sum(contains(text, x) for x in skills) / len(skills)) if skills else None
        tracked = [item["keyword"] for item in report["keyword_trends"]]
        alignment = sum(contains(text, keyword) for keyword in tracked) / len(tracked) if tracked else None
        checks = [
            ("completeness", float(len(text.strip()) >= 200), "Review contact information, experience, skills and education."),
            ("ats_readability", float(len(text.split()) >= 40), "Check the extracted text for missing or garbled content."),
            ("professional_summary", float(heading("summary|profile|professional summary")), "Add a factual summary if missing."),
            ("skills_coverage", verified_coverage, "Review whether your self-reported skills are accurately represented."),
            ("experience_descriptions", float(heading("experience|work experience|employment")), "Review the experience section for clear, factual descriptions."),
            ("project_relevance", float(heading("projects|selected projects")), "Consider a projects section if relevant; relevance cannot be assessed automatically."),
            ("keyword_alignment", alignment, "Review relevant job keywords without adding skills you do not possess."),
            ("formatting_quality", float(all(len(line) <= 300 for line in text.splitlines())), "Review the original layout; this only checks extracted line lengths."),
        ]
        available = [value for _, value, _ in checks if value is not None]
        return {"score": round(100 * sum(available) / len(available)) if available else None,
                "components": [{"name": name, "score": round(value * 100) if value is not None else None,
                                "max_score": 100, "recommendation": recommendation}
                               for name, value, recommendation in checks],
                "method": "Equal-weight heuristic average of available component percentages; unavailable components are excluded.",
                "limitations": "Uses extracted text and simple indicators, not a guarantee of ATS compatibility, "
                               "project relevance, or interview selection."}

    def generate(self, profile_id, resume_id, job_id=None):
        self._ensure_versions(profile_id)
        master = self.career.get_resume(profile_id, resume_id)
        report = self.keywords(profile_id, resume_id, job_id)
        additions = sorted(report["missing_candidate_confirmed_skills"], key=str.casefold)
        if not additions:
            return {"created": False, "reason": "No relevant candidate-confirmed skills are missing from the master resume."}
        text = master["text"] + "\n\nAdditional candidate-confirmed skills\n" + ", ".join(additions)
        kind = "job_specific" if job_id else "optimized"
        with self.factory.begin() as s:
            self.career._owned(s, Resume, resume_id, profile_id)
            existing = s.scalar(select(ResumeVersion).where(ResumeVersion.profile_id == profile_id,
                ResumeVersion.resume_id == resume_id, ResumeVersion.kind == kind,
                ResumeVersion.job_id == job_id, ResumeVersion.text == text))
            if existing:
                return {"created": False, "reason": "An identical version already exists.", "version": version_dict(existing)}
            number = s.scalar(select(func.max(ResumeVersion.number)).where(ResumeVersion.resume_id == resume_id)) + 1
            v = ResumeVersion(profile_id=profile_id, resume_id=resume_id, number=number, text=text, kind=kind,
                              job_id=job_id, changes=json.dumps(["Added a candidate-confirmed skills section."]),
                              keywords=json.dumps(additions),
                              reason="These self-reported skills occur in saved job requirements but not the master resume.")
            s.add(v)
            s.flush()
            return {"created": True, "version": version_dict(v), "activation": "Draft only; explicit approval required."}
