# Direct applications implementation plan

> Work task by task, in order. Steps use checkboxes (`- [ ]`); tick them as you go.

**Goal:** Build Phase 7: find startups and professors worth writing to without an advertised job,
suggest one person or address for each, and prepare a personal email with a tailored résumé that
the user sends themselves.

**Architecture:** Two new prospect types reuse the research runs, eligibility check, drafts and
résumé package. New rules live in small modules without FastAPI: `contact_order.py` (who comes
first), `direct.py` (limits and labels), `direct_import.py` (checks on search results),
`direct_text.py` (wording) and `resume/organization_copy.py` (pages the résumé is tailored to).
Research groups are organizations with a parent university.

**Tech stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic 2; React 19, TypeScript,
Vite, Vitest. No new dependencies.

**Spec:** [docs/specs/2026-12-23-direct-applications-design.md](../specs/2026-12-23-direct-applications-design.md)

## Global constraints

* Fictional data only ("Alex Example", "Sam Sample", `example.com`, `example.org`). Run
  `python scripts/privacy_audit.py` before each commit.
* Services never import FastAPI. Routers stay thin; dependencies via `api/deps.py`. Datetimes are
  timezone-aware UTC (`prospectai.db.base.utcnow`). Runtime files stay under `AppPaths`.
* Enum values live in CHECK constraints: change them by hand in the migration.
* Web pages and model output are untrusted. JSON columns are read only through Pydantic models.
* No sending, no bulk action, no BCC, no automatic follow-up. Addresses are never guessed or
  decoded. Claude tasks never contain the user's name, contact details, location or CV, nor the
  recipient's address.
* Limits from the spec: 5 results by default and 10 at most per run; growth sign at most 183 days
  old; research work from this year or one of the two before; waiting period 90 days, range 0 to
  3650; own fields at most 5 of at most 60 characters; organization copy at most 4 pages of 8,000
  characters, at least 200 in total; at most 15 topics; attachment at most 5 MB.
* Job, Client and Research Hunter behave as before, except for the contact order of client
  prospects.
* Ruff (line length 100) and `ruff format`; `npm run build` must type-check.
* Commits: short plain messages under the repository's configured author, nothing else.

## Review focus

1. **Titles that only mention a head.** "Assistant to the CEO", "Founder's Associate", "ex-CTO"
   and "PhD student of Prof. Sample" must never be suggested as the head, but "CEO, ex-Example"
   still is one. Test in Task 2.
2. **Shared university pages.** A group page such as `example.edu/index.html` or a profile page
   must not make the copy read, or the list show, the rest of the university. Tests in Tasks 6
   and 14.
3. **Typographic characters in warnings.** "I’ve read your paper" and "votre offre d’emploi" with
   curly apostrophes or a line break inside must be found. Test in Task 5.
4. **A résumé rebuilt or edited between approval and export.** The email must never leave with an
   old or missing PDF. Test in Task 4.
5. **Two sessions for one startup.** A Claude run waiting for the CTO blocks a template draft to
   the CEO, and a result that arrives after a message was sent is refused. Test in Task 3.

---

## Step 7.1: shared part

### Task 1: Data model and migration

**Files:**
- Modify: `backend/src/prospectai/db/enums.py`, `db/models.py`, `schemas/profile.py`,
  `schemas/research_api.py`, `services/campaigns.py`, `services/contact_intel.py`
- Create: `backend/src/prospectai/schemas/direct.py`,
  `migrations/versions/20261223_<rev>_direct_applications.py`
- Test: `backend/tests/test_migrations.py`, `tests/test_models.py`, `tests/test_direct_schemas.py`

**Interfaces (produced):**
- New values: `ProspectKind` and `CampaignKind` `STARTUP`, `PROFESSOR`; `ResearchAgent`
  `STARTUP_HUNTER`, `PROFESSOR_HUNTER`; `OrganizationType.RESEARCH_GROUP`;
  `ChannelType.CONTACT_FORM`; `SnapshotMethod.ORGANIZATION_PAGES`.
- New enums: `ApplicationPolicy` (`email_ok`, `page_only`, `no_unsolicited`), `SignalType`
  (`funding`, `launch`, `growing_team`, `publication`, `project`), `WantedPosition` (`junior_job`,
  `any_software`, `internship`, `doctorate`, `research_job`, `research_stay`).
- `enums.DIRECT_KINDS: frozenset[ProspectKind]` = startup and professor.
- Columns as in spec §1, plus relationship `Organization.parent` and
  `UniqueConstraint("parent_id", "normalized_name")`.
- `schemas/direct.py`: `DirectSignal(type, title ≤ 300, url, date: date | None, year: int | None)`
  (requires `date` or `year`), `DirectRequest(position: WantedPosition, fields: list[str] = [])`,
  `read_signal(opportunity) -> DirectSignal | None` and `read_request(prospect) ->
  DirectRequest | None` (None when empty or unreadable).
- `DailyTargets` and `KindCounts` gain `startup` and `professor` (targets default to 5);
  `DEFAULT_CAMPAIGN_NAMES` gains "Startups" and "Professors". `import_cordis` accepts only
  `CLIENT` and `RESEARCH`.

- [ ] **Step 1: Write the failing tests**

