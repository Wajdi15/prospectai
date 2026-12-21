# Privacy

## Principles

1. **Local by default.** ProspectAI has no server, account, cloud database or telemetry.
2. **Outside the repository.** All runtime data lives in the OS app-data folder, and the
   app refuses to use a folder inside the source code.
3. **Minimum sharing.** Claude only ever sees the exchange folder and the task text.
4. **No guessing.** Location, work authorization and contact details are never inferred.
5. **The user is in control.** Nothing is sent, published or submitted automatically.

## What is stored, and where

| Data | Location | Notes |
|---|---|---|
| Profile (skills, targets, countries) | SQLite in the data root | Only what you entered or approved |
| CV file | `<data root>/cv/` with a random file name | Replaced when you upload a new one, deleted with your profile |
| CV text | SQLite | Used for local skill suggestions |
| Optional API keys | OS keychain (service `ProspectAI`) | Never in files, logs or API responses |
| Logs | `<data root>/logs/` (rotating, 3 MB max) | Emails, phone numbers and keys are redacted |
| Backups | `<data root>/backups/` | Created only when you ask |
| Research tasks and results | Exchange root | The only place Claude can read or write |
| Source settings and your own limits | `<data root>/config/preferences.json` | Which sources are on; no keys |
| CORDIS file and index | `<data root>/imports/`, `<data root>/cache/` | A public dataset you downloaded |

## What Claude sees

When you run research, the task text is sent to Claude, along with whatever Claude finds on
the web. Anthropic processes it under your Claude account terms and privacy settings.
A task file (`<exchange>/tasks/<id>.json`) contains only what its agent needs:

| Agent | Profile fields in the task |
|---|---|
| Job Hunter | headline, skills, target roles, target industries, qualifications |
| Client Hunter, Company Researcher | headline, skills, services offered, target industries |
| Research Hunter | headline, skills, qualifications, target industries |

Every task also contains the target countries, your keywords, organization names you typed
(Company Researcher) and up to 100 already known opportunity URLs, so that Claude skips
them.

A task never contains your name, contact details, current country, work authorization, CV
file, CV text or profile summary (`tests/test_research_tasks.py` checks this). You can read
every task file before you run it.

## What public sources and providers see

Every source is off until you turn it on, and runs only when you click an action. Each one
receives only what its lookup needs (details in [SOURCES.md](SOURCES.md)):

| Source | Receives |
|---|---|
| Official websites | Ordinary page requests, identified as ProspectAI |
| Greenhouse, Lever | The board name you enter |
| OpenAlex, Companies House, Recherche d'entreprises | The organization name or number you look up |
| Hunter | The organization's domain, and addresses you ask it to check |
| Verifalia | Addresses you ask it to check (Verifalia is asked to delete results after 5 minutes) |
| CORDIS | Nothing: the file is read on your computer |

None of them receives your profile, CV, name or contact details. Demo data is never sent.

People from company registers: only the name and role of current directors are stored,
with the register page as evidence. Dates of birth, nationality and home addresses are not
stored. French companies that object to commercial prospecting
(`opposition_diffusion_commerciale`) are skipped, and protected entries are not read.

## Contacts and outreach

* Only **published professional** contact channels are recorded: official application pages,
  emails published by the organization, and business phone numbers. Private mobile numbers
  and personal email addresses are not collected.
* Emails are never guessed. A matching MX record is not treated as proof that a mailbox
  exists.
* Every channel keeps its source URL and the date it was checked.
* An address a provider reports but ProspectAI has not seen on the page itself is stored as
  an *unverified email*, never as published. A mailbox check by Hunter or Verifalia is the
  only way an address becomes *independently verified*.
* The do-not-contact list and country rules block drafts when contacting someone is
  inappropriate, or when eligibility is unknown. See [OUTREACH.md](OUTREACH.md).
* ProspectAI never sends messages. Drafts, the timeline, reminders and the do-not-contact
  list stay in the local database.
* Email Writer tasks for Claude contain no email addresses, and not your name, contact
  details, country, work authorization or CV. Your signature and postal address are added
  locally.

## Your controls

* **See:** Settings lists every folder. `prospectai paths` prints them.
* **Back up:** Settings → "Back up database now", or `prospectai backup`.
* **Delete:** Profile → "Delete profile and CV" removes your profile, CV file, campaign
  data and research history, including the task and result files in the exchange folder.
  Deleted rows are overwritten in the database file. Backups you made earlier are not
  changed: delete them from the backups folder. To remove everything, delete the folders
  listed by `prospectai paths`.
* **Export:** Prospects → "Export CSV" or "Export JSON", with the filters you set. The CSV
  leaves out email addresses and phone numbers. The JSON export contains everything about
  each prospect, including published contact channels and evidence. Both files go to your
  browser's downloads folder: handle them like the database itself.

## For contributors

Private data must never reach Git. Layers of protection:

1. Data lives outside the repo (primary measure, enforced at startup).
2. `.gitignore` blocks databases, CVs, exports and secrets.
3. `scripts/privacy_audit.py` scans for emails, phone numbers, home-folder paths, secrets
   and denylisted terms.
4. gitleaks runs in pre-commit and CI.
5. Tests and fixtures use fictional data only. CI uploads no artifacts.
