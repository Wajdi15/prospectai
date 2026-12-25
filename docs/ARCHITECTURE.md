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
   http_client (SSRF-safe) · robots · html_extract · contact_store · contact_intel
   sources/: job_boards · registries · cordis · websites · hunter · verifalia · quota
   scoring · prospect_service · evidence_queries · exports
   outreach_rules · eligibility · suppression · drafts · draft_tasks · tracking
   contact_order · direct · direct_import · direct_text · draft_attachments
   identity · listed_people · page_address · research_fields
   resume/: facts · import_cv · import_github · import_portfolio · template · latex · build
            postings · organization_copy · requirements · selection · writer · checks
            resumes · review · contact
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
    models.py         The 17 tables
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
  resume/template/        Your LaTeX template files
  resume/output/<id>/     resume.tex, resume.pdf, build.log and facts.json of each résumé
  imports/                Files you download in a browser for ProspectAI to read (CORDIS)
  cache/                  Rebuildable indexes (CORDIS search index) and temporary résumé build folders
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
  API on localhost. A per-launch token is planned for Phase 8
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
* Each run belongs to a campaign (`services/campaigns.py`). The user picks one when
  creating the run; without a choice the run goes to the oldest active campaign of the
  right kind, which is created on first use. Paused and archived campaigns take no runs,
  and a campaign only takes its own kind of prospect unless it is "mixed".

## 7. Contact intelligence (Phase 3)

ProspectAI reads some public sources itself. Sources, limits and decisions are in
[SOURCES.md](SOURCES.md); this section covers the design.

* **One HTTP client for everything** (`services/http_client.py`). A custom httpcore network
  backend resolves each host, refuses the connection unless every address is public
  (`is_global`, not multicast, IPv4-mapped and 6to4 addresses unwrapped) and connects to the
  checked address, so DNS rebinding between check and connect is not possible. TLS still
  verifies the host name. Proxies from the environment are ignored, only ports 80 and 443
  are allowed, redirects are followed manually (at most 5, each re-checked, credentials
  dropped when the host changes), bodies are streamed with a size cap, cookies are cleared
  after every request and each host is rate-limited. A connection reset before anything is
  sent is retried once, for GET only. The app creates one client at startup
  (`app.state.http_client`); tests inject a mock transport, so the test suite never uses the
  network.
* **robots.txt** (`services/robots.py`): an RFC 9309 parser (Python's `urllib.robotparser`
  used first-match semantics before 3.13.14/3.14.5), cached for 24 hours. An unreachable
  robots.txt or a server error means "disallow everything" for 10 minutes; a 4xx means
  "allow everything".
* **Adapters** (`services/sources/`) turn source data into the same `ResultItem` format that
  Claude returns, so job boards and CORDIS go through the normal importer
  (`ResearchImporter.import_items`) with its validation, evidence and dedupe rules. These
  runs use mode `adapter` and cannot be exported to Claude or imported as Claude results.
* **Contact store** (`services/contact_store.py`) is shared by the importer and the
  adapters. A channel has exactly one owner, its type can only move up
  (`unverified_email` < `verified_email` < published), and evidence is recorded once per
  subject and URL.
* **Quota guard** (`services/sources/quota.py`) keeps a `provider_usage` row per source and
  period. Before a provider call it reads the provider's free balance (Hunter `/account`,
  Verifalia `/credits/balance`, both free) and refuses when it does not cover the worst
  case. A provider's quota error marks the source exhausted until its reset time. The
  user's own limit per source is checked first. No quota number is hardcoded.
* **ContactIntel** (`services/contact_intel.py`) is the use-case layer behind
  `api/sources.py`: it checks that a source is on and configured, refuses demo data, and
  runs one action per request. Sources never run in the background.

## 8. Data model

See [DATABASE.md](DATABASE.md). The 17 tables are: UserProfile, Campaign,
Organization, Contact, ContactChannel, Opportunity, Prospect, Evidence,
ResearchRun, ProviderUsage, Draft, Activity, SuppressionEntry, FactEntry,
FactStatement, PostingSnapshot and Resume.

## 9. Scoring and the dashboard (Phase 4)

* **Scoring** (`services/scoring.py`, rules in [SCORING.md](SCORING.md)) is out of 100 with
  default weights fit 35, relevance 25, evidence quality 15, location and eligibility 15,
  freshness 10. Each campaign can override the weights. `Scorer` works on plain values
  (`Goals`, `Subject`), so its rules are tested without a database; `rescore()` loads the
  stored data and writes `score_total` and `score_breakdown` (criteria, points, reasons,
  weights, time). The importer, profile changes and campaign changes call it in the same
  transaction as the change.
* **Contact eligibility is a separate gate** (`services/eligibility.py`). Each published
  channel is checked on its own: channel type, do-not-contact list, earlier messages, the
  client cooldown and, for client messages, the country rules of the recipient and of the
  user (the stricter wins). Drafts are only created for an allowed channel, and the check
  runs again at approval, export and import. No score can override it. The stored summary
  is refreshed after imports, contact discovery, rule, profile and list changes. See
  [OUTREACH.md](OUTREACH.md).