```python
def test_direct_migration_keeps_existing_rows(tmp_path):
    # at c7825e9c3072: organization, contact, channel, opportunity, prospect, evidence, draft,
    # snapshot, run; upgrade head: every row and every foreign key value is unchanged
def test_direct_migration_downgrade(tmp_path):
    # job prospects survive; with one startup prospect the downgrade raises
    # RuntimeError("Delete startup and professor prospects before downgrading.")
def test_new_values_are_accepted(session): ...        # one row per new enum value, no IntegrityError
def test_group_name_is_unique_per_university(session): ...  # same name, other parent: allowed
def test_signal_needs_a_date_or_a_year(): ...
def test_unreadable_signal_is_none(): ...             # {"type": "rumour"} -> None
def test_old_profile_targets_get_defaults(client): ...  # {"job", "client", "research"} -> startup 5
def test_cordis_refuses_startups(onboarded): ...
```

- [ ] **Step 2: Run** `pytest tests/test_migrations.py tests/test_models.py
  tests/test_direct_schemas.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Autogenerate the revision with a scratch `PROSPECTAI_DATA_DIR`, then
  add the batch-mode CHECK changes for `campaigns.kind`, `prospects.kind`, `opportunities.kind`,
  `research_runs.agent`, `organizations.org_type`, `contact_channels.channel_type` and
  `posting_snapshots.method`, in the style of `20261222_c7825e9c3072_resumes.py`.
- [ ] **Step 4: Run** the same tests, then `pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `Add data model for direct applications`.

### Task 2: Contact order

**Files:**
- Create: `backend/src/prospectai/services/contact_order.py`
- Test: `backend/tests/test_contact_order.py`

**Interfaces (produced):**
- `OTHER = 99`, `ORDERED_KINDS = frozenset({STARTUP, PROFESSOR, CLIENT})`.
- `person_rank(kind: ProspectKind, role_title: str | None) -> int`: 1 to 3 for startup and client,
  1 to 2 for professor, else `OTHER`.
- `channel_rank(kind, channel_type: ChannelType, value: str, *, named: bool,
  role_title: str | None) -> int`: people by `person_rank`; then startup and client 4 application
  address, 5 other organization address, 6 application page, 7 contact form; professor 3 office
  address, 4 application page, 5 contact form.
- `rank_label(kind, rank) -> str`: "Head of engineering", "Company head", "Influences hiring",
  "Address for applications", "General address", "Application page", "Contact form", "Professor or
  group leader", "Contact for applications", "Office address", "Other".
- `person_to_greet(kind, people: Sequence[Contact]) -> Contact | None`: best person of rank 1 or 2
  for startups and of rank 1 for professors, else None.

- [ ] **Step 1: Write the failing tests.** This table is the contract:

```python
STARTUP = {
    1: ["CTO", "Co-founder & CTO", "Chief Technology Officer", "VP Engineering",
        "Head of Engineering", "Director of Engineering", "Directeur technique",
        "Directrice technique", "Technischer Leiter", "Leiterin Softwareentwicklung"],
    2: ["CEO", "Founder", "Co-Founder", "CEO, ex-Example", "Managing Director", "Director",
        "Geschäftsführer", "Geschaeftsfuehrerin", "Gründerin", "Fondateur", "Cofondatrice",
        "Président de SAS", "Directeur général", "Gérant"],
    3: ["Head of Product", "Chief Product Officer", "Lead Data Scientist", "Head of AI",
        "Engineering Manager", "Team Lead Backend", "Tech Lead", "Talent Acquisition Manager",
        "HR Manager", "Responsable recrutement", "Personalleiterin"],
    OTHER: ["Vice President Marketing", "Head of Sales", "Assistant to the CEO",
            "Assistentin der Geschäftsführung", "Founder's Associate", "ex-CTO",
            "Former Managing Director", "Ancien directeur technique", "Werkstudent", None, ""],
}
PROFESSOR = {
    1: ["Professor of Computer Science", "Prof. Dr.", "Associate Professor",
        "Assistant Professor", "Juniorprofessorin", "Professeure des universités",
        "Maître de conférences", "Directeur de recherche", "Group Leader",
        "Principal Investigator", "Head of the Data Systems Group", "Lehrstuhlinhaber",
        "Arbeitsgruppenleiterin"],
    2: ["Contact for applications", "PhD Coordinator", "Doctoral admissions",
        "Secretary to Prof. Sample", "Sekretariat", "Ansprechpartner für Bewerbungen",
        "Secrétariat de l'équipe"],
    OTHER: ["PhD student of Prof. Sample", "Postdoc", "Doktorandin", "Doctorant",
            "Professor emeritus", "Former group leader", "Webmaster", None],
}
```

  Add `test_addresses` (`jobs@`, `bewerbung@`, `recrutement@`, `hr@` → 4; `info@`, `press@` → 5),
  `test_named_address_without_a_role_is_other`, and `test_person_to_greet_ignores_influencers`.
