# ITKannadigaru Naukri MCP

**Your AI Career Assistant. Find Better Jobs. Apply Smarter.**

A local-first career workspace and MCP server for the ITKannadigaru community. This is an **early preview**, not a production-ready or full implementation of the requested product. It supports multiple local candidate profiles, PDF/DOCX resume extraction, manual job import and filtering, explainable basic matching, application preparation and user-reported tracking, and a Streamlit dashboard.

## Important limitations

- **Naukri is not connected.** There is no live search, account authentication, scraping, submission, or verification. Account entries are labels only. Import job information manually, respect platform terms, and apply on the platform yourself.
- **Single trusted local user only.** No authentication, multi-user access control, encryption at rest, credential vault, security audit, or tenant isolation is implemented. Profile IDs separate records but are not an authorization boundary. Every connected MCP client can access every profile. Never expose the dashboard or MCP server to the Internet or untrusted users.
- Application statuses and confirmation references are **user-reported**, not independently verified. Preparing an application never submits it.
- The database and exports contain sensitive personal data in plaintext. Use a private, encrypted disk and restrict local access. MCP clients and their AI providers may receive profile data; review their privacy policies.
- No built-in LLM, tailored resume generation, cover letters, automated agent planning, scheduling, notifications, interview prep, migrations, or production PostgreSQL deployment is provided yet. PDF/DOCX exports are plain text reconstructions, not faithful copies of the original layout. Some scripts/fonts may not render properly in PDF exports.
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
2. In **Resume Studio**, upload a PDF or DOCX (maximum 5 MiB). Check the extracted text. Each import is a separate stored resume; exports reconstruct the extracted text.
3. In **Job Search**, enter a job from a permitted source, its link and known requirements. The search box filters these local jobs, not Naukri.
4. See **Recommended Jobs** for the heuristic score and missing skills. Scores exclude unknown fields and do not predict selection.
5. In **Application Assistant**, select the job and resume and prepare a local record. Review and apply manually. In **Application Tracker**, record only statuses you know to be true.
6. Use **Security and Privacy** to export the selected profile, or the profile page to delete it. Exports are sensitive; protect and delete them appropriately.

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

MCP **tools** perform operations; the `itk://profiles` **resource** exposes structured profile data; `job_search_workflow` is a reusable **prompt**. The client decides how to orchestrate calls; this project does not ship an autonomous orchestrator. Full available tool descriptions and input schemas are discoverable from `tools/list`.

## Development

```bash
uv run pytest -q
uv run itk-naukri-mcp
```

The second command starts a stdio protocol server and waits for an MCP client; it is not an interactive shell. See [architecture and roadmap](docs/architecture.md).
# ITK-Naukri-MCP