* **Drafts never leave as email.** The server has no SMTP or mail API code. Export is a
  text copy or an `.eml` file with `X-Unsent: 1` and only `To` and `Subject` headers (line
  breaks removed). The Email Writer runs as a research run without tools; its result is
  validated and checked for addresses, placeholders and unknown links before it is saved.
* **Prospect queries** (`services/prospect_queries.py`) build one filtered statement that
  the list and both exports share, so an export always matches what the list shows. Text
  search escapes LIKE wildcards.
* **Status changes** (`services/prospect_service.py`) are recorded as activities. They only
  record what the user did; nothing is sent.
* **Exports** (`services/exports.py`): the CSV is a tracking sheet without email addresses
  or phone numbers, with formula-like cells prefixed by an apostrophe. The JSON export has
  the full detail of each prospect, including evidence. Both need the request header, so a
  plain link from another site cannot download them.

## 10. Tailored résumés (Phase 6)

The feature is described for users in [RESUME.md](RESUME.md); this section covers the design.
Its business logic is in `services/resume/`, and its routers are `api/facts.py` and
`api/resumes.py`.

* **Fact bank** (`facts.py`, `import_cv.py`, `import_github.py`, `import_portfolio.py`).
  Importers return plain `SuggestedEntry` objects; `add_suggestions` stores them as
  suggestions and never touches existing facts. Only approved statements of approved entries
  reach a résumé. GitHub is read through `SafeHttpClient` with `api.github.com` as the only
  host, no token, and the allowance taken from the response headers.
* **Template and build** (`template.py`, `latex.py`, `build.py`). The template is stored as
  uploaded and checked (markers, commands, images, limits). ProspectAI writes only the lines
  between the markers, using escaped text and the seven `\pa*` commands. The engine runs in a
  throw-away folder with shell escape off, no standard input, restricted file access, a
  60-second limit and at most two runs; the PDF is counted with pypdf.
* **Posting and selection** (`postings.py`, `requirements.py`, `selection.py`). The posting is
  re-read with the website source's safe client, robots rules and page parser; HTTP 404 or
  410 refuses the résumé, other failures fall back to a stored copy that needs the user's
  confirmation, and demo postings are never fetched. Requirements, language and the fact
  selection (only matching statements, plus education entries, of the résumé's kind: demo or
  real) are computed locally and deterministically, without a model.
* **Writer and reviewer** (`writer.py`, `review.py`, `checks.py`). Both are research runs of
  the agents `resume_writer` and `resume_reviewer`, in the user's Claude mode, with no tools
  and at most three turns in Claude Code. Claude sees task-local ids (`R1`, `E1`, `F1`, `B1`)
  and the map to database ids stays in the stored task. A result must pass the schema and the
  local checks (cited facts exist and belong to the entry, numbers and technologies come from
  the cited facts, no contact details, links, placeholders, backslashes, hidden characters or
  mixed-script words) before it is stored; otherwise the run is marked failed with the
  reasons. The résumé's `content_version` is compared when a result arrives, so a run that
  started before an edit cannot overwrite it, and a result whose facts changed after the run
  started fails it. Facts with an email address or phone number never enter a task
  (`contact.py` also filters the importers).
* **Lifecycle** (`resumes.py`): `draft`, `approved`, `prepared`, `discarded`. Editing returns
  a résumé to `draft` and clears its review. Approval needs content, a confirmed posting (if
  the copy is stored), no open writer or reviewer run and no `unsupported` verdict; approve
  and build re-check the content against the current facts (`checks.review_content`). A build
  that cannot finish leaves the résumé `approved` with the reason and log in its flags. The
  build commits before the engine runs and stores its outcome with a conditional update, so
  a résumé edited meanwhile is never marked prepared.
* **Tracking**: the first preparation adds a `resume_prepared` activity, and an "Application
  sent" entry can name the résumé version (`activities.resume_id`).
* **Demo**: loading the demo adds fictional facts, a posting copy, one draft résumé and a
  demo template, but a template you already stored is left alone; removing the demo removes
  the demo template only if it is the one in place. Campaigns that loading the demo created are
  removed too, unless the user edited them or has other prospects or runs in them.

## 11. Direct applications (Phase 7)

