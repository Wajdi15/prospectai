# Sources and providers

ProspectAI can read some public sources itself, without Claude. Every source is **off by
default**. You turn each one on in Settings, and it runs only when you click an action
(nothing runs in the background). Everything found is stored with the page it came from.

Limits below were read from each official documentation page on **2026-12-15**. They change,
so ProspectAI does not hardcode them: paid providers are asked for their remaining free
allowance before every call, and you can set your own limit per source.

## At a glance

| Source | Kind | Key | What it adds | What it receives |
|---|---|---|---|---|
| Official websites | Public | No | Published emails, business phones and careers pages from the organization's own site | Requests to that site, identified as ProspectAI |
| Greenhouse | Public | No | Open jobs from a company's Greenhouse board | The board name you enter |
| Lever | Public | No | Open jobs from a company's Lever site | The site name you enter |
| OpenAlex / ROR | Public | Optional | Identifies universities and research organizations | Institution names you look up |
| CORDIS | Public file | No | Ongoing EU-funded projects and their coordinators | Nothing (a file on your computer) |
| Companies House (UK) | Public | Free key | Company status and current directors | Company names or numbers |
| Recherche d'entreprises (FR) | Public | No | Company status and listed executives | Company names or SIREN numbers |
| Hunter | Provider | Free key | Addresses Hunter found on public pages; mailbox checks | Domains and addresses you check |
| Verifalia | Provider | Free account | Mailbox checks | Addresses you check |
| GitHub | Public | No | Your own public repositories, as suggested project facts for résumés | The username you enter and the repository names you tick |
| Prospeo | Provider | — | **Not supported** (see below) | Nothing |

## Shared rules

* **SSRF-safe HTTP client.** Every request ProspectAI makes goes through one client that
  resolves the host first and refuses private, loopback, link-local, multicast and other
  non-public addresses, including at every redirect. It connects to the address it checked
  (so DNS cannot change between check and connect), ignores proxy variables, allows only
  ports 80 and 443, follows at most 5 redirects, drops credentials when a redirect leaves the
  host, caps response size, keeps no cookies and identifies itself as
  `ProspectAI/0.1.0 (local open-source research tool)`. Each host is rate-limited.
* **Untrusted content.** Pages and API answers are parsed as data. Scripts, styles and hidden
  templates are never read. Results go through the same validation and deduplication as
  Claude's research results.
* **Hard stops.** A provider's own "quota used up" answer blocks that provider locally until
  its reset date, without further calls. Your own limit (Settings → *Your own limit*) blocks
  a source when reached.
* **Never guessed.** No address is built from a name pattern. Hunter's "inferred" addresses
  and email-finder endpoint are not used. A mail server record (MX) is never treated as proof
  that a mailbox exists.

## Public sources

### Official websites

Reads up to 6 pages of an organization's own site: the start page, then contact, imprint,
team and careers pages it links to. It takes published addresses on the organization's own
domain (not webmail), business phone numbers (mobile numbers are skipped) and careers pages.
It also notes Greenhouse or Lever boards linked from the site.

