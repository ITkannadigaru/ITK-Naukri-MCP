# Architecture, security and implementation roadmap

## Current design

The Streamlit dashboard and MCP stdio server call the same synchronous service and SQLAlchemy models. Profiles own resumes, jobs, account labels, and applications; lookups include the selected profile ID and SQLite foreign keys cascade on deletion. Jobs are manually entered, deduplicated per profile by canonical URL or source plus platform ID, and scored using only supplied structured fields. Application records and statuses are local and user-reported.

Resume versions are immutable rows tied to a master and profile. A separate per-profile pointer selects the active version. Existing resumes acquire an original version on first access; new tables are created automatically. The deterministic draft generator only appends relevant self-reported skills and never activates its output. Keyword trends use explicitly entered skills and a bounded technology vocabulary, not live Naukri data. The readiness score is a text heuristic.

The digest composer reuses the service, matcher and exporters. It attaches the active version and optionally creates a draft without activating it. Sending requires an explicit command, SMTP credentials in the environment, and implicit TLS; scheduling is delegated to an external scheduler. There is no delivery deduplication or retry. The default SQLite file is created in the user's data directory. `ITK_DATA_DIR` selects its location; `ITK_DATABASE_URL` overrides the SQLAlchemy URL for development and tests. Only local SQLite is currently supported and tested as a deployment. Table creation is automatic; general schema migrations and a PostgreSQL driver/deployment are not yet provided.

## Trust boundaries

This preview has no authentication or authorization and is only suitable for a single trusted local OS user. Profile separation prevents accidental cross-profile lookups, not a malicious local client. The MCP client has full access to the data. Uploaded documents and job text are untrusted; parser limits reduce resource use but are not a malware sandbox. The client is instructed not to treat document text as commands; LLM prompt injection cannot be prevented by these instructions alone. Do not upload untrusted documents on a machine without appropriate protections.

Only account labels are stored. No login, OAuth, session, credential management, or platform API exists; do not enter secrets. No submission mechanism exists. Status confirmation means the user reported evidence, not that the server verified a platform response. Destructive MCP actions use a confirmation parameter but a model can set it, so it is not a trusted approval mechanism.

## Phased roadmap

1. **Foundation (partial):** local data model, profile isolation, MCP stdio, basic dashboard and manual workflow.
2. **Before production:** authenticated ownership and authorization on every operation; migrations; secure storage and audit logging; input/resource hardening and independent security review.
3. Extend resume version lineage with reviewable editing and evidence-backed rewriting, plus reliable document parsing and exports.
4. Design source adapters around documented, user-authorized integrations; otherwise retain manual imports. Never bypass MFA, CAPTCHA, access controls or platform terms.
5. Expand structured filters, matching, deduplication, and search history; explain data gaps and weighting.
6. Build explicit user-controlled approval, idempotent application workflows, real confirmation, and event history, only for supported integrations.
7. Expand MCP catalog and add a provider-neutral orchestrator with enforced policy boundaries.
8. Add configurable per-profile schedules and notifications, with rate limiting and consent.
9. Complete testing, security hardening, migration tooling, deployment guidance and production operations before release.