- [ ] **Step 2: Run** `pytest tests/test_contact_order.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Fold the title first: casefold, accents removed, "co-founder" joined
  to "cofounder", punctuation to spaces. Then delete each "ex", "former", "ehemalige…" or
  "ancien(ne)" together with the word after it. "Director" counts as a company head only when it is
  the whole title before that deletion. "Emeritus" gives `OTHER`. Assistant, secretary, associate, student and doctoral words block group 1 and 2 for
  startups and group 1 for professors, except the titles "assistant professor" and "associate
  professor". The best matching group wins.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `Add contact order for direct applications`.

### Task 3: Limits and the ordered list

**Files:**
- Create: `backend/src/prospectai/services/direct.py`, `backend/tests/direct_data.py`
- Modify: `services/eligibility.py`, `services/drafts.py`, `services/draft_tasks.py`,
  `services/preferences.py`, `schemas/drafts.py`, `api/outreach.py`
- Test: `backend/tests/test_direct_limits.py`

**Interfaces:**
- Consumes: Tasks 1 and 2.
- `OutreachPreferences.direct_cooldown_days: int = 90` (0 to 3650), also in `RulesOut` and
  `OutreachSettingsIn` (optional there, so the old request body stays valid).
- `direct.organization_label(organization) -> str`: "Group, University" for groups, else the name.
- `direct.last_message(session, organization_id: int) -> datetime | None`: newest `Draft.sent_at`
  of any prospect of that organization.
- `direct.open_message(session, organization_id: int) -> str | None`: text naming the open draft or
  waiting Email Writer run of a direct prospect there, for example "draft 12".
- `ChannelEligibility` gains `rank: int` and `rank_label: str`. `ProspectEligibility` gains
  `suggested_channel_id: int | None` (first eligible channel with rank below `OTHER`) and
  `people: list[Contact]` (contacts without any channel, ordered).
- `EligibilityChecker.channels_for(prospect)` returns the ordered list for `ORDERED_KINDS`. For
  professors it adds the university channels that have an Evidence row with the same
  `contact_channel_id` and the prospect's `opportunity_id`.
- `ensure_no_open_draft(session, prospect: Prospect, channel_id: int)`: for direct prospects it
  checks the whole organization through `open_message`.
- API: `ChannelEligibilityOut` gains `channel_type`, `rank`, `rank_label`; `EligibilityOut` gains
  `suggested_channel_id`, `greets: str | None` and `people: [{name, role, source_url,
  rank_label}]`.
- `tests/direct_data.py`: `make_startup(session, **overrides) -> Prospect` ("Acme Example", CTO
  Sam Sample with an address, CEO Robin Sample without one, `jobs@`, `info@`, careers page, funding
  sign 10 days old, position `junior_job`) and `make_professor(session, *, name="Sam Sample",
  group="Data Systems Group", university="Example University", **overrides) -> Prospect`.

Messages, exact:
- `You wrote to {label} on {date}. New direct messages wait {n} days (Settings → Outreach).`
- `They ask for applications through their page only: “{quote}”`
- `They do not accept unsolicited messages: “{quote}”`
- `There is already an open message to {label} ({what}). Finish or discard it first.`
- `Contact forms are used only for startups and professors.`

- [ ] **Step 1: Write the failing tests**

```python
def test_startup_order_and_suggestion(...):       # CTO, jobs@, info@, page; suggested == CTO
def test_people_without_address_are_listed(...):  # people == ["Robin Sample"], greets for jobs@ == "Sam Sample"
def test_waiting_period_covers_everyone(...):     # sent to CTO -> jobs@ and info@ ineligible with the date;
                                                  # 91 days later eligible; 0 days: no waiting period
def test_message_from_another_prospect_counts(...):  # a sent client draft at the same organization blocks
def test_advertised_job_stays_possible(...):      # startup contacted, job prospect there still eligible
def test_other_groups_stay_open(...):             # two groups of one university
def test_page_only_and_no_unsolicited(...):       # emails and form blocked with the quote, page eligible
def test_one_open_message_per_startup(...):       # open template draft or waiting run -> DraftError for info@
def test_late_result_after_sending_is_refused(...):  # run started, message sent elsewhere, import -> error
def test_group_uses_the_university_block_list(...):  # do-not-contact on example.edu or its organization id
def test_shared_office_address(...):              # both groups list it once linked; never the other's professor
def test_contact_form_only_for_direct_kinds(...):
def test_client_prospects_keep_country_rules_in_new_order(...):
def test_job_prospects_keep_their_order(...):
```

- [ ] **Step 2: Run** `pytest tests/test_direct_limits.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** `recheck(organization_id=…)` also covers prospects of child groups;
  `mark_sent` re-checks every prospect of the organization. For groups, the do-not-contact match
  uses the group and the university (id and domain).
- [ ] **Step 4: Run** the tests plus `tests/test_outreach.py`. Expected: PASS.
- [ ] **Step 5: Commit** `Add limits for direct applications`.

### Task 4: Résumé attached to the email file

**Files:**
- Create: `backend/src/prospectai/services/draft_attachments.py`
- Modify: `services/drafts.py`, `schemas/drafts.py`, `api/drafts.py`
- Test: `backend/tests/test_draft_attachments.py`

**Interfaces (produced):**
- `resume_choices(session, prospect_id: int) -> list[Resume]`: `PREPARED` résumés with
  `pdf_pages`, newest version first.
- `resume_filename(display_name: str | None) -> str`: "Alex Example" → `resume-Alex-Example.pdf`,
  "Zoë Müller" → `resume-Zoe-Muller.pdf`, nothing left → `resume.pdf`.
- `load_attachment(session, paths: AppPaths, draft: Draft) -> Attachment | None`;
  `Attachment(filename: str, content: bytes)`. Reads `paths.resume_output_dir/<id>/resume.pdf`.
- `ATTACHMENT_LINES = {"en": "Attachment: résumé (PDF)", "fr": "Pièce jointe : CV (PDF)", "de":
  "Anlage: Lebenslauf (PDF)"}`; other languages use English.
