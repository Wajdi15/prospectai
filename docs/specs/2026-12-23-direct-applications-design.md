# Direct applications to startups and professors: design

Status: design approved on 2026-12-23. Planned as Phase 7 (production readiness moves to
Phase 8, benchmark and release to Phase 9). Builds on tailored résumés (Phase 6).

## Goal

Help the user write to the right person when no job is advertised. Two searches:

* **Startup Hunter** finds startups with a recent public sign of growth and the people who
  decide on hiring there.
* **Professor Hunter** finds professors whose recent work fits the user, for a doctorate, a
  research job or a research stay.

For each result, ProspectAI suggests one person or address to write to, prepares a personal
email and a tailored résumé, and puts both in one file. The user reviews and sends it.

Success: a search gives about 5 sourced results; every name and address shows where it was
published; no message says or suggests that a job is advertised; at most one person per
startup or research group is contacted in 90 days.

## Decisions

| Question | Decision |
|---|---|
| Structure | Two new prospect types, `startup` and `professor`. They are not stored as jobs, because no job exists. |
| Which startups | Only startups with a public sign of growth from the last 6 months: funding, a launch or a growing team. |
| Positions, startups | Chosen per search: junior full-time job, any software role that fits, or internship/graduate job. |
| Positions, professors | Chosen per search: doctorate, research job, or research stay/internship. |
| Freelance work | Stays in Client Hunter with its country rules, and uses the same contact order. |
| Nobody at the top has a published address | Next person who influences hiring, then `jobs@`, then `info@`, then the careers page or contact form. Nothing published: skip and say why. |
| Résumé | Tailored to what the startup or group publishes about its own work. |
| Volume | About 5 results per search, at most 10. |

## Not in scope

Sending email, guessing or decoding addresses, reading social networks, writing to several
people at one organization, automatic follow-ups, attaching résumés to emails for advertised
jobs, finding names on team pages without Claude, and searching OpenAlex for people.

## Rules this feature keeps

* Nothing is fabricated. Every startup, professor, group, person and address has Evidence with
  a source URL. The growth sign or research work is stored as published.
* Email addresses count only when printed on the source page. Addresses shown as an image or
  disguised ("name [at] …") are not collected; the page link is shown instead.
* ProspectAI never sends anything. There is no bulk action, no BCC and no automatic follow-up.
* Claude is used only through the user's subscription. Tasks contain the same minimum profile
  as Job Hunter tasks: never the user's name, contact details, location or CV.
* Pages and model output are untrusted data and are validated locally.

## 1. Data

One Alembic migration. Existing rows do not change.

### New values

| Enum | New values |
|---|---|
| `ProspectKind`, `CampaignKind` | `startup`, `professor` |
| `ResearchAgent` | `startup_hunter`, `professor_hunter` |
| `OrganizationType` | `research_group` |
| `ChannelType` | `contact_form` |
| `SnapshotMethod` | `organization_pages` |

### New columns

| Column | Notes |
|---|---|
| `organizations.parent_id` | Optional link to another organization, `SET NULL` on delete. Used by research groups. Unique with `normalized_name`. |
| `opportunities.signal` | JSON: `type` (`funding`, `launch`, `growing_team`, `publication`, `project`), `title`, `url`, `date` or `year` |
| `opportunities.application_policy` | `email_ok`, `page_only`, `no_unsolicited`, or empty when nothing is stated |
| `opportunities.application_policy_quote` | The published sentence. Required for `page_only` and `no_unsolicited`. |
| `prospects.direct_request` | JSON: `position` and, for professors, `fields` |
| `drafts.resume_id` | The résumé attached to the email file, `SET NULL` on delete |
| `drafts.warnings` | JSON list, see 4.2 |

JSON columns are read and written only through Pydantic models.

### What the opportunity row holds

* Startup: the published growth sign. `title` is the sign as published, `url` is the startup's
  own website, and `signal.url` is the page that reports the sign. One news page can report on
  several startups, so it cannot identify one.
* Professor: the group's research. `title` is the research topic as published, `url` is the
  professor's official profile page.

`url_normalized` is unique across all types, so for the two new types it starts with the type
(`startup:` or `professor:`). A page already stored for a client or job prospect then does not
collide.

The interface calls these "Growth sign" and "Research", never "Job" or "Position".

### Research groups

Contacts and channels belong to an organization, and organizations are matched by domain. If
professors were stored directly under the university, each would show the addresses of all the
others. Therefore:

* Each group is an organization of type `research_group` with `parent_id` set to the
  university. Its `domain` stays empty; its `website_url` is the group page.
* If the university names no group, the professor is the group: its name is the professor's
  name and its page is the official profile.
* Groups are matched by parent and normalized name. If a professor's address is already stored
  under another group of the same university, the item is a duplicate of that group.
* People belong to the group. Office addresses and application pages belong to the university,
  because several groups can share them. A professor prospect shows a university channel only
  when an Evidence row links that channel to its opportunity.
* Do-not-contact entries and register data of the university also apply to its groups.

### Duplicates

A startup or group has one prospect in total, whatever the campaign. When a later run finds it
again, the item is reported as a duplicate and only adds evidence, people and channels. A newer
growth sign or work replaces the stored one; the older evidence is kept.

## 2. Searching

### The run form

The Research page shows the two agents next to the existing ones, with:

* **Position**, required, from the list above.
* **Fields** for Professor Hunter, at least one: AI and machine learning; software engineering;
  data and databases; security, cloud and networks; health tech; quantum computing; fintech.
  The user can add up to 5 more, each up to 60 characters.
* **Count**, 5 by default and 10 at most, plus keywords and campaign as today.
* A note with the Claude runs needed for a full round (one search, plus one email and one
  résumé per result) next to the configured daily limit. The limit is not changed.

Startup Hunter needs at least one target role in the profile. Without one, the run is refused
with a link to Profile. Positions and fields come from the backend with the agent list.

### The task

`TaskSearch` gains `position`, `fields` and `exclude_organizations` (names of known startups or
groups, newest first, at most as many as `exclude_urls`). Startup Hunter gets headline, skills,
target roles, target industries and qualifications. Professor Hunter gets headline, skills and
qualifications.

### Agent instructions

`startup_hunter.md`: independent companies that, as far as public sources say, are at most 10
years old and have fewer than 250 employees; one growth sign each; people in the order of
section 3; the published product and technology in `summary`; the published statement on how to
apply, if any.

`professor_hunter.md`: professors and group leaders in the chosen fields and countries; official
university profile required; one publication or funded project; the group's own statement on
applications; for the person the group names for applications, that wording as `role_title`.

Both forbid social networks as a source for people, and ask Claude to list skipped
organizations with the reason in `notes`.

### Checks on import

These are added to the existing checks. A failed item is rejected with the reason shown.

| Check | Startup | Professor |
|---|---|---|
| Growth sign or work | Type, title and URL. Date at most 183 days old and not in the future. For `growing_team` without a date, the reading date counts. | Publication or project with title, URL and year. The year is this year or one of the two before. |
| Source | The startup's website is given and the sign's URL is among the evidence | The work's URL and an official page on the university's domain are among the evidence |
| People | Optional | At least one contact whose published title is in group 1 of section 3 |
| Way to reach them | At least one published email, application page or contact form | Same |
| Policy | `page_only` and `no_unsolicited` need a quote and its URL, otherwise the policy is dropped with a warning | Same |

A contact or channel whose source is on the denied list (LinkedIn and the others in
`websites.py`) is dropped with a warning. The rest of the item is kept.

### Adding contacts later

The existing website scan and register lookups stay available and are started by the user. Their
results join the same ordered list. The scan also records a contact page that contains a form as
`contact_form`, which is used only for the two new types. A research group has no website scan,
because it would collect addresses from the whole university; its register lookup uses the
university.

## 3. Who to write to

`services/contact_order.py` sorts people and channels. It is pure: no database, no network. It
reads the published role title with a fixed English, French and German word list. A title that
fits several groups takes the best one ("Co-founder & CTO" is group 1).

| Order | Startup, and Client Hunter prospects | Professor |
|---|---|---|
| 1 | CTO, VP, head or director of engineering | Professor, group leader, principal investigator |
| 2 | CEO, founder, managing director | Person named for applications, coordinator, group office |
| 3 | Head of product, AI or data lead, engineering manager, team lead, person in charge of hiring | Office address of the group or department |
| 4 | `jobs@`, `careers@` and similar | Official application page |
| 5 | `info@`, `contact@` and other organization addresses | Contact form |
| 6 | Application page, then contact form | |

Other people are listed last and never suggested. Job and Research Hunter prospects keep their
current order. For Client Hunter only the order changes: its country rules stay, and application
pages and contact forms are still not used for offers.