Startups and professors to write to although no job is advertised. The rules are described for
users in [OUTREACH.md](OUTREACH.md#startups-and-professors); this section covers the design.

* **Two kinds, one importer.** `startup` and `professor` are prospect kinds with their own
  agents (`startup_hunter`, `professor_hunter`). Their results go through the normal importer.
  `direct_import.py` adds the rules of these kinds: a dated growth sign or research work whose
  page is in the evidence, a published way to reach them, and fields about an advertised job
  dropped. The opportunity stores the reason to write (`signal`) and the prospect stores what
  the user looked for (`direct_request`).
* **Research groups are organizations** with the university as parent. Channels and evidence
  belong to the group. The register record, the country and the do-not-contact entries of the
  university also apply to it.
* **Same person or not** (`identity.py`). Professors of one university share its website and
  often a surname. Names, addresses and pages are compared by fixed rules with three answers:
  same, different or unclear. Unclear results are refused with a reason. A university is the
  stored one when it has the same name and both websites are below one domain of its own. The
  do-not-contact list has a rule of its own there, see below.
* **Titles** (`contact_titles.py`): the best title of one result counts. A later result replaces
  it at a startup, and at a university only with another title of a professor or group leader, or
  when the person has left.
* **Order of contacts** (`contact_order.py`). A pure function from the published title and the
  kind of channel to a rank, for startups, professors and clients. `eligibility.py` still
  decides who may be contacted, and the first allowed entry with a rank is suggested. Whether an
  address belongs to a person, an office or somebody unknown is read from its words
  (`identity.py`, with the words for teams and subjects in `mailbox_words.py`).
* **Limits** (`direct.py`): one open message, the waiting period, the stated application policy
  and the do-not-contact list for groups. They are part of the contact check, so they run again at
  approval, export and import.
* **People on the do-not-contact list** (`listed_people.py`), for every kind of prospect. The
  names and addresses at one company or university are compared with the listed people there by a
  broad rule in `identity.py`: the same last name, and a first name that can be the same. An unknown
  word never tells two people apart, so the rule needs no complete list of titles. When in doubt a
  person counts as listed.
* **Listed people in a text** (`named_in_text.py`), for every kind of prospect and whoever wrote the
  text: the full name, or any name of theirs in the greeting, refuses it, and the last name alone
  is a sentence to confirm. It runs when a result is imported, on approval and on export.
* **Text** (`direct_text.py`, `attachment_phrases.py`): template sentences, subjects and greetings,
  and the patterns that mark sentences about an advertised job, about something read or about a
  file that is not there. How many words may stand between two parts of a pattern is limited, so
  long texts stay fast.
* **Attachment** (`draft_attachments.py`): the PDF and the facts of the résumé are checked again at
  every download, with the same check of the facts that approving and building a résumé use. That
  check compares numbers and technologies, so the text of each cited fact is compared too, with the
  hashes that the build stored in `facts.json`. A résumé that changed, no longer fits the facts or
  was built after the approval of the email stops the export, and so does a PDF that is missing,
  damaged or too large.
* **Versions of a draft** (`drafts.py`), for every kind of prospect: saving and approving name the
  version that the page showed (`updated_at`). When the draft changed since, the answer is 409 and
  nothing is stored.
* **Organization copy** (`resume/organization_copy.py`): the public pages take the place of the
  posting and are stored as a `posting_snapshots` row, so the rest of the résumé code is shared.
  Topics take the place of requirements.

## 12. Decisions

| Decision | Reason |
|---|---|
| SQLite + WAL, one process | Single local user. Zero setup. Easy to back up (one file). |
| Enums stored as checked strings | Readable in SQLite and migration friendly. |
| JSON columns for small profile lists | Profile lists such as target roles are small and always read together, so join tables would add cost and no value. |
| No ORM-level soft delete | Deletion requests must really delete data (privacy). Backups are explicit. |
| Header-based CSRF defence instead of cookies | No cookies, so there is no ambient authority to abuse. |
| Own robots.txt parser | The standard library used first-match rules until recent patch releases; RFC 9309 needs longest-match. |
| CORDIS from a user-downloaded file | `cordis.europa.eu/robots.txt` disallows `/data/` for automated agents, and the REST API puts its key in the URL. |
| Prospeo not supported | Its API returns addresses without a source page and does not say whether they are pattern-built. |
| pypdf for CV text | BSD licence, compatible with MIT distribution (PyMuPDF is AGPL). Its stream limits are lowered for CVs so a crafted PDF cannot expand into gigabytes. |
| Rule-based scoring, no model | Scores must be explainable and repeatable. The same data always gives the same score, and each point has a stated reason. |
| CSV export without contact details | The CSV is for tracking. Leaving out addresses keeps it from becoming a mail-merge list; the JSON export has everything for backup and portability. |
| Claude never writes LaTeX | The model chooses and rewords approved facts; ProspectAI escapes the text and writes every command itself, so model output cannot run as LaTeX and the layout stays yours. |
| Résumé results are checked locally | Every bullet must cite facts of its own entry, and its numbers and technologies must appear in them. A second Claude review is optional; it can block approval but never replaces a local check. |
| Contact order from word lists | The order must be explainable and the same every time. A title that no list knows is "Other" and is never suggested. |
| A research group is an organization with a parent | Contacts, channels, evidence and résumés work without a second set of tables, and the rules of the university still reach its groups. |
| Doubtful sentences are marked, not refused | A pattern cannot know whether the user read a paper. The user confirms the sentence or changes it. |
| An export stops when the attached résumé changed, was built again after the approval or no longer fits the facts | An email with a file the user has not seen, or with a claim they took back, is worse than no email file. |
| Portfolio text is pasted, not fetched | Portfolio sites are often rendered by JavaScript and a fetch would add an untrusted network call for little gain. |
| Deterministic CV skill extraction | No LLM call is needed for onboarding. Suggestions are shown with the CV line they came from, and only user-approved items are saved. |
