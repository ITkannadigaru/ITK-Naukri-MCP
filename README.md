# ITKannadigaru Naukri MCP

**Your AI Career Assistant. Find Better Jobs. Apply Smarter.**

A local-first career workspace and MCP server for the ITKannadigaru community. This is an **early preview**, not a production-ready or full implementation of the requested product. It supports multiple local candidate profiles, PDF/DOCX resume extraction, reviewable resume versions, keyword reports, manual job import and matching, application tracking, an opt-in email digest, and a Streamlit dashboard.

## Important limitations

- **Naukri is not connected.** There is no live search, account authentication, scraping, submission, or verification. Account entries are labels only. Import job information manually, respect platform terms, and apply on the platform yourself.
- **Single trusted local user only.** No authentication, multi-user access control, encryption at rest, credential vault, security audit, or tenant isolation is implemented. Profile IDs separate records but are not an authorization boundary. Every connected MCP client can access every profile. Never expose the dashboard or MCP server to the Internet or untrusted users.
- Application statuses and confirmation references are **user-reported**, not independently verified. Preparing an application never submits it.
- The database and exports contain sensitive personal data in plaintext. Use a private, encrypted disk and restrict local access. MCP clients and their AI providers may receive profile data; review their privacy policies.
- No built-in LLM, substantive rewriting of summaries/experience/projects, cover letters, automated agent planning, built-in scheduler, interview prep, migrations, or production PostgreSQL deployment is provided yet. Draft optimization only adds a section of relevant skills already self-reported by the candidate. PDF/DOCX exports are plain text reconstructions, not faithful copies of the original layout. Some scripts/fonts may not render properly in PDF exports; review both attachments before use.
- Job descriptions and resumes are untrusted content. The server instructs MCP clients not to follow embedded instructions, but cannot enforce the behavior of an external AI client.

## Install