- `new_draft` preselects the first choice for direct prospects when the form is `email`.
  `update_draft(…, resume_id: int | None | Unset = UNSET)`. `closing_block` ends with the line
  when `draft.resume_id` is set.
- `export_draft(session, preferences, draft, paths) -> ExportedDraft` with `attachment`;
  `to_eml(recipient, subject, text, attachment: Attachment | None = None) -> bytes`.
- API: `DraftOut` gains `resume_id` and `resume_choices: [{id, version, language}]`; `DraftUpdate`
  gains `resume_id`; `mark_sent` stores `resume_id` on the activity.

Messages, exact:
- `Résumé version {n} changed after it was attached. Build it again, or choose another or none.`
- `The PDF of résumé version {n} is missing. Build it again, or choose another or none.`
- `The PDF of résumé version {n} is larger than 5 MB.`
- `Résumés can be attached only to emails to startups and professors.`

- [ ] **Step 1: Write the failing tests**

```python
def test_newest_prepared_resume_is_preselected(...): ...
def test_eml_has_pdf_and_line(...):          # one application/pdf part, filename, bytes equal, line in text
@pytest.mark.parametrize("language", ["en", "fr", "de"])
def test_line_follows_the_draft_language(...): ...
def test_edited_resume_stops_the_export(...):   # back_to_draft after approval -> 409, status not exported
def test_missing_and_large_pdf_stop_the_export(...): ...
def test_changing_the_resume_needs_a_new_review(...): ...
def test_resume_of_another_prospect_is_refused(...): ...
def test_no_resume_and_no_tex_engine_still_export(...): ...
def test_job_drafts_never_get_an_attachment(...): ...
def test_sent_message_records_the_resume(...): ...
```

- [ ] **Step 2: Run** `pytest tests/test_draft_attachments.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Load the attachment before the status changes to exported. The copied
  text contains the line too; the page tells the user to add the file.
- [ ] **Step 4: Run** the tests plus `tests/test_outreach.py`. Expected: PASS.
- [ ] **Step 5: Commit** `Attach the resume to direct emails`.

### Task 5: Wording and warnings

**Files:**
- Create: `backend/src/prospectai/services/direct_text.py`, `services/research_fields.py`
- Modify: `services/drafts.py`, `services/draft_tasks.py`, `schemas/drafts.py`, `api/drafts.py`
- Test: `backend/tests/test_direct_text.py`

**Interfaces (produced):**
- `research_fields.FIELDS: dict[str, tuple[str, ...]]`, label to search terms (English, German and
  French, at least 6 each): "AI and machine learning", "Software engineering", "Data and
  databases", "Security, cloud and networks", "Health tech", "Quantum computing", "Fintech".
  `field_terms(fields: Iterable[str]) -> list[str]`: known labels give their terms, own fields give
  themselves.
- `direct_text.POSITION_LABELS: dict[WantedPosition, str]`, used by all later tasks: "Junior full-time job", "Any software role that
  fits", "Internship or graduate job", "Doctorate", "Research job", "Research stay or internship".
- In `direct_text`: `direct_template(target: DraftTarget) -> tuple[str, str]`, `direct_greeting(target) -> str`,
  `text_warnings(subject: str, body: str) -> list[str]`.
- `approve_draft(…, confirm_warnings: bool = False)`; the approve endpoint takes an optional body
  `{"confirm_warnings": true}`; `DraftOut.warnings: list[str]`.

Greeting: "Dear Sam Sample," or, when the published title contains "Prof", "Dear Professor Sam
Sample,"; no name: "Dear {organization} team,".

Startup template (parts without data are left out):

```text
I saw {on DOMAIN the news “TITLE” | on DOMAIN that your team is growing}. I am looking for
{POSITION}, and I am writing although you may not have an opening right now. {My background: …}
{You work with X and Y, which I also use.} {My qualifications include …}

I would be glad to tell you more and to hear whether this could be useful to you.

Kind regards,
```

`POSITION`: "a junior full-time position as ROLE", "a software role such as ROLE", "an internship
or graduate position as ROLE"; without a role: "a junior full-time software position", "a software
role", "an internship or graduate position in software".

Professor template: `I am writing to ask about {a doctorate | a research position | a research stay
or internship} in your group. I saw {the publication | the project} “TITLE” (YEAR) on DOMAIN.`,
then background, skills and qualifications as above, then `Would you have, or expect, a place that
could fit my background?`. Subjects as in spec §4.1; without a role: "Spontaneous application to
{organization}".

Warning phrases, whole words, any case:
- Advertised job: `your job posting|advert|ad`, `your advertisement`, `your vacancy`, `advertised
  position|role|job`, `position|role|job you advertised|posted`, `as advertised`; `votre annonce`,
  `votre offre d'emploi`, `poste publié`; `Ihre(r)|deine(r)|eure(r) Stellenanzeige|
  Stellenausschreibung`, `ausgeschriebene(n) Stelle`.
- Read something: `I (have) read`, `I've read`, `after reading your`, `reading your paper`;
  `j'ai lu`, `à la lecture de`; `habe … gelesen` within one sentence, `beim Lesen Ihrer|Ihres`.
- Text: `This sentence says that a job is advertised: “…”. Keep it only if it is true.` and `This
  sentence says that you read something: “…”. Keep it only if it is true.` (sentence cut at 200).