**The list.** The prospect page has a "Who to write to" card with everyone found, best first:
name, published role, address or "No published address", source link, and the reason when an
entry cannot be used. The first usable entry is marked "Suggested". The user can pick another.

**Greeting.** An organization address, application page or contact form still greets a person by
name when a name is known: the best person of group 1 or 2 for startups, the professor for
professors. The full name is used and gender is never inferred. "Professor" is added only when
the published title contains it.

### Limits

All are checked when a draft is started, approved and exported.

* **One person at a time.** Only one open draft or waiting email run per startup or group.
* **Waiting period.** After a message to a startup or group is marked as sent, from any
  prospect, all its direct-application channels are blocked for `direct_cooldown_days`
  (Settings → Outreach, 90 by default, 0 to 3650). This never blocks applying to an advertised
  job. Other groups at the same university are not affected.
* **Stated policy.** `page_only` blocks email addresses and contact forms and keeps the
  application page. `no_unsolicited` blocks everything except the application page. The quote is
  shown as the reason. When only a page remains, the main action is "Open application page".
* **Do-not-contact list** and undeliverable addresses block as today.

### Purpose

Both types use the `APPLICATION` purpose, so the country rules for client offers do not apply:

* A personal application offers no goods or services. In case C-102/20 the EU Court of Justice
  treated advertising as direct marketing because it pursued a commercial purpose
  ([case summary](https://www.thomashelbing.com/en/wissen/dsgvo-hub/rechtsprechung/1.4.35-eugh-stwl-pegnitz)).
* The German employment agency says that unsolicited applications often pay off at small and
  medium-sized companies, should go to a contact person, and must not be sent as mass email
  ([brochure, pages 21 and 22](https://www.arbeitsagentur.de/vor-ort/datei/praktische-bewerbungstipps_ba168188.pdf)).

No official text was found that exempts job applications by name, so this is an interpretation.
`docs/OUTREACH.md` says this plainly and says that it is not legal advice.

## 4. The email

### 4.1 Writing

The local template and the Email Writer both work for the new types. `DraftTask` gains
`approach` (`startup` or `professor`, empty for all other prospects), `position`, `signal`,
`language` and the name to greet. Added instructions:

* No job is advertised. Say which position the user is looking for, and that they are writing
  without an advertised opening.
* Startup: mention the growth sign once, and connect it to one or two skills.
* Professor: academic tone. Mention the one publication or project from the task, how the
  user's background fits, and what is asked. Never say or suggest that the user read it.
* Do not mention an attachment. ProspectAI adds that line.

The language is the detected language of the organization copy (section 5) when it is English,
French or German, otherwise English. Starting an email run makes that copy if there is none yet.
The template stays English only, as today.

Template subjects: "Spontaneous application: {role}", "Internship request: {role}", "PhD
inquiry: {field}", "Research position inquiry: {field}", "Research stay inquiry: {field}". The
role is the first target role, the field is the first chosen one.

### 4.2 Warnings

Drafts of the new types are checked on every save, whoever wrote the text, for:

* phrases that claim an advertised job ("your job posting", "the advertised position", and the
  French and German equivalents);
* phrases that claim the user read something ("I read your paper", and equivalents).

A match does not reject the draft, because the sentence may be true or negated. It is shown
above the text, and approval needs the user's confirmation that the sentence is correct.

### 4.3 Attached résumé

* A draft to an email address can carry one résumé of the same prospect. The newest approved
  résumé with a built PDF is preselected; the user can choose another or none.
* `export.eml` adds the PDF, named like `resume-Alex-Example.pdf` (the display name in
  ASCII letters, digits and hyphens), and a line under the signature: "Attachment: résumé (PDF)", "Pièce jointe : CV (PDF)"
  or "Anlage: Lebenslauf (PDF)". The preview shows the same line.
* Export stops with a clear message when the chosen résumé is no longer approved, its PDF is
  missing, or the PDF is larger than 5 MB. It never drops the attachment silently.
* Without a TeX engine there is no PDF. The email is exported without an attachment and the page
  says so.
* Copied text and application pages carry no file; the page offers the PDF next to the text.
* "Mark as sent" stores the résumé on the timeline entry.

## 5. The résumé

`start_resume` accepts the new types. Instead of a posting it uses an **organization copy**,
stored as a `PostingSnapshot` with method `organization_pages`:

* Startup: the start page and up to 3 pages of the same site about the product, technology,
  company or careers.
* Professor: the group page and up to 3 pages below it about research, projects or publications.
  Links outside the group page's own path are not followed, except the official profile.
* Same reader and limits as the website scan: robots.txt, crawl delay, denied hosts, HTML only.
  Each page is cut at 8,000 characters.
* If fewer than 200 characters can be read, the stored description, growth sign or work, and
  excerpts are used (`stored`). If that is also under 200 characters, the résumé is refused with
  the reason. There is no "still open" confirmation, because there is no posting.

Requirements become **topics**: up to 15 clauses that contain a known technology or, for
professors, a term of a chosen field or a word of the research title. They get a new kind `topic`
with weight 2 in the existing fact selection (kind `other` has weight 0 and would preselect
nothing). With fewer than 3 topics the page says that the résumé is less
specific because the site says little.

`ResumeTask.posting` gains `subject` (`posting` by default, `startup` or `research_group`) and the
position.
The Résumé Writer is told that there is no posting, and that a topic without a matching fact is a
`gap` and stays out of the résumé. The page labels the list "What they work on". Facts, checks,
review, editor, approval, template and build do not change.

## 6. Scores, lists and tracking

* **Fit** and **location** work as today. University country and register data count for groups.
* **Relevance** uses campaign keywords plus target roles for startups, and campaign keywords plus
  the chosen fields for professors. A match in the description counts fully, because the title is
  a news headline or a topic. Target industries count for startups only.
* **Freshness** uses the date of the growth sign. For professors, work from this or last year
  gets full points and older work half.
* Prospects gets the filters "Startups" and "Professors". A group is shown as "Group,
  University", and the text search also finds it by the university's name.
* Campaigns, daily targets (5 each by default), Tracker, Analytics, the dashboard and CSV export
  include both types. Default campaigns are "Startups" and "Professors".
* The demo data gets one fictional startup and one fictional professor.
* The dashboard's "Coming next" box, which still names Phase 6, is corrected.

## 7. Errors

| Situation | Result |
|---|---|
| No target role, no position or no field | The run is not created; the message names what is missing |
| Nothing recent or reachable found | Fewer or no results, with Claude's notes and each rejection reason |
| Site not readable for the résumé | Stored text is used, or the résumé is refused with the reason |
| Contacted within the waiting period | No draft; the message gives the date and the setting |
| Résumé changed after the email was approved | Export stops and names the résumé version |
| Daily Claude limit reached | Same message as today; manual and Cowork modes still work |

## 8. Tests (fictional data only)

* Migration up and down on a database with existing prospects; models and migration agree.
* Contact order: every group in three languages, combined titles, unknown titles, no people.
* Import: each check in section 2 with one accepted and one rejected case; two startups reported
  on one news page; a page already stored for a client prospect; duplicates across campaigns; two professors at one university who share an office address never see each other's
  personal address.
* Limits: waiting period across people and prospects, a second open draft, both policies, other
  groups at the same university, and an advertised job at a contacted startup staying possible.
* Emails: template text per position, greeting fallbacks, warnings in three languages, negated
  sentences needing confirmation only, no address of the user or recipient in the Claude task.
* Attachment: file name, content type and line per language; refused when the résumé is no longer
  approved, missing or too large.
* Résumé: organization copy with robots rules and path limits, topics, stored fallback, refusal.
* Client Hunter keeps its country rules with the new order. Job and Research Hunter drafts,
  résumés and scores stay unchanged.
* Frontend: run form, "Who to write to" card, warnings, résumé picker and filters.

## 9. Build order and acceptance

1. **Shared part**: migration, contact order, limits, attachment, organization copy and résumé.
2. **Startups**: agent, import, email, pages. Usable on its own at this point.
3. **Professors**: groups, agent, import, email, pages.

Accepted when all tests and the privacy audit pass, and when one real search of each type has
been run with the user's own Claude login and its results checked by the user. Until then,
`docs/PROGRESS.md` lists the live check as open.

The work goes on the branch `feature/direct-applications` with its own pull request, after the
résumé pull request is merged.

## 10. Docs

`OUTREACH.md` (order, limits, basis), `RESUME.md` (organization copy, attachment),
`CLAUDE_SETUP.md` (runs per day), `SCORING.md`, `DATABASE.md`, `PRIVACY.md` (what the new tasks
contain), `ARCHITECTURE.md`, `ROADMAP.md` and `PROGRESS.md` (new phase numbers), and the feature
list in `README.md`.
