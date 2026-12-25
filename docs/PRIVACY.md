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
| Fact bank, posting copies, résumés | SQLite in the data root | Only facts you approved are used. Imports are suggestions until you approve them |
| Copies of organization pages | SQLite in the data root | For a startup or professor: the text of up to 4 of their public pages, made when you tailor a résumé or ask Claude to write an email. Deleted with your profile |
| Résumé template and builds | `<data root>/resume/template/`, `<data root>/resume/output/` | Your LaTeX files, and the `.tex`, `.pdf` and build log of each résumé, with a hash of each fact it uses. Temporary build folders are in `<data root>/cache/` and are deleted after each build |
| Engine, page limit, section titles | `<data root>/config/preferences.json` | No personal data |

## What Claude sees

When you run research, the task text is sent to Claude, along with whatever Claude finds on
the web. Anthropic processes it under your Claude account terms and privacy settings.
A task file (`<exchange>/tasks/<id>.json`) contains only what its agent needs:

| Agent | Profile fields in the task |
|---|---|
| Job Hunter | headline, skills, target roles, target industries, qualifications |
| Client Hunter, Company Researcher | headline, skills, services offered, target industries |
| Research Hunter | headline, skills, qualifications, target industries |
| Startup Hunter | headline, skills, target roles, target industries, qualifications |
| Professor Hunter | headline, skills, qualifications |

Every task also contains the target countries, your keywords, organization names you typed
(Company Researcher) and up to 100 already known opportunity URLs, so that Claude skips
them. A task for Startup Hunter or Professor Hunter also contains the position you look for,
your research fields (Professor Hunter) and the names of up to 100 startups or research groups
you already have. Qualifications never include your experience entries.

A task never contains your name, contact details, current country, work authorization, CV
file, CV text or profile summary (`tests/test_research_tasks.py` and
`tests/test_direct_runs.py` check this). You can read every task file before you run it.

**Résumé tasks** are different, because a résumé needs your history. A Résumé Writer task
contains only the approved facts you selected for that résumé (statements, and the title,
employer, dates, location and technologies of their entries), the requirements and an excerpt
of up to 4000 characters of the posting, and your approved skills. It never contains the
whole fact bank: facts you did not select, facts that are not approved, and (for a real
résumé) demo facts are left out, and a demo résumé uses only demo facts
(`tests/test_resume_guards.py`). It never contains your name, contact details, country, work
authorization, CV file or CV text (`tests/test_resume_writer.py`). Imports drop lines with an
email address, phone number, LinkedIn address or `mailto:` link, and a selected fact that
still contains an email address or phone number stops the run before a task is written. A
Résumé Reviewer task contains only the summary, the bullets and the text of the facts they
cite (`tests/test_resume_review.py`). Claude Code runs both with no tools. See
[RESUME.md](RESUME.md).

For a **startup or professor** there is no posting. The Résumé Writer task then contains an
excerpt of up to 4000 characters of their own public pages, the topics found there, and the
position you look for. Email addresses, phone numbers and the names of people on your
do-not-contact list are taken out first (`tests/test_direct_resumes.py`). Names of other people
that these pages show can be in it.

**Email tasks.** An Email Writer task contains the opportunity, the organization, evidence
excerpts, the name and role of the person it greets, and from your profile the headline, skills,
qualifications, services and target roles. It never contains an email address, a phone number, your
name, your contact details, your country, your work authorization or your CV
(`tests/test_claude_drafts.py`). Addresses and phone numbers are taken out of every text, also an
address that is written out, such as "name (at) example (dot) com". Dates and reference numbers stay
(`tests/test_dates_and_references.py`). The names of people on your do-not-contact list are taken
out of all texts (`tests/test_listed_people.py`). For a startup or professor
(`tests/test_direct_email_task.py`):

* it adds the position, your research fields, the growth sign or research work, the language and
  the greeting;
* it contains only evidence about this startup or group, no advertised job and no other group;
* links that contain an address, a phone number or the name of a listed person are left out;
* your target roles are left out for a professor.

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
| GitHub (résumé facts) | The username you enter and the repository names you tick, with no token and no account, to `api.github.com` only |

Some pages are also read when a source is off, because you ask for them with a click:
**Tailor résumé** reads the posting, or up to 4 public pages of the startup or research group.
**Ask Claude to write it** reads these pages for a startup or professor when there is no copy
yet. These sites receive ordinary page requests, identified as ProspectAI.

None of them receives your profile, CV, name or contact details. Demo data is never sent to
them: demo postings, startups and research groups are not fetched when you tailor a résumé or
write an email (`tests/test_resume_postings.py`, `tests/test_organization_copy.py`,
`tests/test_demo_and_prospects.py`).

People from company registers: only the name and role of current directors are stored,
with the register page as evidence. Dates of birth, nationality and home addresses are not
stored. French companies that object to commercial prospecting
(`opposition_diffusion_commerciale`) are skipped, and protected entries are not read.

## Contacts and outreach

* Only **published professional** contact channels are recorded: official application pages,
  contact forms, emails published by the organization, and business phone numbers. Private mobile
  numbers and personal email addresses are not collected.
* Emails are never guessed. A matching MX record is not treated as proof that a mailbox
  exists.
* Every channel keeps its source URL and the date it was checked.
* An address a provider reports but ProspectAI has not seen on the page itself is stored as
  an *unverified email*, never as published. A mailbox check by Hunter or Verifalia is the
  only way an address becomes *independently verified*.
* The do-not-contact list and country rules block drafts when contacting someone is
  inappropriate, or when eligibility is unknown. An entry on a person holds for everybody at the
  same place who can be that person, so a relative or namesake there can be blocked too. See
  [OUTREACH.md](OUTREACH.md#people-on-the-do-not-contact-list).
* ProspectAI never sends messages. Drafts, the timeline, reminders and the do-not-contact
  list stay in the local database.
* Your signature and postal address are added to a draft locally. Claude never sees them (see
  [What Claude sees](#what-claude-sees)).
* The email file for a startup or professor can contain your résumé as a PDF, with the contact
  details of your template. It is made on your computer and goes to your browser's downloads
  folder.
* People found only on LinkedIn or a similar network are not used for startups and professors.
* ProspectAI never submits an application. A résumé is built on your computer, and you
  upload or send it yourself. The portfolio address you enter is stored as a source and is
  never fetched.

## Your controls

* **See:** Settings lists every folder. `prospectai paths` prints them.
* **Back up:** Settings → "Back up database now", or `prospectai backup`.
* **Delete:** Profile → "Delete profile and CV" removes your profile, CV file, campaign
  data and research history, including the task and result files in the exchange folder,
  and your facts, résumés, copies of postings and organization pages, template and built résumé
  files.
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