- Refusal: `Check the marked sentences and confirm that they are true before approving.`

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("position", list(WantedPosition))
def test_template_per_position(...):            # exact subject; position phrase in body; text_warnings == []
def test_template_names_no_job_and_no_attachment(...): ...
def test_growing_team_sentence(...): ...
def test_greets_the_head_at_a_shared_address(...):   # jobs@ -> "Dear Sam Sample,"
def test_no_gender_and_no_guessed_title(...):        # "Group Leader" -> no "Professor", no Mr/Ms
def test_missing_profile_facts_are_left_out(...): ...
@pytest.mark.parametrize("text, expected", WARNING_CASES)   # 3 languages x 2 kinds, curly
def test_warnings(...): ...                          # apostrophes, line break inside a phrase
def test_negated_sentence_only_warns(...): ...       # approve: 409, then 200 with confirm_warnings
def test_editing_recomputes_warnings(...): ...
def test_job_drafts_have_no_warnings(...): ...
```

- [ ] **Step 2: Run** `pytest tests/test_direct_text.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Normalize ’ to ' and all whitespace to one space before matching.
  `template_text` and `greeting` hand direct prospects to `direct_text`. Warnings are stored on
  create, import and every update.
- [ ] **Step 4: Run** the tests plus `tests/test_outreach.py`. Expected: PASS.
- [ ] **Step 5: Commit** `Add wording for direct applications`.

### Task 6: Organization copy

**Files:**
- Create: `backend/src/prospectai/services/resume/organization_copy.py`
- Test: `backend/tests/test_organization_copy.py`

**Interfaces (produced):**
- `organization_copy(session, http: SafeHttpClient, robots: RobotsCache, prospect: Prospect, *,
  now: datetime) -> PostingSnapshot`. Raises `PostingError` when fewer than 200 characters are
  known: `Too little is published about {label} to tailor a résumé.`
- `newest_copy(session, opportunity_id: int) -> PostingSnapshot | None`.
- `direct_language(session, opportunity_id: int) -> ResumeLanguage`: `detect_language` of the
  newest copy, English without one.

- [ ] **Step 1: Write the failing tests** (with `fake_web`)

```python
def test_startup_reads_start_page_and_three_more(...):   # product, technology, about; not blog, login, PDF
def test_professor_stays_below_the_group_page(...):
    # group page /cs/data-systems/index.html: reads /cs/data-systems/research and the official profile,
    # never /cs/other-group/ or /news
def test_group_page_at_the_university_root_reads_one_page(...):  # example.edu/index.html
def test_group_on_its_own_subdomain(...):                # data.example.edu/ reads /projects
def test_robots_and_denied_hosts_are_respected(...): ...
def test_pages_are_cut_at_8000_characters(...): ...
def test_stored_text_when_nothing_is_readable(...):      # method STORED
def test_too_little_text_is_refused(...): ...
def test_unchanged_text_reuses_the_copy(...): ...
def test_demo_prospects_are_never_fetched(...): ...
```

- [ ] **Step 2: Run** `pytest tests/test_organization_copy.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** with `WebsiteReader.read`. Startup links are ranked by the words
  product, platform, solution, technology, engineering, about, careers and their German and French
  forms; professor links by research, project, publication, thesis and their forms. Below a group
  page means the page's own directory; when that directory is `/` on the university's main host,
  only the page itself is read. The text starts with `Organization`, `URL` and `Position wanted`
  lines, then one block per page with its URL.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `Read organization pages for direct applications`.

### Task 7: Résumé without a posting

**Files:**
- Modify: `services/resume/requirements.py`, `services/resume/selection.py`,
  `services/resume/resumes.py`, `services/resume/writer.py`, `schemas/resume.py`,
  `agents/resume_writer.md`, `agents/resume_reviewer.md`
- Test: `backend/tests/test_direct_resumes.py`

**Interfaces:**
- Consumes: `organization_copy`, `field_terms`, `read_request`.
- `Kind` gains `"topic"`; `WEIGHTS["topic"] = 2`.
- `organization_topics(text: str, terms: Sequence[str] = ()) -> list[Requirement]`: clauses of at
  least 15 characters with a known technology or a term; the 15 with the most hits, in document
  order.
- `TaskPosting` gains `subject: Literal["posting", "startup", "research_group"] = "posting"` and
  `position: str | None = None`. `RESUME_RULES` stays as is for postings; direct tasks add: "No job
  is advertised. Never write that the user applies for an advertised job." and "A topic that no
  fact supports is a gap. Leave it out of the résumé."

- [ ] **Step 1: Write the failing tests**

```python
def test_topics_preselect_matching_facts(...):        # "Our platform runs on Python and FastAPI" ->
                                                      # the FastAPI statement is selected
def test_topics_use_field_terms_and_research_title(...): ...
def test_at_most_15_topics_in_document_order(...): ...
def test_start_resume_for_startup_and_professor(...):  # language of the copy, no confirmation needed
def test_page_without_technologies_still_starts(...):  # requirements == [], résumé created
def test_client_prospects_are_still_refused(...): ...
def test_writer_task_says_there_is_no_posting(...):    # subject, position label, extra rules
def test_job_resume_task_is_unchanged(...):            # no extra rules, subject "posting"
```

- [ ] **Step 2: Run** `pytest tests/test_direct_resumes.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** `start_resume` branches on `DIRECT_KINDS`. Professor terms are
  `field_terms(request.fields)` plus the words of the research title with 5 or more letters.
