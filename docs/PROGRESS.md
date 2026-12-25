# Progress checklist

A box is ticked only when its acceptance criterion has been checked by a test or
a command, and the evidence is listed. Phases 8 and 9 are described in
[ROADMAP.md](ROADMAP.md).

## Phase 1: Foundation (complete, 2026-12-15)

| # | Task | Acceptance criterion | Evidence | Status |
|---|---|---|---|---|
| 1.1 | Initialize project | Repo has a backend package, frontend app, MIT LICENSE and the required docs. | `git ls-files` | [x] |
| 1.2 | Git security | `.gitignore` exists before any private file. Gitleaks config and pre-commit hooks are present. `scripts/privacy_audit.py` passes on tracked files and catches a planted leak. | `python scripts/privacy_audit.py` | [x] |
| 1.3 | App-data directories | Data and exchange roots resolve with platformdirs, are created on init, and are refused when they are inside the repo or inside each other. | `tests/test_paths.py`; `prospectai init` with a data dir inside the repo exits with code 2 | [x] |
| 1.4 | Database models | 13 tables with FKs, indexes, unique and check constraints, and timestamps. | `tests/test_models.py` | [x] |
| 1.5 | Migrations | `alembic upgrade head` builds the schema. Autogenerate finds no difference from the models. Downgrade to base works. | `tests/test_migrations.py` | [x] |
| 1.6 | Minimal backend | `/api/health` works. Server refuses non-loopback hosts. The request guard blocks bad Host, bad Origin, cross-site requests and missing headers. | `tests/test_security.py`, `tests/test_paths.py` | [x] |
| 1.7 | CV upload | PDF/TXT only, magic bytes checked, size and page limits enforced, random storage name, stored outside the repo. | `tests/test_cv_upload.py` | [x] |
| 1.8 | Skill and qualification review | Suggestions come with their source line. Location and work authorization are never extracted. Only approved items are saved. | `tests/test_cv_extraction.py`, `tests/test_profile_api.py` | [x] |
| 1.9 | Onboarding and profile | The 10 onboarding steps persist. Country codes are validated. Work authorization defaults to `unknown`. Daily targets default to 15/10/5 and are validated. | `tests/test_profile_api.py`, `src/test/Onboarding.test.tsx`, manual browser run | [x] |
| 1.10 | Secrets | Provider keys go to the keyring only. The API never returns them. All providers are disabled by default. | `tests/test_secrets.py` | [x] |
| 1.11 | Log redaction | Emails, phone numbers and keys are masked in log output. | `tests/test_logging.py` | [x] |
| 1.12 | Frontend | Onboarding wizard, profile, settings and dashboard render. Unit tests pass. Production build succeeds. | `npm test` (8 tests), `npm run build` | [x] |
| 1.13 | Private files outside Git | After a fictional onboarding run, every created file is under the data root and `git status` shows nothing new. | `tests/test_private_files.py`; manual browser run | [x] |
| 1.14 | Docs and scripts | README, CLAUDE.md, SECURITY, CONTRIBUTING and docs/*. Setup and start scripts for Windows and Unix exist. | Files present; `scripts/setup.ps1` run on Windows 11 | [x] |

### Not verified in Phase 1

* `scripts/setup.sh` and `start.sh` have not been run on macOS or Linux yet. CI covers the
  backend on all three OSes, and full install tests are Phase 8.
* gitleaks was not run locally (not installed on the development machine). It runs in CI
  and in pre-commit.
* Keyring storage was tested with an in-memory store, not the real OS keychain.

## Phase 2: Research engine (complete, 2026-12-15)

| # | Task | Acceptance criterion | Evidence | Status |
|---|---|---|---|---|
| 2.1 | Research task and result schemas | Versioned formats (`research_task.v1`, `research_result.v1`) with published JSON Schemas. Items need at least one evidence entry. Non-public or non-http URLs, `verified_email` claims, personal mailboxes, emails or phones without a supporting excerpt, phone numbers of people, contacts whose excerpt does not name them and future retrieval dates are rejected. | `tests/test_research_schemas.py`, `tests/test_exchange_files.py` | [x] |
| 2.2 | Normalization | URLs lose tracking parameters, fragments, `www.` and default ports; job-board ids are kept. Names ignore case, accents, punctuation and legal suffixes. | `tests/test_normalize.py` | [x] |
| 2.3 | Task generation (Cowork, Claude Code, manual) | Tasks contain only the profile fields their agent needs, never name, contact details, current country, work authorization or CV text. Files are written only to `<exchange>/tasks`, never overwritten. The prompt is self-contained. | `tests/test_research_tasks.py` | [x] |
| 2.4 | Agent instructions | Job Hunter, Client Hunter, Research Hunter, Company Researcher, Prospect Reviewer and Email Writer. Claude Code subagents (explicit tool lists) and a skill, plus separate Cowork instructions, are written to the exchange folder. | `tests/test_exchange_files.py` | [x] |
| 2.5 | Transactional JSON import | File-level errors import nothing and keep the run open. Invalid items are rejected with a reason; valid ones are kept. An unexpected error rolls back the whole file. A chat reply with a code block is accepted. | `tests/test_research_import.py` | [x] |
| 2.6 | Source evidence and deduplication | Every imported opportunity, organization, contact and contact channel has evidence with a source URL. Re-importing the same posting, under another URL format or another URL with the same fingerprint, creates no new records and counts a duplicate. A channel recorded for another owner is not re-linked. | `tests/test_research_import.py` | [x] |
| 2.7 | Results folder import and watcher | Valid files are imported and moved to `archive/imported`; broken or unknown files to `archive/failed`. The watcher is off by default and waits until a file stops changing. | `tests/test_results_folder.py` | [x] |
| 2.8 | Claude Code runner | WebSearch and WebFetch only, `dontAsk`, turn limit, timeout, one run at a time, daily cap, empty temporary folder, prompt on stdin, billing variables removed, refuses non-subscription logins, never runs a `.cmd` wrapper. A run left running when the app closed is failed at the next start, so it can be started again. | `tests/test_claude_runner.py` (fake process); real run, see below | [x] |
| 2.9 | Research and prospect API | Runs, prompts, paste import, folder import, Claude Code start and cancel, settings, summary, prospect list and details with evidence. | `tests/test_research_*.py`, `tests/test_demo_and_prospects.py` | [x] |
| 2.10 | Frontend | Research, run, Prospects and Prospect detail pages; research settings; dashboard counts. External links only for http(s). | `npm test` (13 tests), `npm run build`, manual browser run | [x] |
| 2.11 | Synthetic demo | One run per hunter with fictional data on reserved domains, including items that are rejected or deduplicated on purpose. Everything is labeled demo and removable. Nothing is written inside the repository. | `tests/test_demo_and_prospects.py`, `tests/test_private_files.py`, manual browser run | [x] |

### Real Claude Code run (2026-12-15)

Claude Code 2.1.287, Team plan, signed in with claude.ai, fictional profile, scratch data
folders, one job requested. All flags above were accepted, including `--restricted`,
`--json-schema` and `--max-turns`. The run took 11 turns and about 100 seconds and returned
one job opening with two evidence pages, an application URL and one published contact;
it passed validation and was imported. A first attempt with a 20-turn limit ended with exit
code 1 and no message: the CLI reports such errors as JSON on standard output, which the
runner now reads and shows (`test_cli_error_reported_on_stdout_is_shown`).

### Not verified in Phase 2

* Cowork was not run end to end: it has no API and needs the desktop app. The folder
  import it relies on is tested with files written the same way.
* Pasting a prompt into a real Claude chat was not tested; the paste import of a chat-style
  reply is.

## Phase 3: Contact intelligence (complete, 2026-12-16)

| # | Task | Acceptance criterion | Evidence | Status |
|---|---|---|---|---|
| 3.1 | SSRF-safe HTTP client | Private, loopback, link-local, multicast, IPv4-mapped and 6to4 addresses are refused at connect time, also when DNS returns a mix. Redirects to internal addresses are blocked. Credentials are dropped on cross-host redirects. Size cap, no cookies, per-host rate limit, identifying User-Agent. One retry for GET on connection reset, none for POST. | `tests/test_http_client.py` | [x] |
| 3.2 | robots.txt | RFC 9309 longest match, Allow wins ties, `*` and `$`, product-token group, `/robots.txt` always allowed. 4xx allows all; 5xx or unreachable disallows all and says why. Cached. | `tests/test_http_client.py`, `tests/test_websites.py` | [x] |
| 3.3 | Official website extraction | Contact and careers pages first, at most 6 pages, robots.txt at every hop, no redirects to other sites, no social networks or aggregators, no PDFs. Same-domain addresses only, no webmail, no mobile numbers, scripts never read. Role addresses become organizational, named ones professional. Every channel has evidence with an excerpt and a content hash. A second scan creates nothing. | `tests/test_websites.py`; live run below | [x] |
| 3.4 | Greenhouse and Lever | Jobs filtered by target countries (or remote) and keywords, HTML converted to text, posting page as evidence and application URL, Lever EU fallback, board names validated, re-import counts duplicates, adapter runs cannot be sent to Claude. | `tests/test_job_boards_and_cordis.py`; live run below | [x] |
| 3.5 | CORDIS | Never downloads; reads a zip the user put in `<data root>/imports/` into a local index. Only ongoing projects with a coordinator in the target countries. | `tests/test_job_boards_and_cordis.py`; live run below | [x] |
| 3.6 | Registers | Companies House (key as Basic user, not in the URL), Recherche d'entreprises and OpenAlex/ROR. Search stores nothing; the user picks the record. One record per organization. Only current directors' names and roles are stored. French objections and protected entries are honoured. An OpenAlex budget error blocks it locally until the next day. | `tests/test_registries.py`; live run below | [x] |
| 3.7 | Optional providers and hard stop | Hunter and Verifalia are off by default. The free balance is read before every call and the call is refused when it does not cover it. A provider quota error blocks further calls without new requests. Verifalia uses free credits only and a 5-minute retention. Hunter uses found addresses only, confirms them on the source page when website reading is on, and stores others as unverified. Your own limit per source is enforced. | `tests/test_providers.py`, `tests/test_websites.py` | [x] |
| 3.8 | Verification statuses | `not_checked`, `deliverable`, `risky`, `undeliverable`, `unknown`. Catch-all and accept-all are never deliverable. Only a deliverable check upgrades an unverified email. Demo data and non-email channels are never sent. Migration `1d13b41fc693` upgrades and downgrades. | `tests/test_providers.py`, `tests/test_migrations.py` | [x] |
| 3.9 | Credentials and settings | Keys go to the keychain under `provider/<source>/<field>`, never to files or responses. Unknown sources and fields are refused. Prospeo cannot be turned on and says why. | `tests/test_secrets.py` | [x] |
| 3.10 | API and frontend | Sources settings (on/off, keys, own limit, usage, free allowance check), CORDIS file panel, job board and CORDIS import on the Research page, organization tools (website, contact pages, register search and link, Hunter) and per-address checks on the prospect page. | `npm test` (18 tests), `npm run build`, manual browser run | [x] |
| 3.11 | Docs | [SOURCES.md](SOURCES.md) lists each source's endpoints, limits as read on 2026-12-15, what it receives and the decisions taken. | File present | [x] |

Backend: 222 tests pass, ruff clean.

### Live run (2026-12-16)

Fictional profile, scratch data folders (deleted afterwards), real public endpoints:

* One public Greenhouse board: 5 of 236 open jobs matched and were imported.
* One public Lever site: 5 of 100 open jobs matched and were imported.
* CORDIS Horizon Europe CSV zip (downloaded in a browser): index built with 24,628
  projects and 152,738 organization rows; a keyword search imported 5 ongoing projects in
  under a second, sharing one organization record between two projects.
* OpenAlex without a key: the coordinator of one project was found and linked to its ROR
  record.
* Recherche d'entreprises: a French research institute was found and linked; the register
  lists no executives for it, so no people were added.
* Official website of one university: 12 channels (an organizational email, business phone
  numbers and a careers page) read in 8 seconds. A second scan found the same 12 and created
  nothing.

This network reset some TLS connections at random (curl and plain httpx also failed about
half the time). That led to the GET retry and to a clearer message when robots.txt cannot
be read.

### Not verified in Phase 3

* Hunter, Verifalia and Companies House were not called live: no keys were available. Their
  adapters follow the official docs read on 2026-12-15 and are tested with recorded-format
  responses only.
* OpenAlex with a free key, and Lever's EU host, were tested only with mocked responses.
* Website extraction was run live on one site. Its rules are heuristics and will miss
  addresses on sites that render contact details with JavaScript.
* The real OS keychain is still untested (in-memory store in tests).


## Phase 4: Dashboard (complete, 2026-12-16)

| # | Task | Acceptance criterion | Evidence | Status |
|---|---|---|---|---|
| 4.1 | Transparent scoring | Five criteria with default weights 35/25/15/15/10. Every criterion has points and reasons, and the points add up to the total. Missing facts earn nothing and say so. Matching is literal and whole-word. Work authorization is used only as entered, and not for client work. Scored on import, on profile changes and on campaign changes. | `tests/test_scoring.py` | [x] |
| 4.2 | Campaign weights | Weights are whole numbers from 0 to 100 adding up to 100. Changing them rescores the campaign; `null` returns to the defaults. | `tests/test_scoring.py`, `tests/test_campaigns.py` | [x] |
| 4.3 | Campaign management | Create, edit, pause, archive and delete (only when empty). Names are unique regardless of case. Runs go to the chosen campaign and use its keywords, countries and daily target; paused, archived or wrong-kind campaigns are refused. Without a choice, the oldest active campaign of the kind is used, also after a rename. Statistics per campaign. | `tests/test_campaigns.py` | [x] |
| 4.4 | Prospect management | Filters by campaign, kind, status, country, source, remote policy, minimum score and published contact; sorting by date, score, deadline, posting date and organization; literal text search including notes. Status changes are recorded in the timeline; notes are saved and cleared; bulk status changes. Invalid filters are refused. | `tests/test_prospect_management.py` | [x] |
| 4.5 | Research history | Filters by campaign, status, agent and demo data, with paging and campaign names. | `tests/test_history_and_exports.py` | [x] |
| 4.6 | Evidence inspection | Every evidence row says what it supports and links to its prospect; filters by text, source type, run and prospect. | `tests/test_history_and_exports.py` | [x] |
| 4.7 | CSV and JSON export | Same filters as the list. CSV cells cannot become formulas, and the CSV contains no email addresses. JSON contains full details with evidence and scores. Downloads need the request header and are not cached. | `tests/test_history_and_exports.py` | [x] |
| 4.8 | Profile editing | Every profile field can be edited; only changed fields are sent; scored fields trigger a recalculation. | `npm test` (`Phase4.test.tsx`) | [x] |
| 4.9 | Frontend | Campaigns, Prospects, prospect detail (status, notes, score explanation, timeline), History and Evidence pages, campaign choice for research runs. | `npm test` (26 tests), `npm run build`, manual browser run with the demo data | [x] |
| 4.10 | Screenshots | Four screenshots in `docs/screenshots/`, made with the synthetic demo only, PNG files without metadata. | Files present; checked by eye | [x] |

Backend: 354 tests pass, ruff clean. Frontend: 26 tests pass, build succeeds.

### Not verified in Phase 4

* Scores were checked against the demo data and the tests. How useful they are on real
  results will only show in the Phase 9 benchmark.
* Performance with many thousands of prospects was not measured. Rescoring runs in the
  request; a large database may make profile saves slow.
* Exports were opened in a CSV reader in tests, not in Excel, LibreOffice or Numbers.

## Phase 5: Outreach (complete, 2026-12-21)

| # | Task | Acceptance criterion | Evidence | Status |
|---|---|---|---|---|
| 5.1 | Channel eligibility | Only addresses published by the organization and application pages can get a draft; application pages only for applications. Phones, provider-reported addresses and undeliverable addresses never do. The result is per channel, with reasons, and separate from the score. | `tests/test_outreach.py` | [x] |
| 5.2 | Country rules | Twelve default rules with official sources, overridable per country and validated. Client messages need the recipient's and the sender's rule; the stricter wins; consent, review, a missing rule or a missing country means no draft. The UK rule needs an active Companies House company that is not a limited partnership. Required content (name, opt-out, postal address, source, ad notice) comes from the rules, and a missing name or postal address blocks the draft. | `tests/test_outreach.py` | [x] |
| 5.3 | Do-not-contact list and duplicates | Addresses, domains (with subdomains) and organizations block drafts. No second message to a channel for the same prospect; one open draft per channel; a client cooldown per organization (90 days by default, configurable). Rules, list and profile changes re-check every prospect. | `tests/test_outreach.py` | [x] |
| 5.4 | Drafts | Template drafts use only stored facts. Lifecycle: review, approve, export, mark as sent, discard; edits reset the review; the check runs again at every step. The closing block is built from the profile and rules. The `.eml` file has only `To`, `Subject` (no line breaks) and `X-Unsent`, and is not cached. Sent drafts are kept and add an activity and a status change. | `tests/test_outreach.py` | [x] |
| 5.5 | Email Writer | Draft tasks contain no addresses (also removed from excerpts), name, contact details, country or CV. Results with addresses, placeholders, unknown links, unknown evidence, another task id or extra fields are rejected. Claude Code runs it with no tools and at most three turns. Cowork gets the task and result schemas. | `tests/test_claude_drafts.py` | [x] |
| 5.6 | Tracking and analytics | Timeline entries for applications, messages, replies, interviews and notes, only in the past, with status changes. Follow-up reminders that are only shown, never sent. Tracker list with overdue reminders; funnel per campaign and source, weekly counts and draft counts; demo data left out unless asked; removing the demo removes its drafts and list entries. | `tests/test_tracking.py` | [x] |
| 5.7 | Migration | New columns and the `email_writer` agent value upgrade and downgrade cleanly; every enum CHECK constraint matches the models. | `tests/test_migrations.py` | [x] |
| 5.8 | Frontend | Outreach section on the prospect page, Drafts list and editor, Tracker, Analytics, outreach rules and do-not-contact list in Settings, signature and postal address in Profile, draft runs on the run page. | `npm test` (`Phase5.test.tsx`, 33 tests), `npm run build`, manual browser run with the demo data | [x] |
| 5.9 | Docs | [OUTREACH.md](OUTREACH.md) with the rules, sources and a "not legal advice" notice; README, ARCHITECTURE, PRIVACY and ROADMAP updated. | Files present | [x] |

Backend: 383 tests pass, ruff clean. Frontend: 33 tests pass, build succeeds.

### Fixed during the browser run

* The app page (`index.html`) is now sent with `Cache-Control: no-cache`, so a browser
  never keeps showing an older build after an update (`tests/test_security.py`).
* Template wording, rule editing in place, entry types on the timeline.

### Not verified in Phase 5

* The default rules were read from official pages on 2026-12-21. Some official sites could
  not be read by the research tools (the UK ICO, CRTC, ACMA, the Irish Statute Book, the
  Dutch data protection authority, some Garante pages), so those rules rest on the other
  sources listed, and Belgium's economy ministry page was not read. They are not legal
  advice.
* No real Claude session wrote a draft yet: the Email Writer was tested with fixed results
  and a fake CLI.
* `.eml` files were checked by parsing them, not by opening them in Outlook, Thunderbird or
  Apple Mail.
* Optional mailbox integrations (creating drafts in Gmail or Outlook) are not built.

## Phase 6: Tailored résumés (complete, 2026-12-22)

| # | Task | Acceptance criterion | Evidence | Status |
|---|---|---|---|---|
| 6.1 | Fact bank | Facts can be imported from the CV, GitHub and pasted text, approved, edited and deleted. Entries and statements keep their source, excerpt and status; only approved statements of approved entries are usable; approving one approves nothing else; statements are limited to 500 characters; duplicates are refused; a re-import never duplicates a fact, never changes an approved or edited fact and does not suggest a rejected fact again; importer data is sanitized. Manual entries are approved at once. Approved facts can be edited, rejected or deleted (with a confirmation); rejected facts are listed under "Show rejected" and can be restored, and adding a rejected fact again by hand is refused with a pointer to it. Demo facts are marked and kept apart from real ones. | `tests/test_facts.py`, `tests/test_facts_api.py`, `tests/test_fact_imports.py`, `Phase6.test.tsx` | [x] |
| 6.2 | CV, GitHub and portfolio imports | The CV is split in English, French and German. Lines with an email address, a phone number (international or national), a LinkedIn address or a `mailto:` link are dropped from the CV, the portfolio text and GitHub descriptions and READMEs. GitHub is read only on `api.github.com`, without a token; usernames are validated, forks and archived repositories are marked, the README is capped, and the import stops at `X-RateLimit-Remaining: 0` with the reset time and keeps what was imported. The portfolio text is limited to 50 KB, its URL is recorded and never fetched. | `tests/test_fact_imports.py`, `tests/test_facts_api.py` | [x] |
| 6.3 | Template | One `.tex` with optional `.cls`, `.sty` and images, with size, count and name limits and magic-byte checks; a refused upload keeps the old template; markers, defined commands and images are checked with line numbers; the starter snippet passes the check. | `tests/test_resume_template.py`, `tests/test_resume_api.py` | [x] |
| 6.4 | Rendering | Special characters are escaped, `\input` and `\write18` text is inert, control characters are removed, URLs must be http(s), entry fields come from the facts, and text outside the markers and its line endings are kept. | `tests/test_resume_latex.py` | [x] |
| 6.5 | Build | TeX Live and MiKTeX flags (no shell escape, no installer), restricted file access, no standard input, a 60-second limit, at most two runs, page counting, the temporary folder removed, the `.tex` and log kept on failure, a ZIP of the sources, and a real compile with accents (skipped when no engine is installed). | `tests/test_resume_build.py` | [x] |
| 6.6 | Posting re-check, requirements and selection | A deadline in the past refuses the résumé, and so does an HTTP 404 or 410 for the posting (also after a redirect); a page that cannot be read for another reason falls back to the stored text and needs confirmation; demo postings are never fetched; an unchanged hash reuses the copy and a changed one makes a new copy; robots.txt is honoured. Requirements, language and fact selection are local and deterministic; only statements that match a requirement are pre-selected, plus education entries. | `tests/test_resume_postings.py`, `tests/test_resume_requirements.py`, `tests/test_resume_selection.py` | [x] |
| 6.7 | Résumé Writer task and result checks | The task has only the selected approved facts of the résumé's kind (demo or real), task-local ids and no personal details; entries of kind `other` are left out; a selected fact with an email address or phone number stops the run. A result whose facts or entries changed after the run started fails the run, and education entries the result left out are kept without bullets. Results are rejected for another task, unknown or foreign facts, uncited text, numbers and technologies not in the cited facts, unapproved skills, contact details, links (including bare domains), national and international phone numbers, placeholders, backslashes, hidden characters, mixed-script words and broken limits. Valid results in English, French and German pass. Claude Code runs the writer with no tools and at most three turns. | `tests/test_resume_writer.py`, `tests/test_resume_checks.py` | [x] |
| 6.8 | Résumé lifecycle and API | `draft`, `approved`, `prepared` and `discarded`; editing returns to `draft`; a stale or failed result never overwrites edits; edits are validated against approved facts and a saved selection drops facts that are no longer approved; user-edited numbers, technologies and skills (also in the summary) are flagged; facts that were removed or rejected are flagged. Approval needs content, a confirmed posting and no open writer or reviewer run; approve and build re-check the content against the facts as they are now and refuse stale citations, Claude text the facts no longer back, unapproved entries and entries the template cannot show. A build over the page limit, with a template problem or a failed compile stays `approved` and shows the redacted engine log; without an engine the `.tex` is exported; a résumé edited during a build is never marked prepared. The `.tex` and ZIP download whenever a `.tex` was written, the PDF only while prepared; downloads need the header and are not cached. French and German résumés go from result to prepared with escaped `.tex`. | `tests/test_resumes.py`, `tests/test_resume_api.py`, `tests/test_resume_guards.py`, `tests/test_resume_checks.py` | [x] |
| 6.9 | Review run | The task has only the summary (`S1`), the bullets and their cited facts; an `unsupported` verdict blocks approval and building and `overstated` does not; an unsupported verdict that arrives after approval returns the résumé to `draft`; invalid, stale or incomplete results fail the run; any edit clears the review. | `tests/test_resume_review.py`, `tests/test_resume_guards.py` | [x] |
| 6.10 | Tracking, demo and deletion | A first preparation adds one timeline entry. "Application sent" can record the résumé version, only for the prospect's own, non-discarded résumés, and the timeline names it ("Résumé version N"). The demo adds fictional facts, a draft résumé and a template and removes them again; a template the user stored is kept. Deleting the profile removes the résumé folder. | `tests/test_tracking.py`, `tests/test_demo_and_prospects.py`, `tests/test_resume_template.py` | [x] |
| 6.11 | Migration | The four tables, `activities.resume_id` and the new enum values upgrade and downgrade cleanly, and every CHECK constraint matches the models. Table rebuilds run with foreign keys off and a foreign-key check afterwards, so links to research runs are kept. | `tests/test_migrations.py` | [x] |
| 6.12 | Frontend | Facts page with imports, approval, editing, deleting and restoring, résumé settings with the check and snippet, the Résumés list and editor (coverage, summary and bullets with their facts, edit and stale-fact flags, review gating, entry removal, education entries in the selection, build log and downloads), "Tailor résumé" on the prospect page, résumé runs on the run page, and the résumé choice on "Application sent". | `npm test` (`Phase6.test.tsx`, 59 tests in total), `npm run build` | [x] |
| 6.13 | Docs | [RESUME.md](RESUME.md); PRIVACY, ARCHITECTURE, DATABASE, SOURCES, ROADMAP and README updated. | Files present; `python scripts/privacy_audit.py` | [x] |

Backend: 669 tests pass, ruff clean. Frontend: 59 tests pass, build succeeds.

### Manual run (2026-12-22)

A fictional profile ("Alex Example") in a scratch data folder, the demo data, a pasted CV and
portfolio text, MiKTeX `pdflatex` as the engine and the demo template. A résumé was started
on the demo job, written through a manual run, approved, built (1 page, within the limit of
1) and logged on "Application sent" with the résumé chosen. A first result with an invented
number was rejected and failed its run; a valid one was imported. Removing the demo removed
its facts, résumés, outputs and template, and kept the facts imported from the CV and
portfolio text. The scratch folder was deleted afterwards.

### Not verified in Phase 6

* No real Claude session wrote or reviewed a résumé: the writer and reviewer were tested with
  fixed results and a fake CLI, and the manual run used a hand-made result.
* The posting re-check read the page in tests with a fake web only. In the manual run the
  demo posting could not be read and the stored text was used, as designed.
* The GitHub import was tested against a fake server only. The real allowance depends on your
  network and was not measured.
* Builds were compiled with `pdflatex` from MiKTeX on Windows. The TeX Live flags were tested
  with a fake engine, and `xelatex` and `lualatex` were never compiled.
* Real templates are different from the demo template. The check catches missing commands
  and markers, but a layout that overflows the page limit is only seen when you build.
* Tailored résumés were not compared with hand-written ones. Their quality depends on your
  facts and on Claude.

Known limits:

* CV lines in the form "Title, Organization" are not split: the whole line becomes the title.
* The result checks reject some valid text: "ASP.NET/MVC", "Socket.IO/…", "K8s" when the fact
  says "Kubernetes", "5µs", "p<200ms", and the French word "vue" (read as Vue.js).
* Characters that the engine cannot typeset (for example some symbols with `pdflatex`) make
  the build fail; the build log shows where.

### Final review of Phase 6 (2026-12-22)

A whole-branch review found the problems below. Each was fixed with a regression test.

| Finding | Fix | Check |
|---|---|---|
| Migrations that rebuild a table cleared links to research runs | Rebuilds run with foreign keys off, then a foreign-key check | `test_migrations.py` |
| Demo facts could reach a real résumé | Selection, writer and review tasks use only facts of the résumé's kind | `test_resume_guards.py` |
| Facts changed after writing were not checked again | Writer import, approve and build re-check the facts; stale citations are flagged | `test_resume_guards.py`, `test_resume_checks.py` |
| Approval while a run was open; a late unsupported verdict was ignored | Approve and build wait for open runs; an unsupported verdict returns the résumé to draft | `test_resume_guards.py` |
| An edit during a build could be marked prepared | The result is stored only if the résumé is unchanged | `test_resume_guards.py` |
| Degrees were dropped when Claude left them out | Education entries are kept and rendered | `test_resume_guards.py` |
| Contact details in portfolio or README facts could reach Claude | Contact lines are dropped on import; tasks refuse facts with contact details | `test_fact_imports.py`, `test_resume_guards.py` |
| The summary was not reviewed or editable | Reviewed as `S1`, editable and removable | `test_resume_review.py`, `Phase6.test.tsx` |
| A failed build hid its log and the `.tex` | Build log shown; `.tex` and ZIP offered whenever written | `test_resume_guards.py`, `Phase6.test.tsx` |
| Approved facts could not be edited or deleted; rejected facts were lost | Edit, reject, delete and restore on the Facts page | `test_facts_api.py`, `Phase6.test.tsx` |
| Résumés were written for postings that are gone | HTTP 404 or 410 refuses the résumé | `test_resume_postings.py`, `test_resume_api.py` |
| A run left running when the app closed blocked approval for good | Such runs are failed at the next start, and one without a process can be cancelled | `test_claude_runner.py`, `test_resume_guards.py` |

## Phase 7: Direct applications (built, live searches open, 2026-12-24)

Startups and professors to write to although no job is advertised.

| # | Task | Acceptance criterion | Evidence | Status |
|---|---|---|---|---|
| 7.1 | Data model and migration | Research groups point to their university, prospects keep the position and fields searched for, opportunities keep the growth sign or research work and the stated application policy, drafts keep the attached résumé and the warnings. The migration keeps existing rows, matches the models, and downgrades only when no startup or professor prospect is left. Stored values that cannot be read count as missing. | `tests/test_migrations.py`, `tests/test_models.py`, `tests/test_direct_schemas.py` | [x] |
| 7.2 | Startup Hunter and Professor Hunter | A run needs a position, and a target role (startups) or at least one research field (professors). It asks for 5 results by default and at most 10. The task has only the profile fields the agent needs, never name, contact details, current country, work authorization or profile summary, and names the startups and groups already known. Tasks of the other agents are unchanged. | `tests/test_direct_runs.py`, `tests/test_profile_api.py`, `tests/test_claude_runner.py` | [x] |
| 7.3 | Import of startups | Refused with a reason: no growth sign with a source, no date, older than 183 days or in the future, no website of their own, or no published way to reach them. A startup that is already stored is reported as a duplicate and only adds evidence, people and channels. Fields about an advertised job are dropped. People from LinkedIn are left out with a warning. A stated policy without a quote is dropped. A person found again under another spelling is the stored one only with the same address or page, and a newer title replaces the old one. | `tests/test_startup_import.py`, `tests/test_startup_flow.py` | [x] |
| 7.4 | Import of professors | Refused with a reason: no research work with a source, work older than the two years before this one, no official university page, no named professor or group leader, or a name that cannot be told apart from another one. Two professors of one university stay two prospects, and the same professor is stored once. So is a university whose websites are on several subdomains. | `tests/test_professor_import.py`, `tests/test_professor_identity.py`, `tests/test_identity.py`, `tests/test_professor_flow.py` | [x] |
| 7.5 | Who to write to | Titles in English, French and German and the kinds of address give one fixed order for startups, professors and clients. People with other roles, addresses of unknown owners and general addresses of a university are never suggested. Recruiters of other companies are not suggested either. A startup shows only the application page of its own result or the careers page that the website scan found. Clients keep their country rules, and job prospects keep their order. | `tests/test_contact_order.py`, `tests/test_direct_limits.py` | [x] |
| 7.6 | Limits | One open message per startup or group. A waiting period (90 days by default, can be turned off) after a sent message, also in other groups for whoever leads the group and for any personal address that was written to. Advertised jobs never wait. A stated policy leaves only the application page. The do-not-contact list covers a university with its groups, and a group whose leaders are listed. The limits are checked again when a draft is finished or a late result arrives. | `tests/test_direct_limits.py`, `tests/test_professor_identity.py` | [x] |
| 7.7 | Email text and warnings | A template for each position, a greeting without a gender or a guessed title, and warnings in three languages for sentences about an advertised job, about something read or about an attachment that is not there. Approval needs a confirmation, and every edit asks again. For every kind of prospect, a text that names or greets a listed person is refused, and their last name alone needs a confirmation. Only the version that was shown can be approved or saved. | `tests/test_direct_text.py`, `tests/test_named_in_text.py`, `tests/test_outreach.py`, `Phase5.test.tsx`, `Phase7.test.tsx` | [x] |
| 7.8 | Email Writer task | The task has only evidence about this startup or group. It has no email address, no phone number, no name of a listed person, and nothing about an advertised job or another group. In tasks for job, client and research prospects the names of listed people, email addresses and phone numbers are taken out of every text too. Dates and reference numbers stay. | `tests/test_direct_email_task.py`, `tests/test_dates_and_references.py`, `tests/test_listed_people.py` | [x] |
| 7.9 | Résumé in the email file | The newest prepared résumé that still fits the approved facts is selected, and others are not offered. The file carries the PDF and one line in the language of the draft. The export stops when the résumé changed, no longer fits the facts or was built again after the email was approved, or when its PDF is missing, damaged or larger than 5 MB. Drafts for jobs never get an attachment. The timeline records the résumé sent. | `tests/test_draft_attachments.py`, `tests/test_attached_resume.py` | [x] |
| 7.10 | Résumé without a posting | At most 4 pages of the startup or group are read, robots.txt and denied hosts are respected, and pages of other groups and lists of people are never used. With too little text the stored text is used, then the résumé is refused. Topics pre-select matching facts and are never facts themselves. The task has no email address, no phone number and no name of a listed person. | `tests/test_organization_copy.py`, `tests/test_direct_resumes.py` | [x] |
| 7.11 | Website scan and register | Contact pages with a message form are stored and used only for startups and professors. Research groups and startups on a shared site are not scanned. The register lookup of a group uses its university. | `tests/test_websites.py`, `tests/test_professor_import.py` | [x] |
| 7.12 | Scoring | Startups and professors have their own rules for relevance and freshness. Scores of job, client and research prospects are unchanged. | `tests/test_scoring.py` | [x] |
| 7.13 | Demo | One demo startup and one demo professor, and one refused item in each set, with a reason. Loading works without a target role and on the first day of a year. Starting a résumé or an email from them makes no network request. Removing the demo leaves no row in any table and no file. | `tests/test_demo_and_prospects.py` | [x] |
| 7.14 | Frontend | Search form with position and fields, the number of Claude runs of a full round, "Who to write to", growth sign and research, confirmation of marked sentences, choice of the résumé, waiting period in Settings, and both kinds in lists, filters and targets. | `npm test` (`Phase7.test.tsx`), `npm run build` | [x] |
| 7.15 | People on the do-not-contact list | For every kind of prospect: a listed person is blocked with all addresses, also under another spelling, a short form or any title, in an address stored without a name, and in one stored with the wrong person. No email greets or names them. Somebody with the same last name and another first name stays usable. A relative or namesake whose name can be the same is blocked until the entry is removed, which frees everything. Checked up to the email file, with the entry made before and after the import. | `tests/test_listed_people.py`, `tests/test_listed_names.py`, `tests/test_listed_addresses.py`, `tests/test_named_in_text.py`, `tests/test_identity.py` | [x] |
| 7.16 | Links in results | A link that a browser could read in another way than ProspectAI (backslash, spaces, invisible signs, user information, a host in disguise) is refused for every agent. Links stored before that break no page, list, draft, email file or export. | `tests/test_normalize.py`, `tests/test_stored_links.py` | [x] |
| 7.17 | Docs | OUTREACH, RESUME, PRIVACY, CLAUDE_SETUP, DATABASE, SCORING, SOURCES, ARCHITECTURE, ROADMAP and README updated. | Files present; `python scripts/privacy_audit.py` | [x] |

Backend: 5407 tests pass, ruff clean. Frontend: 195 tests pass, build succeeds.

Check in the running app (2026-12-24 and 2026-12-25): done by hand in a browser, on a test copy
with fictional data and prepared results instead of Claude. Seen to work: the search forms with
position and research fields, the order in "Who to write to", a draft from a template, the task for
Claude without the user's name or any address, a résumé built with pdflatex and attached to the
email file, the stop after a fact was corrected or the résumé was built again, the warning about a
missing attachment, the text for an application page, the waiting period after "I sent it", the
do-not-contact list with other spellings of a listed name, and the pages at phone width.

### Not verified in Phase 7

* No real search with Claude was run for startups or professors. The agents were tested with
  fixed results and a fake CLI only, so how many good results a run finds is not known.
* No real email and no real résumé was written by Claude for a startup or professor.
* The email file with the résumé was not opened in a mail program. Tests read it with Python's
  email parser only.
* Reading pages of startups and groups, for the website scan and for the copy a résumé is
  tailored to, was tested with a fake web only.
* Only what "Check in the running app" above names was looked at in a browser.
* That a startup is at most 10 years old and has fewer than 250 employees is asked of Claude. The
  import does not check it.
* The patterns that mark doubtful sentences were tested with example sentences. They can miss a
  sentence or mark a harmless one.
* The word lists for roles cover English, French and German. Other titles are listed as "Other".
* The legal basis in [OUTREACH.md](OUTREACH.md#why-the-country-rules-do-not-apply) is an
  interpretation and was not checked by a lawyer.

## Security review before the first public release (2026-12-16)

Three independent reviews covered the network and parsing code, the local API and files,
and the frontend, repository and dependencies. No critical or high findings. Everything
below was fixed and has a regression test.

| Finding | Fix | Check |
|---|---|---|
| Slow regular expressions on hostile input (robots.txt rules, email extraction, result parsing, log redaction, CV snippets) | Linear robots.txt matcher, bounded patterns, plain string search for result code blocks, input capped before slow steps | timing tests in `test_robots_and_parsing.py`, `test_result_parsing.py`, `test_logging.py`, `test_cv_extraction.py` |
| CV parsing blocked the server; PDF bombs | Upload runs in a worker thread; pypdf replaces PyMuPDF (AGPL) with 10 MB stream caps and no external decoder | `test_cv_upload.py` |
| Vite dev origin trusted in normal use | Only with `PROSPECTAI_DEV=1` | `test_security.py` |
| Profile deletion left data behind | Runs, task files and result files deleted; `secure_delete` and compaction | `test_profile_api.py` |
| Claude Code agent isolation | More denied hosts, per-user temp folder on Linux, every start counts toward the daily cap | `test_claude_runner.py` |
| Planted Claude Code settings in the exchange folder | Unknown `.claude/`, `.mcp.json` and `CLAUDE.local.md` files moved to quarantine at start | `test_exchange_files.py` |
| Unknown Hunter balance let calls through; two checks could both spend the last free credit | Unknown balance blocks the call; one lock per provider around check and call | `test_providers.py` |
| Unexpected parser and URL errors became HTTP 500; no total time limit; IPv6 translation prefixes | Mapped to blocked-URL errors, overall deadline, charset allowlist, embedded IPv4 checked | `test_http_client.py`, `test_robots_and_parsing.py` |
| Privacy audit skipped non-ASCII file names and UTF-16 files, missed national phone formats | NUL-separated paths, UTF-16 decoding, more patterns and file types, lockfile check | `test_privacy_audit.py` |
| CI supply chain | Actions pinned by SHA, no stored token, fixed gitleaks checksum, `npm audit` and `pip-audit` jobs, Dependabot | CI on GitHub |

Backend: 308 tests pass, ruff clean. Frontend: 18 tests pass, build succeeds.
`npm audit` and `pip-audit`: no known vulnerabilities. Remaining risks are listed under
"Known limitations" in [SECURITY.md](../SECURITY.md).
