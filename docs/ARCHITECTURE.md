# ProspectAI architecture

ProspectAI is a **local-first modular monolith**: one Python process (FastAPI) and
one browser UI (React). It has no microservices, no queue, no cloud database and
no telemetry.

## 1. Goals and constraints

| Constraint | How it is met |
|---|---|
| Private data never enters Git | All runtime data lives in the OS app-data directory, resolved with `platformdirs`. The app refuses to start if that directory is inside the source repository. `.gitignore`, gitleaks and `scripts/privacy_audit.py` are extra safety nets. |
| No Anthropic API key, no other LLM | Claude is used only through the user's own subscription, via Cowork, the official `claude` CLI, or manual copy and paste. Business logic never calls an LLM directly. |
| No paid services | Every external adapter is optional, disabled by default and stops when its quota is reached. |
| Never fabricate | Every imported opportunity, organization and contact channel must carry source evidence (URL and retrieval date). Imports without evidence are rejected. |
| Never send email | ProspectAI only creates drafts. The user copies or exports them and sends them themself. |

## 2. Layers

```
 Browser (React + TS + Vite + Tailwind + shadcn/ui)          frontend/
        │  HTTP + JSON, localhost only, custom header
        ▼
 FastAPI app  ── request guard (Host, Origin, Sec-Fetch-Site, header)   backend/src/prospectai/api/
        │
        ▼
 Services (plain Python, no FastAPI imports)              backend/src/prospectai/services/
   profile · cv_extraction · secrets · data_management
   research_tasks · research_import (evidence, dedupe) · claude_runner · result_watcher
   exchange_files · campaigns · prospect_queries · demo
   [Phase 4+] scoring · campaigns UI · exports
   [Phase 3+] source adapters · contact providers · quota
   [Phase 5+] drafts · eligibility · suppression · tracking
        │
        ▼
 Persistence: SQLAlchemy 2 + SQLite + Alembic             backend/src/prospectai/db/
        │
        ▼
 Local filesystem (platformdirs)                          backend/src/prospectai/paths.py
   <data root>/        private: DB, CVs, logs, backups, drafts, reports
   <exchange root>/    shared with Claude: task files and result files only
```

The dependency rule is **API → services → db/paths**. Services never import
FastAPI or the frontend. The three Claude modes share the same task generator and
the same importer, so the business logic does not depend on any one execution
mode. The Claude Code runner is an optional service on top of them.

## 3. Package layout (backend)

```
backend/src/prospectai/
  config.py           Settings from environment (host, port, data dir, limits)
  paths.py            Data root and exchange root: resolution, creation, safety checks
  logging_setup.py    Rotating file log under <data>/logs with PII redaction
  security.py         Request guard middleware, filename and path helpers
  countries.py        ISO 3166-1 alpha-2 country list (static, no network)
  db/
    base.py           DeclarativeBase, naming convention, timestamp mixin, UTC type
    enums.py          All enumerations (stored as validated strings)
    models.py         The 13 tables
    session.py        Engine factory (SQLite pragmas), session dependency
    migrate.py        Programmatic `alembic upgrade head`
  migrations/         Alembic environment and versions
  schemas/            Pydantic request and response models
  services/           Business logic (framework independent)
  api/                FastAPI routers (thin)
  main.py             App factory
  cli.py              `prospectai init | paths | serve | backup`
```

## 4. Local data layout

`prospectai paths` prints the real locations. Defaults:

| OS | Private data root | Claude exchange root |
|---|---|---|
| Windows | `%LOCALAPPDATA%\ProspectAI` | `%LOCALAPPDATA%\ProspectAI-Exchange` |
| macOS | `~/Library/Application Support/ProspectAI` | `~/Library/Application Support/ProspectAI-Exchange` |
| Linux | `$XDG_DATA_HOME/ProspectAI` (usually `~/.local/share/ProspectAI`) | `$XDG_DATA_HOME/ProspectAI-Exchange` |

```
<data root>/
  db/prospectai.sqlite3   SQLite database (WAL mode, foreign keys on)
  cv/                     Uploaded CVs, stored under random names
  campaigns/  drafts/  reports/  backups/  logs/  config/
<exchange root>/
  tasks/     research task files (<task_id>.json and .prompt.md) written by ProspectAI
  results/   JSON results written by Claude (<task_id>.json)
  archive/   imported/ and failed/ result files
  agents/  schemas/  COWORK.md  CLAUDE.md  .claude/   instructions, regenerated on start
```

Both roots can be overridden with `PROSPECTAI_DATA_DIR` and
`PROSPECTAI_EXCHANGE_DIR`. Startup fails if either root is inside the
ProspectAI source repository, or if one root is inside the other. The
exchange root is kept separate so that Claude is only ever given access to task
and result files, never to the database or the CV.

## 5. Security model (Phase 1 scope)