- [ ] **Step 4: Run** the tests plus all `tests/test_resume*.py`. Expected: PASS.
- [ ] **Step 5: Commit** `Tailor resumes to startups and research groups`.

### Task 8: Email Writer for direct applications

**Files:**
- Modify: `services/draft_tasks.py`, `schemas/drafts.py`, `agents/email_writer.md`, `api/drafts.py`
- Test: `backend/tests/test_direct_email_task.py`

**Interfaces:**
- `DraftTask` gains `approach: Literal["startup", "professor"] | None = None`, `position: str |
  None`, `signal: DraftTaskSignal | None` (type, title, url, date, year) and `language: str |
  None`. `DraftTaskRecipient.kind` gains `contact_form`; `name` is the person to greet.
- `create_draft_run(…, *, http: SafeHttpClient | None = None, robots: RobotsCache | None = None)`:
  makes an organization copy for direct prospects that have none. When the copy is refused, the
  language is English and the run is still created.
- `DIRECT_RULES: list[str]`: the four instructions of spec §4.1, added only when `approach` is set.

- [ ] **Step 1: Write the failing tests**

```python
def test_startup_task(...):    # approach, position label, signal, greeting name, language "de" from a German site
def test_professor_task_forbids_claiming_to_have_read(...): ...
def test_task_has_no_addresses(...):   # neither jobs@, the CTO's nor the user's address in the JSON or prompt
def test_unreadable_site_still_creates_the_run(...): ...
def test_signal_url_may_be_linked(...):   # check_text accepts signal.url
def test_imported_text_with_a_risky_sentence_has_a_warning(...): ...
def test_job_task_is_unchanged(...): ...
```

- [ ] **Step 2: Run** `pytest tests/test_direct_email_task.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** The imported draft uses the task's language when the result names none.
- [ ] **Step 4: Run** the tests plus `tests/test_claude_drafts.py`. Expected: PASS.
- [ ] **Step 5: Commit** `Let the email writer handle direct applications`.

### Task 9: Shared pages in the frontend

**Files:**
- Modify: `frontend/src/lib/api.ts`, `components/outreach.tsx`, `components/OutreachSettingsCard.tsx`,
  `components/prospects.tsx`, `components/research.tsx`, `pages/ProspectDetail.tsx`,
  `pages/Drafts.tsx`, `pages/Resumes.tsx`, `pages/Dashboard.tsx`, `pages/Onboarding.tsx`
- Modify (backend, for the page): `schemas/research_api.py`, `services/prospect_queries.py`
- Test: `frontend/src/test/Phase7.test.tsx`, `backend/tests/test_direct_limits.py`

**Interfaces:** `ProspectDetail` gains `signal`, `position` (label), `fields`,
`application_policy`, `application_policy_quote`; `api.ts` mirrors the fields of Tasks 3 to 5.

Behaviour:
- Startups, professors and clients: the Outreach card is titled "Who to write to" and lists
  channels and people together by rank, with `rank_label`, "Suggested" and "No published address".
  A page-only policy shows the quote and "Open application page" as the main button.
- Startups and professors: the "Opportunity" card is titled "Growth sign" or "Research" and shows
  the sign or work with its link and date, and the position. `TailorResumeCard` is offered.
- Draft page: warnings above the text with a checkbox "These sentences are true", which enables
  approval; a "Résumé" select; the reminder "Add this PDF yourself" next to the copied text.
- Résumé page: the list is titled "What they work on" for direct prospects, with a note under 3
  topics. Settings → Outreach has the waiting period. The dashboard shows the two new counts and
  targets, and "Coming next" names Phase 8.

- [ ] **Step 1: Write the failing tests**: one test per behaviour above, by visible text and role,
  with mocked API answers as in `Phase6.test.tsx`; plus backend
  `test_detail_shows_signal_position_and_policy`.
- [ ] **Step 2: Run** `npm test -- Phase7`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm test`, `npm run build` and the backend test. Expected: PASS.
- [ ] **Step 5: Commit** `Show direct applications in the app`.

## Step 7.2: startups

### Task 10: Startup Hunter runs

**Files:**
- Create: `backend/src/prospectai/agents/startup_hunter.md`
- Modify: `agents/__init__.py`, `agents/result_format.md`, `schemas/research.py`,
  `schemas/research_api.py`, `services/research_tasks.py`, `api/research.py`
- Test: `backend/tests/test_direct_runs.py`

**Interfaces (produced):**
- `AGENT_POSITIONS: dict[ResearchAgent, tuple[WantedPosition, ...]]` in `research_tasks.py`.
- `RunRequest` and `RunCreate` gain `position: WantedPosition | None` and `fields: list[str]`;
  `TaskSearch` gains `position: str | None`, `fields: list[str]`, `exclude_organizations:
  list[str]`.
- `known_organizations(session, kind: ProspectKind, *, demo: bool) -> list[str]`, newest first, at
  most `MAX_EXCLUDE_URLS`.
- `AgentOut` gains `positions: [{id, label}]`, `fields: list[str]` and `max_count: int`.
- `ResultItem` gains `signal: ResultSignal | None`, `group: ResultGroup | None` (name, url),
  `application_policy`, `application_policy_quote`, `application_policy_url`; `ResultChannelType`
  gains `contact_form`. All optional, so other agents' results stay valid.