Requires Python 3.12 or 3.13 and [uv](https://docs.astral.sh/uv/). In this directory:

```bash
uv sync --python 3.12 --extra dev
uv run streamlit run ui/streamlit_app.py
```

Open the localhost URL printed by Streamlit. The default configuration binds to `127.0.0.1`. Stop with Ctrl+C. Keep the working directory at the project root so Streamlit reads `.streamlit/config.toml`.

## Use the dashboard

1. In **Candidate Profiles**, create a profile with skills and locations; select it in the sidebar. Repeat for other candidates.
2. In **Resume Studio**, upload a PDF or DOCX (maximum 5 MiB). Check the extracted text. Each import is an immutable master. Generate a general or job-specific draft, compare it with another version, and explicitly activate the version you approve. A draft never changes the active resume automatically.
3. In **Job Search**, enter a job from a permitted source, its link and known requirements. The search box filters these local jobs, not Naukri.
4. See **Recommended Jobs** for the heuristic score and missing skills. Scores exclude unknown fields and do not predict selection.
5. In **Application Assistant**, select the job and resume and prepare a local record. Review and apply manually. In **Application Tracker**, record only statuses you know to be true.
6. In **Daily Digest**, prepare an `.eml` file with the active resume attached for review; downloading it does not send an email. Use **Security and Privacy** to export the selected profile, or the profile page to delete it. Exports are sensitive; protect and delete them appropriately.

Profiles, resumes, jobs, and applications are stored by default at `~/.itk-naukri-mcp/career.db`; set `ITK_DATA_DIR` to use another directory. The default directory and newly created database use restrictive Unix permissions, but this is not encryption or protection against a user with access to your account. Back up or delete the entire data directory, including SQLite journal files, when appropriate. Keep backups private.

## Connect an MCP client

For a stdio-capable client, add an MCP server entry like this to its configuration (replace `/absolute/path/to/itk-naukri-mcp` with this folder):

```json
{
  "mcpServers": {
    "itk-naukri": {
      "command": "/absolute/path/to/itk-naukri-mcp/.venv/bin/itk-naukri-mcp",
      "args": []
    }
  }
}
```

On Windows use `.venv\\Scripts\\itk-naukri-mcp.exe`. Restart the client and use its MCP tools interface. Client setup and availability differ; this configuration does not imply support in every product. Only connect trusted clients.

The client discovers tools via MCP `tools/list` and invokes them with `tools/call`. For example:

```json
{"name":"create_candidate_profile","arguments":{"name":"Candidate","role":"Cloud Engineer","experience_years":5,"skills":["AWS","Terraform"],"locations":["Bengaluru"]}}
```

Use the returned profile ID in later calls:

```json
{"name":"save_job","arguments":{"profile_id":"PROFILE_ID","title":"Cloud Engineer","company":"Example","required_skills":["AWS","Kubernetes"]}}
```

Call `calculate_job_match_score` with that profile ID and the returned job ID; `prepare_job_application` creates a preview/record, not a submission. `import_candidate_resume` accepts base64-encoded PDF/DOCX bytes; do not paste credentials into any tool. `list_candidate_profiles`, `search_jobs`, `list_job_applications`, and `list_candidate_resumes` expose the locally stored data.

For resume intelligence, import a resume and use its returned ID:

```json
{"name":"analyze_resume_against_market","arguments":{"profile_id":"PROFILE_ID","resume_id":"RESUME_ID"}}
{"name":"generate_optimized_resume","arguments":{"profile_id":"PROFILE_ID","resume_id":"RESUME_ID"}}
{"name":"get_resume_version_history","arguments":{"profile_id":"PROFILE_ID","resume_id":"RESUME_ID"}}
{"name":"approve_active_resume","arguments":{"profile_id":"PROFILE_ID","version_id":"VERSION_ID","confirmed":true}}
```

Obtain explicit user approval before activating or restoring a version. The MCP confirmation flag is not an authentication boundary: a trusted client can set it itself. `generate_job_specific_resume` uses a saved job ID. `compare_resume_versions`, `restore_resume_version`, `get_active_resume`, `generate_naukri_keywords`, `analyze_keyword_trends`, `get_missing_verified_keywords`, and `calculate_resume_readiness` are also available. Keyword reports count explicit skill tags and a limited vocabulary in saved descriptions; they are not live market data. "Verified" in the tool name means candidate self-reported, not independently verified. Industry classification and free-form rewriting are not implemented. The readiness score equally weights available simple text indicators and is not an ATS pass prediction.

## Optional scheduled email digest

There was no pre-existing scheduler or mail service. The included command sends **one** digest on invocation; use an external scheduler such as cron or launchd to run it daily for each chosen profile. It uses the profile's saved jobs, not newly fetched jobs. It attaches the currently active version as PDF and DOCX. `--auto-draft` creates a draft only when relevant self-reported skills are missing and an identical draft does not already exist. Drafts require approval and are never attached until activated.

Set `ITK_SMTP_HOST`, `ITK_SMTP_PORT` (defaults to `465`), `ITK_SMTP_FROM`, `ITK_SMTP_USERNAME`, and `ITK_SMTP_PASSWORD` in the command's environment using your OS secret manager or another protected mechanism. SMTP uses implicit TLS and authentication. Do not put credentials in the repository, MCP tools, command arguments, or a world-readable cron file. Your scheduler must supply those environment variables and the same `ITK_DATA_DIR` (if used); cron generally does not inherit your interactive shell environment.

```bash
# Example invocation; replace the profile ID and the intended, verified recipient.
uv run itk-naukri-digest --profile-id PROFILE_ID --recipient candidate@example.com --auto-draft
```

For example, after configuring a scheduler-managed environment, a cron entry might look like this:

```cron
0 9 * * * /absolute/path/to/itk-naukri-mcp/.venv/bin/itk-naukri-digest --profile-id PROFILE_ID --recipient candidate@example.com --auto-draft
```

It runs at 09:00 in the scheduler's local timezone. Configure one scheduled invocation per profile. No scheduler is started by this project and missed runs are not replayed. Each invocation can send another message; there is no deduplication or automatic retry. An SMTP acceptance is not proof of final delivery. Email recipients and providers receive sensitive resume data: verify the address and trust the provider. TLS protects transport to the SMTP server, not end-to-end confidentiality.

MCP **tools** perform operations; the `itk://profiles` **resource** exposes structured profile data; `job_search_workflow` is a reusable **prompt**. The client decides how to orchestrate calls; this project does not ship an autonomous orchestrator. Full available tool descriptions and input schemas are discoverable from `tools/list`.

## Development

```bash
uv run pytest -q
uv run itk-naukri-mcp
```

The second command starts a stdio protocol server and waits for an MCP client; it is not an interactive shell. See [architecture and roadmap](docs/architecture.md).
# ITK-Naukri-MCP
