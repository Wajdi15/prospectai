# ProspectAI

[![CI](https://github.com/Wajdi15/prospectai/actions/workflows/ci.yml/badge.svg)](https://github.com/Wajdi15/prospectai/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Local-first, open-source prospect research for software engineers, freelancers and
researchers.** ProspectAI finds jobs, freelance clients, decision-makers, research positions,
and startups and professors to write to, and keeps the evidence for every one of them. It runs
on your own computer and uses your own Claude subscription: no API key, no cloud database, no
paid service.

> **Status: Phase 7 of 9 (direct applications: built, live searches open).** Onboarding,
> research with Claude (Cowork, Claude Code or manual chat), validated import with evidence,
> public sources, optional free-tier providers, campaigns, explained scores, filters, evidence
> inspection, CSV/JSON export, individual drafts with contact eligibility checks, application
> tracking and analytics, and checked tailored résumés in your own LaTeX design work. The
> search for startups and professors is built and tested with fixed data, but no real search
> has been run yet. End-to-end and install tests come in Phase 8. See
> [docs/ROADMAP.md](docs/ROADMAP.md) and [docs/PROGRESS.md](docs/PROGRESS.md).

## Contents

* [What it does](#what-it-does)
* [Screenshots](#screenshots)
* [Quick start](#quick-start)
* [Using Claude without an API key](#using-claude-without-an-api-key)
* [Where your data is stored](#where-your-data-is-stored)
* [Public sources and optional providers](#public-sources-and-optional-providers)
* [Privacy limitations](#privacy-limitations)
* [Development](#development)
* [Documentation](#documentation)
* [Contributing](#contributing) · [License](#license)

## What it does

ProspectAI helps you find and organize, with a source URL for every item:

* software engineering **jobs**,
* potential **freelance clients**, and the founders and technical decision-makers behind them,
* **research positions** and PhD openings,
* **startups** with a recent growth sign and **professors** with recent research work, to write
  to although no job is advertised,
* **published, professional** contact channels: official application pages, published
  business emails and business phone numbers.

You set a daily goal during onboarding (40 by default: 15 jobs, 10 clients, 5 research, 5
startups, 5 professors).
**It is a target, not a promise.** What you get depends on the openings that exist, the
sources you turn on and your Claude usage limits. ProspectAI never guarantees contacts,
interviews or clients.

**ProspectAI will never:**

* invent contacts, qualifications or opportunities (every record needs evidence),
* guess email addresses, or collect private phone numbers and personal emails,
* send email, send in bulk, use BCC or follow up automatically (it writes one draft at a
  time; you send it yourself),
* infer your location or work authorization,
* upload your data anywhere or collect telemetry.

### How it works

* A React page in your browser talks to a FastAPI server that listens only on `127.0.0.1`.
* The server keeps everything in a SQLite database in your app-data folder.
* Claude (Cowork, the Claude Code CLI or manual chat) exchanges task and result files with
  ProspectAI through a separate exchange folder.
* Public sources you turned on (job boards, registers, official websites) are read by the
  server itself.

Everything Claude or a website returns is treated as untrusted data and checked against a
schema before it is stored. Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

### Working with prospects

* **Campaigns** keep separate searches apart, each with its own countries, keywords, daily
  target and scoring weights.
* **Scores out of 100** come from fixed rules and explain every point: fit 35, relevance
  25, evidence quality 15, location and eligibility 15, freshness 10 by default. See
  [docs/SCORING.md](docs/SCORING.md).
* **Filters and search** by campaign, type, status, country, score, source and published
  contacts; statuses, private notes and a timeline for each prospect.
* **Evidence** for every opportunity, person and channel, with the source page, the
  copied excerpt and the date it was read. **Research history** shows what each run
  imported and rejected, and why.
* **Exports**: a CSV tracking sheet (without email addresses or phone numbers) and a
  complete JSON export with all evidence.

### Outreach

* **A contact check for every published channel**, separate from the score: phones,
  addresses not seen on the organization's own pages and your do-not-contact list never
  get a draft, and nobody gets a second message for the same prospect.
* **Country rules for client messages**, for the recipient's country and yours, with
  official sources. Consent required or unclear means no draft. The defaults are not legal
  advice and can be changed in Settings.
* **Drafts** from a template filled in with stored facts, or written by Claude (with no
  tools, and checked before they are saved). You review, copy or download an `.eml` file,
  send it yourself and mark it as sent.
* **Startups and professors**: one ordered list of who to write to, one person at a time, and a
  waiting period after each message. Sentences that may be untrue must be confirmed before you
  approve, and the email file can carry your résumé.
* **Tracker and analytics**: replies, interviews, follow-up reminders (never sent
  automatically) and how many prospects reached each stage.

See [docs/OUTREACH.md](docs/OUTREACH.md).

### Tailored résumés

* **A fact bank you approve.** Import suggestions from your CV, your public GitHub
  repositories (no token) or pasted portfolio text, or type them. Only facts you approved
  are ever used, and each one keeps its source.
* **Your own LaTeX design.** Upload your template and mark the blocks ProspectAI may fill
  (summary, experience, projects, skills, education). Everything else in it is left alone,
  and the text is escaped so it can never run as LaTeX.
* **Tailored to one posting.** ProspectAI re-reads the posting, lists its requirements,
  picks the language (English, French or German) and pre-selects the matching facts. Claude,
  in your Claude mode with no tools, rewrites them as bullets that each cite their facts. It
  receives only the selected facts, never your name, contact details or CV, and never
  writes LaTeX.
* **Or to a startup or research group.** Without a posting, ProspectAI reads up to 4 of their
  public pages and uses the topics it finds there. The same checks apply.
* **Checked before you see it.** Numbers and technologies must come from the cited facts;
  contact details, links and placeholders are rejected. An optional second Claude run
  reviews each bullet against its facts, and "unsupported" blocks approval.
* **You stay in control.** Edit, approve and build with your local MiKTeX or TeX Live (shell
  escape off, a page limit of 1 to 3), or download the `.tex` when no engine is installed.
  Log "Application sent" with the version you used. ProspectAI never submits an
  application.

See [docs/RESUME.md](docs/RESUME.md).

## Screenshots

All data in these screenshots is the built-in synthetic demo: the organizations, people and
pages do not exist.

| | |
|---|---|
| ![Prospect list with filters and scores](docs/screenshots/prospects.png) | ![A prospect with its score explanation](docs/screenshots/prospect-detail.png) |
| ![Campaigns with statistics](docs/screenshots/campaigns.png) | ![Evidence for every record](docs/screenshots/evidence.png) |

## Quick start

You need **Python 3.11+**, **Node.js 20+** and **Git**. Full instructions and
troubleshooting: [docs/INSTALLATION.md](docs/INSTALLATION.md).

**Windows (PowerShell)**

```powershell
git clone https://github.com/Wajdi15/prospectai.git
cd prospectai
.\scripts\setup.ps1
.\scripts\start.ps1
```

**macOS / Linux**

```bash
git clone https://github.com/Wajdi15/prospectai.git
cd prospectai
./scripts/setup.sh
./scripts/start.sh
```

The app opens at <http://127.0.0.1:8765> and only listens on your own computer.

**Try it without Claude:** on the Research page, **Load synthetic demo** runs the whole
workflow with fictional organizations on `example.com`, `example.org` and `example.net`.
Some demo items are rejected on purpose, to show the checks. Demo records are labeled
everywhere, and **Remove demo data** deletes them.

## Using Claude without an API key

ProspectAI does not need an Anthropic API key and never asks for one. Pick one of three
modes during onboarding:

| Mode | What you need | How it works |
|---|---|---|
| **Cowork** | Claude desktop app with Cowork on a plan that includes it | ProspectAI writes task files to a dedicated exchange folder. Cowork does the research and writes JSON back. You import the results, or let ProspectAI watch the folder. |
| **Claude Code** | The official `claude` CLI, signed in with your Claude subscription | When you click Run, ProspectAI starts the CLI with web search and web fetch only, a time limit, a turn limit and a daily cap. It removes `ANTHROPIC_API_KEY` and other billing variables from the CLI's environment, so API billing is never used. |
| **Manual chat** | Any Claude chat | Copy a generated prompt, then paste or upload the JSON answer. |

Setup steps: [docs/CLAUDE_SETUP.md](docs/CLAUDE_SETUP.md).

* Cowork and Claude Code are features of paid Claude plans. Which plans include them can
  change, so check Anthropic's current plan page.
* Claude subscriptions have usage limits that reset over time and are shared between
  Claude chat, Claude Code and Cowork. A large daily target can use up your allowance.
  ProspectAI cannot raise these limits and never turns on paid extra usage.
* No unofficial APIs, session-cookie extraction or reverse-engineered endpoints are used.
* Anthropic says subscription plans assume ordinary, individual use of Claude Code. The
  Claude Code mode is optional and runs only when you click Run; see
  [docs/CLAUDE_SETUP.md](docs/CLAUDE_SETUP.md#mode-b-claude-code-cli-optional).

## Where your data is stored

Everything stays on your computer, **outside this repository**:

| OS | Private data | Claude exchange folder |
|---|---|---|
| Windows | `%LOCALAPPDATA%\ProspectAI` | `%LOCALAPPDATA%\ProspectAI-Exchange` |
| macOS | `~/Library/Application Support/ProspectAI` | `~/Library/Application Support/ProspectAI-Exchange` |
| Linux | `~/.local/share/ProspectAI` | `~/.local/share/ProspectAI-Exchange` |

Run `prospectai paths` to see the exact folders. Optional API keys go to your OS keychain
(Windows Credential Manager, macOS Keychain or Secret Service), never to files. You can back
up the database from Settings or with `prospectai backup`. Deleting your profile also
deletes your CV.

## Public sources and optional providers

Every source is **off by default**. You turn each one on in Settings, and it runs only when
you click an action. Limits and what each one receives: [docs/SOURCES.md](docs/SOURCES.md).

| Kind | Sources |
|---|---|
| Public, no key | Greenhouse and Lever job boards, OpenAlex/ROR, CORDIS (from a file you download yourself), the French Recherche d'entreprises API, official company and university websites, and GitHub (only your own public repositories, to suggest résumé facts) |
| Public, free key | UK Companies House |
| Contact providers, free tiers only | Hunter, Verifalia |

* ProspectAI asks each provider how much free allowance is left before every call, stops
  when it is used up and never spends paid credits. Free quotas are never hardcoded, and
  you can set your own lower limit per source.
* It follows robots.txt, terms of use and rate limits. It never reads social networks or
  job aggregators, and never bypasses logins, CAPTCHAs or anti-bot protection.
* Prospeo is not supported: its API returns addresses without the page they were
  published on.

## Privacy limitations

* ProspectAI stores data locally, but **anything you share with Claude is processed
  remotely by Anthropic** under your Claude account terms. Task files contain only the
  minimum professional context a task needs. Your CV file and database are never given
  to Claude. A résumé task contains the facts you selected for that résumé (including
  employers and dates), not your name or contact details.
* Sources and providers you turn on receive what [docs/SOURCES.md](docs/SOURCES.md) lists
  for each one (for example, a company domain for Hunter).
* Other programs running under your OS user account can read your data folder, just as
  they can read any of your files.
* More: [docs/PRIVACY.md](docs/PRIVACY.md).

## Development

```bash
# backend (from backend/, with the virtual environment active)
pytest
ruff check . && ruff format --check .

# frontend (from frontend/)
npm test
npm run build        # also type-checks
npm run dev          # http://127.0.0.1:5173; start the backend with PROSPECTAI_DEV=1

# repository
python scripts/privacy_audit.py
```

Install the pre-commit hooks once with `pip install pre-commit && pre-commit install`. They
run gitleaks, ruff and the privacy audit before every commit. Contributor rules for humans
and coding agents are in [CLAUDE.md](CLAUDE.md).

## Documentation

| Document | Contents |
|---|---|
| [INSTALLATION.md](docs/INSTALLATION.md) | Setup on Windows, macOS and Linux, troubleshooting |
| [CLAUDE_SETUP.md](docs/CLAUDE_SETUP.md) | Connecting Cowork, Claude Code or manual chat |
| [SOURCES.md](docs/SOURCES.md) | Every public source and provider, its limits and what it receives |
| [SCORING.md](docs/SCORING.md) | Every scoring rule, with the default weights |
| [OUTREACH.md](docs/OUTREACH.md) | Contact checks, who to write to, country rules, drafts and tracking |
| [RESUME.md](docs/RESUME.md) | Fact bank, LaTeX template, tailored résumés and what Claude receives |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | Layers, data flow and design decisions |
| [DATABASE.md](docs/DATABASE.md) | Tables and migrations |
| [PRIVACY.md](docs/PRIVACY.md) | What is stored, where, and who sees it |
| [SECURITY.md](SECURITY.md) | Threat model and how to report a vulnerability |
| [ROADMAP.md](docs/ROADMAP.md) · [PROGRESS.md](docs/PROGRESS.md) | Phases and verified progress |

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md). Never commit personal
data: use fictional people such as "Alex Example" and `example.com` addresses. Report
security issues as described in [SECURITY.md](SECURITY.md).

## License

ProspectAI is released under the [MIT License](LICENSE).

ProspectAI is an independent project. It is not affiliated with or endorsed by Anthropic,
Apollo.io or any of the sources and providers it can connect to.