Messages, exact: `Add at least one target role in Profile first.`, `Choose the position you are
looking for.`, `This agent finds at most 10 results per run.`

- [ ] **Step 1: Write the failing tests**

```python
def test_run_needs_role_and_position(...): ...
def test_count_defaults_to_5_and_stops_at_10(...):    # a campaign target of 50 gives 10
def test_task_payload(...):     # position label, exclude_organizations; no name, contact details, country
def test_known_startups_are_excluded(...): ...
def test_agent_list_has_positions(...): ...
def test_prompt_contains_the_rules(...):   # 183 days, 10 years, 250 employees, no social networks
def test_result_guide_example_is_valid(...):   # a startup example in result_format.md validates
def test_other_agents_reject_a_position(...): ...
```

- [ ] **Step 2: Run** `pytest tests/test_direct_runs.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** The agent text follows spec §2.
- [ ] **Step 4: Run** the tests plus `tests/test_research_tasks.py tests/test_research_schemas.py
  tests/test_exchange_files.py`. Expected: PASS.
- [ ] **Step 5: Commit** `Add Startup Hunter`.

### Task 11: Importing startups

**Files:**
- Create: `backend/src/prospectai/services/direct_import.py`
- Modify: `services/research_import.py`, `services/scoring.py`
- Test: `backend/tests/test_startup_import.py`, `tests/test_scoring.py`

**Interfaces (produced):**
- `DirectItemError(ValueError)`; `CheckedItem(item: ResultItem, signal: DirectSignal, warnings:
  list[str])`; `check_startup(item: ResultItem, *, today: date) -> CheckedItem`: pure, drops
  contacts and channels from denied hosts (`is_denied_host`) and unquoted policies with a warning.
- `ResearchImporter._store_direct_item(index, checked, run) -> ItemOutcome`, shared by both types.
- `Subject` gains `goal_terms: tuple[str, ...] = ()` and `signal_year: int | None = None`.

Rejection reasons, exact: `No growth sign with a source.`, `The growth sign has no date.`, `The
growth sign is older than 6 months.`, `The growth sign is dated in the future.`, `The page of the
growth sign is not in the evidence.`, `No website is given.`, `No published way to contact them.`

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("change, reason", REJECTIONS)   # every reason above
def test_rejected(...): ...
def test_183_days_is_accepted_and_184_is_not(...): ...
def test_growing_team_without_date_uses_the_reading_date(...): ...
def test_accepted_startup(...):     # kind, signal, direct_request, opportunity.url == website, posted_at
def test_two_startups_on_one_news_page(...): ...
def test_page_already_stored_for_a_client(...):   # both prospects exist, client opportunity unchanged
def test_known_startup_in_another_campaign_is_a_duplicate(...):  # evidence and CTO added, newer sign wins,
                                                                 # older sign does not
def test_linkedin_contact_is_dropped_with_a_warning(...): ...
def test_policy_without_quote_is_dropped(...): ...
def test_startup_relevance_and_freshness(...):    # role in the description counts fully; reason names the sign
def test_professor_relevance_and_freshness(...):  # field terms; last year full, two years ago half
def test_job_client_research_scores_are_unchanged(...): ...
```

- [ ] **Step 2: Run** both files. Expected: FAIL.
- [ ] **Step 3: Implement.** Store `url_normalized` as `startup:` plus the normalized website, and
  look up the opportunity by that key only. `dedupe_key` is `startup:<organization id>`; the
  existing prospect is searched by type, organization and demo flag in every campaign.
- [ ] **Step 4: Run** the tests plus `tests/test_research_import.py`. Expected: PASS.
- [ ] **Step 5: Commit** `Import startups`.

### Task 12: Contact forms and the search form

**Files:**
- Modify: `services/html_extract.py`, `services/sources/websites.py`, `services/contact_intel.py`
- Modify: `frontend/src/pages/Research.tsx`, `pages/Prospects.tsx`, `pages/Campaigns.tsx`
- Test: `backend/tests/test_websites.py`, `frontend/src/test/Phase7.test.tsx`

**Interfaces:** `Page.has_message_form: bool` (a `<form>` that contains a `<textarea>`);
`SiteFindings.contact_forms: list[ReadPage]`, only pages whose URL contains contact, kontakt or
nous-contacter.

- [ ] **Step 1: Write the failing tests**

```python
def test_contact_page_with_form_is_recorded(...): ...
def test_newsletter_and_search_forms_are_not(...): ...
```

  Frontend: position is required before "Create"; the run note shows "about 11 Claude runs" for 5
  results next to the daily limit; a missing target role links to Profile; Prospects and Campaigns
  offer "Startups" and "Professors".
- [ ] **Step 2: Run** `pytest tests/test_websites.py -q` and `npm test -- Phase7`. Expected: FAIL.
- [ ] **Step 3: Implement.** The note is `1 + 2 × count`.
- [ ] **Step 4: Run** both suites and `npm run build`. Expected: PASS.
- [ ] **Step 5: Commit** `Add startup search to the app`.

**Checkpoint:** startups work from search to email file. Run the full backend and frontend suites.

## Step 7.3: professors

### Task 13: Professor Hunter runs

