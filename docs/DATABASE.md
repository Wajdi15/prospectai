# Database

SQLite with SQLAlchemy 2 and Alembic. The file is `<data root>/db/prospectai.sqlite3`.
It runs in WAL mode with foreign keys enforced. Migrations run automatically at startup
(`prospectai init` also runs them).

## Entities

```
UserProfile 1─* Campaign 1─* Prospect *─1 Opportunity *─1 Organization
                    │            │  │                          │
                    │            │  └─* Draft                  ├─* Contact 1─* ContactChannel
                    │            └─* Activity                  └─* ContactChannel
                    └─* ResearchRun
Evidence ─► (Opportunity | Organization | Contact | ContactChannel | Prospect)
ProviderUsage, SuppressionEntry: standalone
```

| Table | Purpose | Key rules |
|---|---|---|
| `user_profiles` | The local user's approved profile | `current_country` and `work_authorization` are entered by the user, never inferred. `signature` and `postal_address` are added to drafts locally. Work authorization is stored only for countries the user answered. |
| `campaigns` | A search focus (jobs, clients, research, startups, professors, mixed) | Name unique per profile. `daily_target >= 0`. Optional `scoring_weights` override. A campaign made by loading the demo is marked `is_demo` until the user edits it. |
| `organizations` | Companies, universities, institutes, research groups | A research group (`org_type` `research_group`) points to its university with `parent_id` (set null if the university is deleted). `(parent_id, normalized_name)` unique, and a group has no `domain` of its own. `domain` unique. `(registry_source, registry_id)` unique, so a register record links to one organization only. `registry_status` keeps the register's status (for example `active`). |
| `contacts` | People listed publicly in a professional role | `(organization_id, normalized_name)` unique. |
| `contact_channels` | Email, application URL, contact form or business phone | `source_url` required. Must belong to a contact or an organization. `value_normalized` unique. The type says how it is known (published professional, published organizational, independently verified, unverified, application URL, contact form, business phone); it can only move up, never down. `verification_status` (`not_checked`, `deliverable`, `risky`, `undeliverable`, `unknown`) and `verification_detail` record the last mailbox check. |
| `opportunities` | Job posting, client need, research position, or the reason to write to a startup or professor | `url_normalized` unique (tracking parameters and fragments removed). `(source_name, external_id)` unique. `fingerprint` (kind, organization, title, country) catches the same opening under different URLs. `requirements_text` quotes published requirements. For a startup or professor, `url_normalized` starts with the kind (`startup:` or `professor:`), `signal` (JSON) holds the growth sign or research work with its type, title, page and date or year, and `application_policy` (`email_ok`, `page_only`, `no_unsolicited` or empty) with `application_policy_quote` holds what they say about applications. |
| `prospects` | An opportunity, organization or contact evaluated in a campaign | `(campaign_id, dedupe_key)` unique; research imports use `opportunity:<id>`, startups and professors `startup:<organization id>` and `professor:<organization id>`. `direct_request` (JSON) keeps the position and research fields the user searched with. `score_total` from 0 to 100, with `score_breakdown` holding each criterion's points and reasons ([SCORING.md](SCORING.md)). `status` and `notes` are the user's own; status changes are recorded in `activities`. `eligibility_status`, `eligibility_reasons` and `eligibility_checked_at` store the last contact check, a separate gate that the score cannot override. `follow_up_at` is a reminder date, never an automatic message. `agent_notes` holds the research agent's reasoning, shown as unverified. |
| `evidence` | Source of a fact | `source_url` and `retrieved_at` required. Linked to at least one subject. |
| `research_runs` | One research task execution | Mode, agent, status, counts (all `>= 0`). `task_uuid` unique, shared with the task and result files. `task_payload` keeps the task as sent. `import_report` lists the outcome of each item. File names are relative to the exchange root. |
| `provider_usage` | Request and credit counters per source and period | `(provider, period, period_start)` unique. `quota_limit` is the user's own limit, never hardcoded. `exhausted_at` and `resets_at` record a provider's own "quota used up" answer; the source stays blocked until `resets_at`. |
| `drafts` | Outreach drafts (never sent by the app) | Linked to a prospect and a contact channel, and to the Email Writer run that wrote it (`origin` `template` or `claude`). `purpose` is `application` or `client`. `requirements` lists the content the rules require. `status` goes from `draft` to `approved` and `exported` (or `discarded`); `sent_at` is set when the user marks it as sent. Keeps the IDs of the evidence it used. `resume_id` (optional, set null if the résumé is deleted) is the résumé attached to an email for a startup or professor. `warnings` (JSON list) holds the sentences the user must confirm before approval. |
| `activities` | Application tracking timeline | Indexed by `occurred_at`. `resume_id` (optional, set null if the résumé is deleted) records which résumé version an "Application sent" entry used. The kind `resume_prepared` is written by ProspectAI when a résumé is first prepared. |
| `fact_entries` | A job, project, degree, certification or other item of the user's history | Per profile, unique on a key of kind, normalized title and normalized organization. `kind`, `source` (`cv`, `github`, `portfolio`, `manual`) and `status` (`suggested`, `approved`, `rejected`) are checked. `dates_text` is free text. `edited` is set once the user changes it. Deleted with the profile. |
| `fact_statements` | One achievement under an entry | `text` up to 500 characters; unique per entry on its normalized text. Has its own `status`, `technologies`, `source_ref` and `source_excerpt` (the original line). Deleted with its entry. |
| `posting_snapshots` | The text a résumé was tailored to: a posting, or the pages of a startup or research group | Per opportunity: `text`, `sha256`, `method` (`page`, `stored`, or `organization_pages` for the pages of an organization), `language`, `fetched_at` and `confirmed_open_at` (set when the user confirmed that a stored copy is still open). |
| `resumes` | A tailored résumé, versioned per prospect | Unique on (`prospect_id`, `version`). Points to one posting snapshot and, optionally, to the writer and reviewer research runs (set null if a run is deleted). `selection`, `requirements`, `content` and `review` are JSON; `content_version` counts edits so that an older run is recognized as stale; `flags` holds edit and build notes. `status` is `draft`, `approved`, `prepared` or `discarded`. `tex_sha256`, `pdf_pages` and `prepared_at` describe the last build. |
| `suppression_entries` | Never-contact list (email, domain, organization, contact) | `(kind, value_normalized)` unique. |

