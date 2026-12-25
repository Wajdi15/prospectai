# Tailored résumés

For a job, research, startup or professor prospect you choose, ProspectAI helps you produce a
résumé in **your own LaTeX design** that puts forward what the posting asks for or, when no job
is advertised, what the startup or research group works on. Every line comes from facts you
approved: your CV, your public GitHub repositories, your portfolio text and entries you type.
You review, edit, build and export the résumé, and you submit the application yourself.

ProspectAI never submits an application and never invents a line. Claude (in your own Claude
mode, with no API key) only picks and rewords approved facts. ProspectAI checks the result and
writes all the LaTeX itself.

## The workflow

1. **Build your fact bank** (Profile → Facts for résumés): import suggestions from your CV,
   GitHub or a pasted portfolio page, or add entries by hand. Approve what is true.
2. **Add your template** (Settings → Résumé): your own `.tex` file with marked blocks, and
   the seven commands it must define. The check lists problems with line numbers.
3. Open the prospect and choose **Tailor résumé**. ProspectAI re-checks the posting, picks the
   language, lists the requirements and pre-selects the facts that match. For a startup or
   professor it reads a few of their own pages instead
   (see [Startups and research groups](#startups-and-research-groups)).
4. Adjust the selection, then **Write with Claude**. This creates a Résumé Writer run in your
   Claude mode. Import its result (or let Claude Code return it).
5. Read the summary, each bullet and the facts behind them. Edit, reorder, remove or add
   bullets, and edit or remove the summary. Optionally run **Review with Claude**.
6. **Approve**, then **Build**. Download the `.tex`, the `.pdf` and a ZIP of the sources.
7. Send the application yourself. When you log "Application sent" on the prospect page, pick
   the résumé version you sent. An email file for a startup or professor can contain the PDF
   ([OUTREACH.md](OUTREACH.md#the-attachment)).

## Facts

The fact bank is local. It has **entries** (a job, project, degree, certification or other
item) and, under each entry, **statements** (one achievement, up to 500 characters).

| Entry field | Notes |
|---|---|
| Kind | `job`, `project`, `education`, `certification` or `other` |
| Title, organization, location | As written by you or the source |
| Dates | Free text such as "2022 – present". Never normalized or rewritten |
| URL | Optional, http(s) only |
| Technologies | Skill names from the same vocabulary as profile skills; for a statement they are detected from its text and can be edited |
| Source | `cv`, `github`, `portfolio` or `manual`, with the CV line, repository URL or page URL |
| Status | `suggested`, `approved` or `rejected` |

Rules:

* Only **approved** statements of an **approved** entry can be used. Approving an entry does
  not approve its statements, and the other way round.
* Entries and statements you add by hand are approved at once. Imports are always
  suggestions, shown with their source and excerpt so you can check them.
* A re-import never duplicates a fact and never changes an approved or edited fact. A fact
  you rejected is kept, so it is not suggested again. **Show rejected** lists rejected facts,
  and **Restore** approves one again. Adding by hand a fact that matches a rejected one is
  refused with a pointer to **Show rejected**.
* Approved facts can be edited (an entry's kind, fields and technologies; a statement's text
  and technologies), rejected or deleted (after a confirmation). A résumé that cites a fact
  you changed this way is flagged and must be fixed before it is approved or built again (see
  [The editor and lifecycle](#the-editor-and-lifecycle)).
* Demo facts are kept apart: a demo résumé uses only demo facts, and a real résumé never uses
  a demo fact. Demo facts are marked "Demo (fictional)".
* Entries of kind `other` can be stored but are not sent to the writer and are not rendered:
  the template has no block for them.
* A skill you type into a résumé that is not an approved profile skill or a technology of an
  approved fact is **flagged**, not refused.

### Imports

* **CV**: splits the CV text you already uploaded (nothing is read again from the file) by
  section headings in English, French and German, for example Experience, Expérience,
  Berufserfahrung, Projects, Projets, Projekte, Education, Formation, Ausbildung,
  Certifications, Zertifikate. A line with a date range starts an entry, and bullet lines
  under it become statements. Lines with email addresses, phone numbers or profile links are
  skipped. Every suggestion keeps the original line. Lines in the form "Title, Organization"
  are not split: the whole line becomes the title.
* **GitHub**: enter a username (letters, digits and hyphens, at most 39 characters).
  ProspectAI lists the user's own repositories through `api.github.com` (at most 3 pages of
  100), with no token. Forks and archived repositories are marked. You tick repositories;
  for each one ProspectAI reads the README (capped at 64 KB). Each becomes a suggested
  project (name, URL, language and topics mapped to skills, the years from creation to last
  push) with suggested statements from the description and the first README paragraph
  (at most 500 characters, Markdown removed). Details of what GitHub receives and the
  allowance are in [SOURCES.md](SOURCES.md).
* **Portfolio**: paste the page text (at most 50 KB) and the page URL. The URL is recorded as
  the source and **never fetched**, so JavaScript-rendered sites work. Blocks separated by
  blank lines whose first line is short (80 characters or fewer, no final full stop) and are
  followed by text become suggested projects with one statement. Other text is ignored.
* In all imports, lines with an email address, a phone number (international or national), a
  LinkedIn address or a `mailto:` link are dropped, so a contact block never becomes a fact.
* **By hand**: add, edit, reorder and delete entries and statements.

## The template

Settings → Résumé accepts one `.tex` file (at most 256 KB, UTF-8), optional `.cls` and `.sty`
files (256 KB each) and optional PNG or JPEG images (2 MB each, signature checked). At most
10 files and 5 MB in total. File names may contain only letters, digits, `.`, `_` and `-`.
Uploading replaces the stored template; a refused upload leaves the old one in place. Files
are stored in `<data root>/resume/template/` and are never executed by ProspectAI.

### Markers

Mark the blocks ProspectAI may rebuild, each on its own line:

```tex
% prospectai:begin experience
...anything here is replaced...
% prospectai:end experience
```

The blocks are `summary`, `experience`, `projects`, `skills` and `education`. Each can appear
once, blocks cannot be nested, and they can come in any order. Everything outside the markers
(your header, contact details and layout) is copied as it is. Jobs go to `experience`,
projects to `projects`, and degrees and certifications to `education`.

### The seven commands

Inside the blocks ProspectAI writes only these commands. Your template must define each one
that the present blocks use (in the `.tex`, `.cls` or `.sty`, with `\newcommand`,
`\renewcommand`, `\providecommand` or `\def`):

| Command | Used for |
|---|---|
| `\paSection{title}` | Section heading, in the résumé's language |
| `\paSummary{text}` | The summary paragraph |
| `\paEntry{title}{organization}{dates}{location}` | One job, project, degree or certification |
| `\paItemsBegin` | Start of an entry's bullets |
| `\paItem{text}` | One bullet |
| `\paItemsEnd` | End of an entry's bullets |
| `\paSkills{text}` | The skills line |

Settings shows this starter snippet. Adapt each definition to your own macros, for example
`\newcommand{\paEntry}[4]{\resumeSubheading{#1}{#3}{#2}{#4}}`.

```tex
\newcommand{\paSection}[1]{\section*{#1}}
\newcommand{\paSummary}[1]{#1\par}
\newcommand{\paComma}[2]{\ifx\relax#1\relax\else\ifx\relax#2\relax\else, \fi\fi}
\newcommand{\paEntry}[4]{\par\noindent\textbf{#1}\paComma{#1}{#2}#2 \hfill #3\paComma{#3}{#4}#4\par}
\newcommand{\paItemsBegin}{\begin{itemize}}
\newcommand{\paItem}[1]{\item #1}
\newcommand{\paItemsEnd}{\end{itemize}}
\newcommand{\paSkills}[1]{#1\par}
```

### The template check

It runs on upload and before every build: valid UTF-8, markers balanced and known, every
command used by the present blocks defined, every referenced image present. Problems are
listed with line numbers, and a résumé cannot be built while the check fails.

### Section titles

Settings has one editable title per block and language. Defaults:

| Block | English | French | German |
|---|---|---|---|
| summary | Summary | Profil | Profil |
| experience | Experience | Expérience professionnelle | Berufserfahrung |
| projects | Projects | Projets | Projekte |
| skills | Skills | Compétences | Kenntnisse |
| education | Education | Formation | Ausbildung |

### How text reaches LaTeX

All text is escaped (`\ { } $ & # ^ _ % ~` and control characters), so text such as
`\input{/etc/passwd}` or `\write18{...}` is printed, never run. Entry titles, organizations,
dates and locations are copied from your facts, never from Claude's output. Links must be
http(s).

## Engines and building

Settings → Résumé chooses the engine: `pdflatex` (default), `xelatex` or `lualatex`, found on
your `PATH` or at an absolute path you enter (the file name must match the engine). Both
**TeX Live** and **MiKTeX** are supported; ProspectAI detects MiKTeX from the engine's version
output.

Every build copies the template into a new temporary folder in the cache folder, writes
`resume.tex` there and runs the engine with:

| Engine | Safety flags |
|---|---|
| TeX Live | `-no-shell-escape -interaction=nonstopmode -halt-on-error -file-line-error` |
| MiKTeX | `--disable-write18 --disable-installer -interaction=nonstopmode -halt-on-error` |

The command is always a list (no shell), standard input is closed, the environment sets
`openin_any=p`, `openout_any=p` and `shell_escape=f`, the run is stopped after 60 seconds,
and the engine runs a second time (never more) when its log asks for a rerun. The temporary
folder is deleted afterwards.

The page count is read with pypdf. The **page limit** is 1 by default and can be set from 1 to
3. A résumé becomes `prepared` only when:

* the PDF is within the page limit, or
* no engine was found, and the `.tex` was written and can be downloaded (with a ZIP of the
  template files), so you can compile it yourself.

A résumé over the limit, a template problem, a timeout or a failed compile leaves it
`approved`, with the reason shown on the résumé page and the end of the engine's log under
**Build log** (redacted like other logs). Outputs are written to
`<data root>/resume/output/<résumé id>/` as `resume.tex`, `resume.pdf` and `build.log`, with
`facts.json`: a hash of each fact as it was, so that an email never carries a PDF with a fact you
reworded since. For a PDF from before this file existed, any later change of a cited fact counts.
The `.tex` and a ZIP of the sources can be downloaded whenever a `.tex` was written, also after
a failed build, so you can fix and compile it yourself. The PDF is offered only while the
résumé is `prepared` (the download answers 409 otherwise). Downloads need the request header
and are not cached. Characters the engine cannot typeset (for example some symbols with
`pdflatex`) make the build fail; the log shows where.

Before it renders anything, **Build** refuses while a writer or reviewer run of the résumé is
still open or the review found an unsupported claim, and it checks the content against your
facts as they are now (see [The editor and lifecycle](#the-editor-and-lifecycle)). An entry
whose kind has no block in the template stops the build instead of being left out. If the
résumé is edited, approved again or discarded while the engine runs, the result is not
stored and you are asked to build again.

## Starting a résumé: the posting re-check

For a job or research prospect, **Tailor résumé** re-checks the opportunity:

* A deadline in the past refuses the résumé.
* The posting URL is read again with the same safe client, robots.txt rules and page parser
  as the website source. If it answers **404 or 410**, the posting is gone and the résumé is
  refused: ProspectAI does not write résumés for postings that are gone. If the page cannot
  be read for another reason, or has less than 200 characters of text, the description
  stored with the opportunity is used instead, and you must confirm that you checked the
  official page and the posting is still open. The time is recorded.
* Demo postings are fictional and never fetched: their stored text is used.
* The text, the method (`page` or `stored`) and its SHA-256 are saved as a posting copy. A
  résumé always points to one copy; a changed posting gives a new copy, and each start gives
  a new résumé version for that prospect.

ProspectAI then splits the copy, without a model, into at most 30 requirements of at most
300 characters, labelled `required`, `responsibility`, `preferred` or `other` (cue words and
headings in English, French and German), and detects the language (English, French or German)
from stop words. Without a clear winner it is English. You can change the language.

Approved statements are ranked by overlap with the requirements (technology terms and words,
weighted 3 for required, 2 for responsibilities and 1 for preferred). Only statements that
match at least one requirement are pre-selected: at most 40 statements of at most 12
entries. Approved education and certification entries are always pre-selected. You see the
selection and can change it before the run: tick any other approved fact, or untick an
education entry. Only approved facts of the same kind as the résumé (demo or real) are
offered.

## Startups and research groups

A startup or professor prospect has no posting. **Tailor résumé** makes an **organization
copy** instead: the text of a few public pages, stored like a posting copy.

| | Startup | Professor |
|---|---|---|
| First page | Its website | The page of the group |
| More pages | Pages of its own site about the product, technology, company or careers | The professor's official profile, then pages below the group page about research, projects, publications or theses |
| Never read | Other sites, login pages, news, legal and privacy pages | Pages of other groups and colleagues, lists of people such as `/team`, other sites, login pages |

* At most 4 pages are used, each cut at 8,000 characters. After the first page (and the
  profile) at most 6 links are tried, and no new page is started after 60 seconds.
* When a startup's website is one page on a site shared with others, such as an incubator,
  only that page is read. The address of the group page decides which pages are its own: those
  below it. When the address cannot tell them apart from those of others, for example
  `/index.php?id=12`, only the group page and the profile are read. When it is the address of a
  list of people, such as `/team` or `/people?id=12`, only the profile is read.
* The same reader is used as for the website source: robots.txt, crawl delay, HTML only, and
  never social networks. It runs only when you click **Tailor résumé**, or **Ask Claude to
  write it** when there is no copy yet. The switch for the source **Official websites** does
  not change this.
* When all pages together have fewer than 200 characters, the stored description, the growth
  sign or research work and the excerpts are used. If these are also under 200 characters, the
  résumé is refused: "Too little is published about … to tailor a résumé."
* There is no question whether a job is still open. Demo organizations are never fetched.

**Topics** take the place of requirements. They are at most 15 parts of the copy, of at most
300 characters, that name a known technology or, for a professor, a term of your research
fields or a telling word of the research title. 8 places are kept for full sentences, so that
menus and publication lists cannot take them all. Topics have the weight 2 in the fact
selection. The page lists them under **What they work on**. With fewer than 3 it says that the
résumé is less specific, because the site says little about their work.

A topic without a matching fact is a gap and stays out of the résumé. A topic is never a fact
about you: numbers, technologies and claims are checked against your approved facts exactly as
for a posting. The editor, the review, the approval, the template and the build are the same
too.

## What Claude receives

The Résumé Writer runs as a research run in your Claude mode: Cowork through the exchange
folder, Claude Code with **no tools at all** and at most three turns, or manual chat by copy
and paste. The task (`prospectai.resume_task.v1`) contains:

* the language, the template's blocks and the limits (6 bullets per entry, 220 characters per
  bullet, 400 for the summary, 20 skills), and the rule to list every education and
  certification entry when the template has an education block;
* the posting title, organization and an excerpt of up to 4000 characters, marked as
  untrusted;
* the requirements (`R1`, `R2`, ...), the selected entries (`E1`, ...) with kind, title,
  organization, dates, location and technologies, the selected approved statements (`F1`,
  ...) and your approved profile skills with the technologies of the selected facts.

For a startup or professor, the excerpt comes from the organization copy and the requirements
are its topics. The task also says that it is about a startup or a research group, and which
position you look for. Email addresses, phone numbers and the names of people on your
do-not-contact list are taken out of the title, the organization, the excerpt and the topics. The
stored copy keeps them. Names of other people that the pages show can be in the excerpt.

It does **not** contain your name, contact details, country, work authorization, CV file or
CV text, nor facts you did not select, nor facts that are not approved, nor demo facts for a
real résumé (or real facts for a demo résumé). A selected fact whose text, title,
organization or location contains an email address or a phone number stops the run before
anything is written: "Fact '…' contains an email address or phone number. Edit it before
writing." Claude sees only local ids; the map back to database ids stays on your computer.
You can read the task file before you run it.

Claude returns `prospectai.resume_result.v1`: a summary, ordered entries with bullets, skills
and one coverage row per requirement, each citing facts. It can also decline when the facts
are too thin.

### Checks on Claude's result

The result is rejected, and the run marked failed with the reasons, when:

* it is not valid against the schema (extra fields are forbidden) or has another task id, or
  the résumé changed after the run started;
* it cites a fact or entry that is not in the task, or an entry that the template has no block
  for;
* a bullet or the summary cites no fact, or a bullet cites a fact of another entry;
* a number in a bullet or the summary (digits, decimals, thousands separators, percentages,
  `k`, `M` or `+` suffixes, magnitude words such as "million" or "Mio") does not appear in the
  cited facts, (for a bullet, also the entry's dates);
* a technology from the skill vocabulary in a bullet does not appear in the cited facts' text
  or technologies;
* a skill is neither an approved skill (a profile skill or a technology of an approved
  fact) nor a technology of a selected fact;
* it contains an email address, a URL (including bare `example.com/...` style domains,
  `www.`, `mailto:`), a phone number (international and national formats), a placeholder
  (`[...]`, `{{...}}`, `<...>`, TODO, XXX, lorem) or a backslash;
* it contains control or invisible characters, or a word that mixes Latin letters with
  Cyrillic or Greek;
* it breaks a limit, or a coverage row is inconsistent (a gap that cites facts, or a covered
  row without facts);
* a fact or entry it uses changed after the run started (rejected, deleted, edited, or the
  entry's kind changed): "A fact used by this run changed after it started. Start a new
  writer run."

Requirements marked `gap` are listed as gaps and never filled. When the template has an
education block, approved education and certification entries of the task that the result
left out are added without bullets, so a degree is never dropped. Saving your own edits never
adds an entry back.

These checks reject some valid text, for example "ASP.NET/MVC" or "Socket.IO/…", "K8s" when
the fact says "Kubernetes", "5µs", "p<200ms", and the French word "vue" (read as Vue.js).
Reword the fact or the bullet when that happens.

## Review run (optional)

**Review with Claude** starts a Résumé Reviewer run (no tools, at most three turns). Its task
(`prospectai.resume_review_task.v1`) has only the summary (`S1`), the bullets (`B1`, ...) and
the text of the facts each one cites: no posting, skills or personal details. A cited fact
that contains an email address or phone number stops the run. Claude gives one verdict per
item, `supported`, `overstated` or `unsupported`, with a reason of at most 300 characters
(`prospectai.resume_review_result.v1`). Verdicts appear beside the summary and the bullets.
While anything is `unsupported`, the résumé cannot be approved or built; a review that
arrives after you approved (for example after a timeout) and finds an unsupported claim
returns the résumé to `draft`. Any change to the content clears the review.

## The editor and lifecycle

* The editor shows the requirements with their coverage, the summary and each section with
  its bullets, and the facts behind the summary and each bullet. You can edit, reorder and
  remove bullets, add bullets from the selected facts, edit or remove the summary and remove
  a whole entry. Text you change is marked "Edited by you".
* A number or technology in edited text that its facts do not contain is flagged; a bullet
  flag offers **Add as a fact** (this creates an approved manual statement). An edited
  summary must still cite at least one approved fact.
* When a fact the résumé cites is rejected or deleted, the bullet, summary or entry is
  flagged: "This fact was removed or rejected. Remove the bullet or cite another fact."
  A saved selection drops facts that are no longer approved.
* Status: `draft` → `approved` → `prepared`, or `discarded`. Editing an approved or prepared
  résumé returns it to `draft`.
* **Approve** waits until no writer or reviewer run of the résumé is open. Approve and Build
  both check the content against your facts as they are now and refuse with the list of
  problems ("Fix these before you approve: …"): a cited fact that was removed or rejected,
  Claude's text that its facts no longer back (for example after you edited a number), an
  entry that is no longer approved, or an entry whose kind has no block in the template.
  Numbers and technologies in your own text stay flags.
* **Build** re-runs the template check, renders the `.tex`, compiles when an engine is
  available and checks the page count.
* A résumé that is prepared for the first time adds a "Résumé prepared" entry to the
  prospect's timeline. Logging "Application sent" lets you pick which résumé version you
  sent; only a résumé of that prospect that was not discarded is accepted, and the timeline
  entry names it ("Résumé version 2").

## Never done

* Applications are never submitted, and nothing is emailed or uploaded. The PDF is only added to
  an email file that you download and send yourself.
* The whole fact bank, your CV file and your contact details are never sent to Claude: only
  the approved facts selected for that résumé, without contact details, and never demo facts
  for a real résumé.
* Claude never writes LaTeX, and its output is never executed.
* Unapproved facts are never used, and a bullet without a cited fact is never kept.
* Nothing in the résumé is invented: employers, titles, dates, places, numbers and
  technologies come from approved facts.
* LinkedIn is not imported (scraping it is not allowed), and there is no Word output or cover
  letter.
* JavaScript-rendered portfolio sites are not fetched.
* No API key and no model other than Claude through your own Claude mode.

## Data

Facts, posting and organization copies and résumés are in the local database, with the template
under `<data root>/resume/template/` and the builds under `<data root>/resume/output/`. Engine,
engine path, page limit and section titles are in `preferences.json`. Deleting your profile
removes facts, résumés, all these copies, the template folder and all outputs. Removing the demo
data removes the demo facts, résumé and copies, and the demo template if the template
in place is the demo's (a template you uploaded yourself is never touched).