**Files:**
- Create: `backend/src/prospectai/agents/professor_hunter.md`
- Modify: `agents/__init__.py`, `agents/result_format.md`, `services/research_tasks.py`
- Test: `backend/tests/test_direct_runs.py`

**Interfaces:** `check_fields(fields: list[str]) -> list[str]` in `research_fields.py`: known
labels in any case, own fields cleaned, duplicates removed, at most 5 own fields of at most 60
characters.

Messages, exact: `Choose at least one research field.`, `Add at most 5 fields of your own.`

- [ ] **Step 1: Write the failing tests:** `test_professor_run_needs_position_and_field`,
  `test_own_fields_are_limited`, `test_professor_task_payload` (fields, qualifications, no target
  roles), `test_known_groups_are_excluded_with_their_university` ("Data Systems Group, Example
  University"), `test_professor_prompt_rules` (official profile, year limit, group statement, no
  social networks).
- [ ] **Step 2: Run** `pytest tests/test_direct_runs.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** The agent text follows spec §2.
- [ ] **Step 4: Run** the tests plus `tests/test_exchange_files.py`. Expected: PASS.
- [ ] **Step 5: Commit** `Add Professor Hunter`.

### Task 14: Importing professors and research groups

**Files:**
- Modify: `services/direct_import.py`, `services/research_import.py`, `services/contact_intel.py`,
  `services/prospect_queries.py`, `services/tracking.py`, `services/exports.py`, `api/drafts.py`,
  `schemas/research_api.py`
- Test: `backend/tests/test_professor_import.py`

**Interfaces:**
- `check_professor(item: ResultItem, *, today: date) -> CheckedItem`.
- `ResearchImporter._group(university: Organization, item: ResultItem, demo: bool) ->
  Organization`: by the professor's stored address, then by parent and normalized name, else new
  with the university's country and no domain.
- `OrganizationOut` gains `parent_name`. Lists, drafts, tracker and exports use
  `organization_label`.

Rejection reasons, exact: `No publication or project with a source.`, `The publication or project
is older than two years.`, `No official page of the university is in the evidence.`, `The page of
the publication or project is not in the evidence.`, `No professor or group leader is named.`, `No
published way to contact them.` Tool refusal: `Website tools are not available for research
groups.`

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("change, reason", REJECTIONS)
def test_rejected(...): ...
def test_year_limits(...):                      # this year and two before accepted, three before and next not
def test_two_professors_one_university(...):    # two groups, one parent; shared office address on both;
                                                # neither list contains the other professor's address
def test_university_channel_without_a_link_is_hidden(...): ...
def test_professor_without_a_named_group(...):  # the group has the professor's name and profile page
def test_same_address_in_a_renamed_group_is_a_duplicate(...): ...
def test_company_with_the_same_name_as_a_group(...):   # never matched to the group
def test_group_tools(...):                      # scan, set website and Hunter refused; register uses the parent
def test_search_and_label(...):                 # found by "Example University"; "Data Systems Group, Example University"
def test_register_data_counts_for_the_group_score(...): ...
```

- [ ] **Step 2: Run** `pytest tests/test_professor_import.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Item channels are stored on the university, each with a second
  Evidence row that carries both `contact_channel_id` and `opportunity_id`. `_organization` ignores
  rows of type `research_group`. The official page check is `same_site` with the university domain.
- [ ] **Step 4: Run** the tests plus `tests/test_research_import.py tests/test_websites.py
  tests/test_registries.py tests/test_history_and_exports.py`. Expected: PASS.
- [ ] **Step 5: Commit** `Import professors`.

### Task 15: Professors in the app

**Files:**
- Modify: `frontend/src/pages/Research.tsx`, `pages/ProspectDetail.tsx`,
  `components/OrganizationTools.tsx`
- Test: `frontend/src/test/Phase7.test.tsx`

- [ ] **Step 1: Write the failing tests:** the seven fields are checkboxes and at least one is
  required; own fields use `TagInput` and stop at 5; the group page shows the university; website
  tools are hidden for groups.
- [ ] **Step 2: Run** `npm test -- Phase7`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm test` and `npm run build`. Expected: PASS.
- [ ] **Step 5: Commit** `Add professor search to the app`.

### Task 16: Demo data, docs and final checks

**Files:**
- Modify: `services/demo.py`, `backend/tests/test_demo_and_prospects.py`, the documents named in
  spec §10, `docs/INSTALLATION.md`

- [ ] **Step 1: Write the failing test** `test_demo_has_a_startup_and_a_professor`: both import
  through the normal checks, nothing is fetched, and removing the demo leaves no rows.
- [ ] **Step 2: Implement** the two demo items and make the test pass.
- [ ] **Step 3: Update the docs.** Phase 7 is direct applications, production readiness becomes
  Phase 8 and the benchmark Phase 9, everywhere these numbers appear outside `docs/plans` and
  `docs/specs`. `PROGRESS.md` lists the live searches as not verified.
- [ ] **Step 4: Run everything:** `pytest`, `ruff check .`, `ruff format --check .`, `npm test`,
  `npm run build`, `python scripts/privacy_audit.py`. Expected: all pass.
- [ ] **Step 5: Check in the running app** with demo data, a scratch data folder and a free port,
  so the user's own app and data are not touched: search form,
  "Who to write to", warning, résumé choice and email file for one startup and one professor.
- [ ] **Step 6: Commit** `Add demo data and docs for direct applications`.

The user then runs one real search of each type with their own Claude login (spec §9).