Every content table (and `research_runs`) has an `is_demo` flag so the UI can label
fictional demo data and remove it in one step. Every table has `created_at` and
`updated_at` (UTC).

## Conventions

* Enums are stored as strings with a CHECK constraint (`native_enum=False`).
* All constraints have stable names (see `NAMING_CONVENTION` in `db/base.py`), which SQLite
  batch migrations need.
* Datetimes are stored as UTC and returned as timezone-aware values. Naive datetimes are
  rejected.
* Deleting a profile cascades to its campaigns, prospects, drafts and activities, and to its
  fact entries and statements. Résumés and posting snapshots are deleted with it, together
  with the files under `<data root>/resume/`.
  Organizations and their evidence are kept, because they are not personal data about the
  user.

## Migrations

```bash
cd backend
# Use a scratch data dir so your real database is not touched
PROSPECTAI_DATA_DIR=/tmp/pai-dev PROSPECTAI_EXCHANGE_DIR=/tmp/pai-dev-x \
  alembic revision --autogenerate -m "describe change"
pytest tests/test_migrations.py
```

Migrations so far: `fb7c4f09e424` initial schema (Phase 1), `28eb24d8a31c` research engine
(Phase 2), `1d13b41fc693` contact intelligence (Phase 3: verification status and detail,
register status, quota reset time), `26ed68b7dd57` outreach (Phase 5: draft lifecycle and
purpose, follow-up date, profile signature and postal address, `email_writer` agent),
`c7825e9c3072` résumés (Phase 6: `fact_entries`, `fact_statements`, `posting_snapshots`,
`resumes`, `activities.resume_id`, the `resume_writer` and `resume_reviewer` agents and the
`resume_prepared` activity kind; the enum CHECK constraints are changed by hand because
autogenerate does not compare them), `00ea7b3567e4` direct applications (Phase 7:
`organizations.parent_id`, `opportunities.signal`, `application_policy` and
`application_policy_quote`, `prospects.direct_request`, `drafts.resume_id` and
`drafts.warnings`, and the new kinds, agents, organization type, channel type and copy
method; no new table).

Prospects are the user's own work, so downgrading below `00ea7b3567e4` is refused while
startup or professor prospects exist. Delete them first.

`tests/test_migrations.py` upgrades an empty database, checks that autogenerate finds no
difference from the models, and downgrades back to empty.

## Backups

`prospectai backup` or Settings → "Back up database now" uses SQLite's online backup API.
Backups go to `<data root>/backups/` and are never uploaded.
