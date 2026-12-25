# Roadmap

One phase at a time. A phase is done only when its acceptance criteria pass
([PROGRESS.md](PROGRESS.md)).

## Phase 1: Foundation ✅

Project setup, Git security, app-data directories, database models and migrations, minimal
backend and frontend, onboarding and local profile management.

## Phase 2: Research engine ✅

* Versioned JSON schemas for research tasks and results (jobs, clients, research).
* Task generation for Cowork (exchange folder), Claude Code (CLI) and manual chat (prompt).
* Agent instructions: Job Hunter, Client Hunter, Research Hunter, Company Researcher,
  Prospect Reviewer, Email Writer. Claude Code subagents and skills, plus separate Cowork
  instructions.
* Transactional JSON import with schema validation, mandatory evidence, normalization and
  deduplication.
* Optional folder watcher for `<exchange>/results`.
* Claude Code runner: restricted tools, timeout, turn limit, no API key in the environment.
* Demo workflow with synthetic data, clearly labeled as demo.

## Phase 3: Contact intelligence ✅

* Adapters for public sources: Greenhouse, Lever, OpenAlex/ROR, CORDIS (from a file you
  download), Companies House, the French Recherche d'entreprises API, and official websites
  (robots.txt, page limits, no social networks or job aggregators).
* An SSRF-safe HTTP client with rate limits, size limits and safe redirects.
* Optional providers Hunter and Verifalia, disabled by default, with the remaining free
  allowance read before every call and a hard stop. Prospeo is not supported (see
  [SOURCES.md](SOURCES.md)).
* Verification statuses and evidence for every contact channel.

## Phase 4: Dashboard ✅

* Campaign management: create, edit, pause, archive; research runs go to a chosen campaign.
* Transparent scoring (default weights 35/25/15/15/10, overridable per campaign) with an
  explanation for every point ([SCORING.md](SCORING.md)).
* Prospect list with filters, search, sorting, statuses, notes, bulk status changes and a
  timeline.
* Evidence inspection, research history, CSV and JSON export, full profile editing.
* Screenshots made with synthetic data.

## Phase 5: Outreach ✅

* A contact check for every published channel, separate from the score: channel type,
  do-not-contact list, no second message, client cooldown, and configurable country rules
  for client messages with official sources ([OUTREACH.md](OUTREACH.md)).
* Individual drafts from a template or from the Email Writer (no tools, checked locally),
  with review, copy, `.eml` export and "mark as sent". No automatic or bulk sending.
* Application tracker with timeline entries and follow-up reminders, and an analytics page.
* Optional email integrations (drafts in your own mailbox with your permission) are not
  built: copying and `.eml` files cover the workflow without giving ProspectAI mail
  access.

## Phase 6: Tailored résumés ✅

* A fact bank of jobs, projects, degrees and achievements, imported as suggestions from your
  CV, your public GitHub repositories (no token, allowance read from the response headers),
  pasted portfolio text or by hand, and used only once you approve them
  ([RESUME.md](RESUME.md)).
* Your own LaTeX template with marked blocks, checked on upload and before every build, and
  built with your local TeX engine (MiKTeX or TeX Live, shell escape off, page limit 1 to 3).
  Without an engine you download the `.tex` and the template files.
* A posting re-check, requirements, language and fact selection computed locally, then a
  Résumé Writer run in your Claude mode (no tools) whose result is checked locally: every
  bullet cites facts, and numbers and technologies must come from them.
* An optional Résumé Reviewer run whose "unsupported" verdicts block approval, an editor
  with the facts behind each bullet, a timeline entry when a résumé is prepared, and the
  résumé version recorded on "Application sent". ProspectAI never submits an application.

## Phase 7: Direct applications (current)

Built, live searches open: no real search for startups or professors has been run yet
([PROGRESS.md](PROGRESS.md)).

* Two agents, Startup Hunter and Professor Hunter, that look for young companies with a recent
  growth sign and for professors with recent research work, although no job is advertised.
* **Who to write to**: the published contacts in a fixed order, for startups, professors and
  clients ([OUTREACH.md](OUTREACH.md#who-to-write-to)).
* Limits for these messages: one person at a time, a waiting period after a message, and a
  do-not-contact list that also covers people, research groups and their leaders.
* One email and one résumé per prospect, tailored to what the organization publishes about its
  work. The email file can carry the résumé PDF. Sentences that may be untrue must be confirmed
  before approval.

## Phase 8: Production readiness

Unit, integration and Playwright end-to-end tests, security review (including a per-launch
API token), documentation pass, and install tests on Windows, macOS and Linux.

## Phase 9: Benchmark and release

A 14-day measurement of relevance, duplicates, evidence quality and contact availability.
Claude usage limits observed in practice. Honest results documented, then the public GitHub
release, after a privacy audit and explicit approval.