* The server binds to a loopback address only (`127.0.0.1` by default). A
  non-loopback host is rejected at startup.
* **Request guard** for every request:
  * `Host` must be a loopback name (blocks DNS rebinding).
  * If `Origin` is present it must be in the allowlist (blocks cross-site use).
  * `Sec-Fetch-Site: cross-site` is rejected.
  * Every `/api/*` call except `GET /api/health` must send
    `X-ProspectAI-Request: 1`. A custom header forces a CORS preflight, and the
    preflight fails for origins outside the allowlist.
* CORS allows only the configured origins (the Vite dev server and the app
  itself).
* Uploads: extension allowlist, magic-byte check, streamed size limit, page
  limit for PDFs, random storage names. The client filename never becomes a path.
* Secrets (optional provider API keys) live in the OS keychain through
  `keyring`. They are never written to the database, logs or API responses.
* Logs pass through a redaction filter (emails, phone numbers, tokens, keys).
* Known limitation: other programs running as the same OS user can reach the
  API on localhost. A per-launch token is planned for Phase 6
  ([ROADMAP](ROADMAP.md)).

## 6. Research engine (Phase 2)

| Mode | Mechanism | Automation level |
|---|---|---|
| A. Cowork | ProspectAI writes task files into `<exchange>/tasks`. The user asks Cowork (connected to the exchange folder only) to run a task. Cowork writes JSON into `<exchange>/results`. ProspectAI imports it on a button click or with the optional watcher. | Semi-automatic. Cowork has no programmable API. |
| B. Claude Code | Optional, started by the user for each run. The official `claude` CLI runs in print mode with only WebSearch and WebFetch, `dontAsk` permissions, a turn limit, a timeout, one run at a time and a daily cap, in an empty temporary folder. It only starts when `claude auth status` reports a claude.ai subscription login; billing variables are removed from its environment. | Automatic within one run. |
| C. Manual chat | ProspectAI shows a prompt. The user pastes it into Claude and pastes or uploads the JSON answer. | Manual, always available. |

Flow, shared by all modes:

```text
Profile ──► task_profile() (minimum context) ──► ResearchTask (tasks/<id>.json, .prompt.md)
                                                        │
                       Claude (Cowork / CLI / chat) ◄───┘
                                │
                         result JSON (untrusted)
                                │
  parse_result_text ─► ResultEnvelope (file-level checks: format, task id, size)
                                │
           per item: ResultItem validation (evidence, URLs, emails, phones, people)
                                │
  ResearchImporter: one transaction ─► Organization / Opportunity / Contact /
  ContactChannel / Evidence / Prospect, with deduplication
```

* Formats are versioned (`prospectai.research_task.v1`, `prospectai.research_result.v1`) and
  published as JSON Schemas in `<exchange>/schemas/`.
* Agent instructions live in `backend/src/prospectai/agents/` and are rendered into
  prompts, plain Cowork instructions, and Claude Code subagents and a skill in the exchange
  folder (`services/exchange_files.py`).
* Deduplication: organizations by domain, then normalized name (legal suffixes removed) and
  country; opportunities by normalized URL (no tracking parameters), then by a fingerprint
  of kind, organization, title and country; prospects by campaign and opportunity; contacts
  by organization and name; contact channels by normalized value.
* A file-level problem imports nothing. An invalid item is rejected with a reason and the
  rest is imported. An unexpected error rolls back the whole file.
* Retrieved web content and model output are untrusted data: validated, stored as text,
  rendered escaped, and never executed or followed as instructions.
* Until campaign management arrives (Phase 4), each profile gets one default campaign per
  prospect kind (`services/campaigns.py`).

## 7. Data model

See [DATABASE.md](DATABASE.md). The 13 tables are: UserProfile, Campaign,
Organization, Contact, ContactChannel, Opportunity, Prospect, Evidence,
ResearchRun, ProviderUsage, Draft, Activity and SuppressionEntry.

## 8. Scoring (design, built in Phase 4)

The score is out of 100, with default weights: fit 35, relevance 25, evidence
quality 15, location and eligibility 15, freshness 10. Each campaign can
override the weights, and every component stores a short explanation.
**Contact eligibility is a separate gate.** A prospect that fails eligibility is
never actionable, whatever its score.

## 9. Decisions

| Decision | Reason |
|---|---|
| SQLite + WAL, one process | Single local user. Zero setup. Easy to back up (one file). |
| Enums stored as checked strings | Readable in SQLite and migration friendly. |
| JSON columns for small profile lists | Profile lists such as target roles are small and always read together, so join tables would add cost and no value. |
| No ORM-level soft delete | Deletion requests must really delete data (privacy). Backups are explicit. |
| Header-based CSRF defence instead of cookies | No cookies, so there is no ambient authority to abuse. |
| Deterministic CV skill extraction | No LLM call is needed for onboarding. Suggestions are shown with the CV line they came from, and only user-approved items are saved. |
