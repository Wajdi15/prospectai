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
| `user_profiles` | The local user's approved profile | `current_country` and `work_authorization` are entered by the user, never inferred. Work authorization is stored only for countries the user answered. |
| `campaigns` | A search focus (jobs, clients, research, mixed) | Name unique per profile. `daily_target >= 0`. Optional `scoring_weights` override. |
| `organizations` | Companies, universities, institutes | `domain` unique. `(registry_source, registry_id)` unique. |
| `contacts` | People listed publicly in a professional role | `(organization_id, normalized_name)` unique. |
| `contact_channels` | Email, application URL or business phone | `source_url` required. Must belong to a contact or an organization. `value_normalized` unique. The type says how it is known (published professional, published organizational, independently verified, unverified, application URL, business phone). |
| `opportunities` | Job posting, client need or research position | `url_normalized` unique. `(source_name, external_id)` unique. `fingerprint` catches the same opening under different URLs. |
| `prospects` | An opportunity, organization or contact evaluated in a campaign | `(campaign_id, dedupe_key)` unique. `score_total` from 0 to 100. `eligibility_status` is a separate gate that the score cannot override. |
| `evidence` | Source of a fact | `source_url` and `retrieved_at` required. Linked to at least one subject. |
| `research_runs` | One research task execution | Mode, agent, status, counts (all `>= 0`). File names are relative to the exchange root. |
| `provider_usage` | Request and credit counters per provider and period | `(provider, period, period_start)` unique. `quota_limit` set by the user, never hardcoded. |
| `drafts` | Outreach drafts (never sent by the app) | Linked to a prospect. Keeps the IDs of the evidence it used. |
| `activities` | Application tracking timeline | Indexed by `occurred_at`. |
| `suppression_entries` | Never-contact list (email, domain, organization, contact) | `(kind, value_normalized)` unique. |

Every content table has an `is_demo` flag so the UI can label fictional demo data. Every
table has `created_at` and `updated_at` (UTC).

## Conventions

* Enums are stored as strings with a CHECK constraint (`native_enum=False`).
* All constraints have stable names (see `NAMING_CONVENTION` in `db/base.py`), which SQLite
  batch migrations need.
* Datetimes are stored as UTC and returned as timezone-aware values. Naive datetimes are
  rejected.
* Deleting a profile cascades to its campaigns, prospects, drafts and activities.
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

`tests/test_migrations.py` upgrades an empty database, checks that autogenerate finds no
difference from the models, and downgrades back to empty.

## Backups

`prospectai backup` or Settings → "Back up database now" uses SQLite's online backup API.
Backups go to `<data root>/backups/` and are never uploaded.