* Follows [robots.txt (RFC 9309)](https://www.rfc-editor.org/rfc/rfc9309.html) with its own
  parser: the `ProspectAI` group if present, otherwise `*`; longest match wins; `Allow` wins
  ties; `Crawl-delay` is honoured up to 30 seconds. If robots.txt answers with a server error
  or cannot be reached, nothing is read for 10 minutes. A missing robots.txt (4xx) allows all.
* Never fetches social networks, job aggregators or data brokers (LinkedIn, Facebook,
  Indeed, Glassdoor, Crunchbase, ZoomInfo, Apollo and others), whatever robots.txt says.
* Never follows a redirect to another site.

Channel types: a role address (`info@`, `jobs@`…) becomes a *published organizational email*;
a personal work address becomes a *published professional email*; a careers page becomes an
*official application or contact page*. A contact page with a message form becomes a *contact
form* (up to 3), used only for startups and professors.

* A research group is not scanned: its site belongs to the whole university, with the addresses
  of other groups. Hunter is not used for research groups either.
* A startup whose website is one page on a site shared with others, such as an incubator, is not
  scanned. Add its own website first.
* A few pages of a startup or research group are also read when you tailor a résumé or ask
  Claude to write an email, whether this source is on or off. See
  [RESUME.md](RESUME.md#startups-and-research-groups).

### Greenhouse job boards

`GET https://boards-api.greenhouse.io/v1/boards/{board}` and `/jobs?content=true`
([docs](https://docs.greenhouse.io/job-board.html)). No key, no published rate limit.
Job descriptions are HTML-escaped HTML, converted to plain text. The board name is the last
part of `boards.greenhouse.io/{board}` or `job-boards.greenhouse.io/{board}`.

### Lever job sites

`GET https://api.lever.co/v0/postings/{site}?mode=json`, falling back to the EU host
`api.eu.lever.co` when the global one answers 404
([docs](https://github.com/lever/postings-api)). No key. Lever does not return the company
name, so you can type it; otherwise the site name is used.

Both job-board sources keep only jobs in your target countries (or remote jobs), optionally
filtered by keywords, and record the posting page as evidence and as the application URL.

### GitHub (your public repositories, for résumé facts)

Used only by Profile → Facts for résumés → GitHub, to suggest project facts
([RESUME.md](RESUME.md)). It is not a prospect source and it is not turned on in Settings:
it runs only when you click **List repositories** or **Import**.

* Host: `api.github.com` only, through the same SSRF-safe client, with redirects not followed.
  No token and no account are used, so only public data is read.
* Calls: `GET /users/{username}/repos?type=owner&sort=pushed&per_page=100` (at most 3 pages)
  and, for each repository you tick, `GET /repos/{owner}/{repo}/readme` as raw text, capped at
  64 KB. The username must match `^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$`.
* What GitHub receives: the username and the names of the repositories you tick, and an
  ordinary request from your IP address. It receives nothing from your profile or CV.
* **Allowance**: ProspectAI does not hardcode a quota. It reads `X-RateLimit-Remaining` and
  `X-RateLimit-Reset` from every answer. When the remaining count is 0 it makes no further
  call, keeps what was already imported, and shows the reset time. Unauthenticated allowances
  are small, so list first and tick only the repositories you want.
* Everything it returns (descriptions, topics, README text) is untrusted data: it is only
  trimmed, mapped to known skill names and stored as suggestions with the repository URL as
  source. Nothing becomes a fact until you approve it.

### OpenAlex / ROR

`GET https://api.openalex.org/institutions?search=…&filter=country_code:…`
([docs](https://help.openalex.org/api-reference/authentication)). Works without a key on a
small shared daily budget (about $0.10 a day on 2026-12-15, where one search costs about
$0.001); a free key raises it to about $1 a day. Rate limit 10 requests per second without a
key. A 429 answer blocks OpenAlex until the next UTC day. Data is CC0. Linked records point
to the organization's [ROR](https://ror.org) page.

### CORDIS (EU research projects)

`cordis.europa.eu/robots.txt` disallows `/data/` for all automated agents, so ProspectAI
**never downloads** the dataset. You download the *Horizon Europe projects* file (CSV, zip,
about 40 MB) in your browser from
[data.europa.eu](https://data.europa.eu/data/datasets/cordis-eu-research-projects-under-horizon-europe-2021-2027)
and put it in `<data root>/imports/`. ProspectAI reads `project.csv` and `organization.csv`
from the zip into a local index (`<data root>/cache/cordis.sqlite3`) and searches it for
ongoing projects whose coordinator is in your target countries. Data licence: CC BY 4.0.
The CORDIS REST API needs an account and puts the key in the URL, so it is not used.

### Companies House (UK)

`https://api.company-information.service.gov.uk` with a free API key sent as the HTTP Basic
user name ([docs](https://developer.company-information.service.gov.uk/)). Limit: 600
requests per 5 minutes. ProspectAI uses company search, the company profile and the officer
list. Only active directors and members are kept, and only their name and role; dates of
birth, nationality and addresses are never read into the database.

### Recherche d'entreprises (France)

`https://recherche-entreprises.api.gouv.fr/search` ([docs](https://recherche-entreprises.api.gouv.fr/docs/)).
No key; at most 7 requests per second. Companies that object to commercial prospecting
(`opposition_diffusion_commerciale`) are skipped and cannot be linked. People are taken only
when the record is publicly broadcast (`statut_diffusion` = `O`); protected entries and
statutory auditors are skipped.

Linking a register record is always two steps: search, then you pick the record. A record
can be linked to only one organization. For a research group, the lookup uses its university.

## Optional providers

### Hunter

Base `https://api.hunter.io/v2`, key in the `X-API-KEY` header
([docs](https://hunter.io/api-documentation/v2)). On 2026-12-15 the free plan had 50 credits
a month and limited domain searches to 10 results.

* Before each call, ProspectAI reads `GET /account` (free) and refuses to start when the
  remaining allowance does not cover the call. A 429 answer (quota) blocks Hunter until the
  reset date Hunter reports.
* Domain search uses `provenance=found` and keeps only addresses on the organization's own
  domain whose source page is still online. If **Official websites** is on, ProspectAI opens
  that page and stores the address as *published* only when it sees it there itself;
  otherwise it is stored as an *unverified email* with Hunter as the source.
* The email finder (which infers addresses) is not used.
* Verification: only `valid` counts as deliverable; `accept_all` is risky.

### Verifalia

Base `https://api.verifalia.com/v2.7`, HTTP Basic with a user you create for ProspectAI
([docs](https://verifalia.com/developers/email-verifications/creating-jobs)). On 2026-12-15
the free plan had 25 credits a day, reset at midnight UTC.

* Verifalia spends paid credit packs automatically when free credits run out, so ProspectAI
  reads `GET /credits/balance` before every check and uses **free credits only**.
* Jobs use quality `Standard` and ask Verifalia to delete the results after 5 minutes.
* Only `Deliverable` with status `Success` counts as deliverable; catch-all servers are risky.

### Prospeo: not supported

Prospeo's current API returns email addresses without the page they were published on, and
its documentation does not say whether addresses are built from name patterns. ProspectAI
requires a source page for every address and never stores guessed ones, so the adapter is not
implemented and Prospeo cannot be turned on.

## Verification statuses

| Status | Meaning |
|---|---|
| `not_checked` | No mailbox check was run. |
| `deliverable` | A provider confirmed the mailbox accepts mail. An *unverified email* becomes an *independently verified email*. |
| `risky` | The server accepts every address (catch-all) or the provider could not be sure. |
| `undeliverable` | The provider says the mailbox does not exist. |
| `unknown` | The check did not finish or was inconclusive. |

Demo data is never sent to any source or provider.

## Credentials

Keys and passwords go to your operating system keychain (via `keyring`) under
`provider/<source>/<field>`. They are never written to files, the database or logs, and the
API never returns them.
