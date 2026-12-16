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

## Phase 4: Dashboard ✅ (current)

* Campaign management: create, edit, pause, archive; research runs go to a chosen campaign.
* Transparent scoring (default weights 35/25/15/15/10, overridable per campaign) with an
  explanation for every point ([SCORING.md](SCORING.md)).
* Prospect list with filters, search, sorting, statuses, notes, bulk status changes and a
  timeline.
* Evidence inspection, research history, CSV and JSON export, full profile editing.
* Screenshots made with synthetic data.

## Phase 5: Outreach

Individual drafts based on verified evidence and the approved profile, copying or exporting
as `.eml`, application tracking, a suppression list, duplicate prevention, and
jurisdiction-specific eligibility rules. No automatic or bulk sending.

## Phase 6: Production readiness

Unit, integration and Playwright end-to-end tests, security review (including a per-launch
API token), documentation pass, and install tests on Windows, macOS and Linux.

## Phase 7: Benchmark and release

A 14-day measurement of relevance, duplicates, evidence quality and contact availability.
Claude usage limits observed in practice. Honest results documented, then the public GitHub
release, after a privacy audit and explicit approval.
