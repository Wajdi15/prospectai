# ProspectAI

**Local-first, open-source prospect research for software engineers, freelancers and
researchers.** It is inspired by Apollo.io, but it runs on your own computer and uses
your own Claude subscription. No API key is needed and no paid service is required.

> **Status: Phase 3 of 7 (contact intelligence).** Onboarding, local storage, research tasks
> for Cowork, Claude Code and manual chat, validated JSON import with evidence and
> deduplication, and optional public sources (job boards, registers, CORDIS, official
> websites) and free-tier providers work. A synthetic demo shows the whole flow. Scoring,
> campaigns and exports come in Phase 4. See [docs/ROADMAP.md](docs/ROADMAP.md) and
> [docs/PROGRESS.md](docs/PROGRESS.md).

## What ProspectAI does

ProspectAI helps you find and organize, with evidence for every item:

* software engineering **jobs**,
* potential **freelance clients**, and the founders and technical decision-makers behind them,
* **research positions** and PhD openings,
* **published, professional** contact channels (official application pages, published
  business emails).

The default daily goal is 30 qualified opportunities (15 jobs, 10 clients, 5 research), and
you can change it. **This is a target, not a promise.** What you actually get depends on
the openings that exist, the public sources available and your Claude usage limits.
ProspectAI never guarantees contacts, interviews or clients.

**It will never:**

* invent contacts, qualifications or opportunities (every record needs a source URL),
* guess email addresses, or collect private phone numbers and personal emails,
* send email (it writes drafts; you send them yourself),
* infer your location or work authorization,
* upload your data anywhere or collect telemetry.

## How it works

```
React UI ──► FastAPI on 127.0.0.1 ──► SQLite in your app-data folder
                    │
                    └──► exchange folder ◄──► Claude (Cowork, Claude Code CLI or manual chat)
```

Details are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Install

You need **Python 3.11+**, **Node.js 20+** and **Git**. Full instructions and
troubleshooting: [docs/INSTALLATION.md](docs/INSTALLATION.md).

**Windows (PowerShell)**

```powershell
git clone https://github.com/<owner>/prospectai.git
cd prospectai
.\scripts\setup.ps1
.\scripts\start.ps1
```

**macOS / Linux**

```bash
git clone https://github.com/<owner>/prospectai.git
cd prospectai
./scripts/setup.sh
./scripts/start.sh
```

The app opens at <http://127.0.0.1:8765>.

## Using Claude without an API key

ProspectAI does not need an Anthropic API key and never asks for one. Pick one of three
modes during onboarding:

| Mode | What you need | How it works |
|---|---|---|
| **Cowork** | Claude desktop app with Cowork on a plan that includes it | ProspectAI writes task files to a dedicated exchange folder. Cowork does the research and writes JSON back. You import the results, or let ProspectAI watch the folder. |
| **Claude Code** | The official `claude` CLI, signed in with your Claude subscription | When you click Run, ProspectAI starts the CLI with web search and web fetch only, a time limit, a turn limit and a daily cap. It removes `ANTHROPIC_API_KEY` and other billing variables from the CLI's environment so API billing is never used. |
| **Manual chat** | Any Claude chat | Copy a generated prompt, then paste or upload the JSON answer. |

Setup steps: [docs/CLAUDE_SETUP.md](docs/CLAUDE_SETUP.md).

### Subscription requirements and usage limits

* Cowork and Claude Code are features of paid Claude plans. Which plans include them can
  change, so check Anthropic's current plan page.
* Claude subscriptions have usage limits that reset over time and are shared between
  Claude chat, Claude Code and Cowork. A large daily target can use up your allowance.
  ProspectAI cannot raise these limits and never turns on paid extra usage.
* No unofficial APIs, session-cookie extraction or reverse-engineered endpoints are used.
* Anthropic says subscription plans assume ordinary, individual use of Claude Code. The
  Claude Code mode is optional and runs only when you click Run; see
  [docs/CLAUDE_SETUP.md](docs/CLAUDE_SETUP.md#mode-b-claude-code-cli-optional).

### Trying it without Claude

On the Research page, **Load synthetic demo** runs the whole workflow (task file, result
file, validation, import, deduplication) with fictional organizations on `example.com`,
`example.org` and `example.net`. Some demo items are rejected on purpose, to show the
checks. Demo records are labeled everywhere and **Remove demo data** deletes them.

## Where your data is stored

Everything stays on your computer, **outside this repository**:

| OS | Private data | Claude exchange folder |
|---|---|---|
| Windows | `%LOCALAPPDATA%\ProspectAI` | `%LOCALAPPDATA%\ProspectAI-Exchange` |
| macOS | `~/Library/Application Support/ProspectAI` | `~/Library/Application Support/ProspectAI-Exchange` |
| Linux | `~/.local/share/ProspectAI` | `~/.local/share/ProspectAI-Exchange` |

Run `prospectai paths` to see the exact folders. Optional API keys go to your OS keychain
(Windows Credential Manager, macOS Keychain or Secret Service). You can back up the database
from Settings or with `prospectai backup`. Deleting your profile also deletes your CV.

## Public sources and optional providers

Every source is **off by default**. You turn each one on in Settings, and it runs only when
you click an action. Details, limits and what each one receives are in
[docs/SOURCES.md](docs/SOURCES.md).

* **Public sources, no key:** Greenhouse and Lever job boards, OpenAlex/ROR, CORDIS (from a
  file you download yourself), the French Recherche d'entreprises API, and official company
  and university websites.
* **Free key:** UK Companies House.
* **Optional contact providers (free tiers only):** Hunter and Verifalia. ProspectAI asks
  each one how much free allowance is left before every call and stops when it is used up;
  it never spends paid credits. Prospeo is not supported, because its API returns addresses
  without the page they were published on.

ProspectAI follows robots.txt, terms of use and rate limits. It never reads social networks
or job aggregators, and never bypasses logins, CAPTCHAs or anti-bot protection. Free quotas
are never hardcoded; you can also set your own limit per source.

## Privacy limitations

* ProspectAI stores data locally, but **anything you share with Claude is processed
  remotely by Anthropic** under your Claude account terms. Task files contain only the
  minimum professional context a task needs. Your CV file and database are never given
  to Claude.
* Other programs running under your OS user account can read your data folder, just as
  they can read any of your files.
* See [docs/PRIVACY.md](docs/PRIVACY.md).

## Screenshots

Screenshots will be added in Phase 4, made with synthetic demo data only. Demo records are
always labeled "Demo data (fictional)" in the UI.

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md). Never commit personal data:
use fictional people such as "Alex Example" and `example.com` addresses. Report security
issues as described in [SECURITY.md](SECURITY.md).

## License

ProspectAI is released under the [MIT License](LICENSE).

Third-party note: PDF text extraction uses **PyMuPDF**, which is licensed under AGPL-3.0 (or a
commercial license from Artifex). ProspectAI does not include PyMuPDF. It is installed as a
separate dependency. If you redistribute a bundle that includes PyMuPDF, the AGPL terms apply
to that bundle.
