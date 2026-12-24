## Result format (prospectai.research_result.v1)

Return one JSON object. Fields not listed here are ignored. Optional fields may be left
out; never fill them with guesses.

* `format`: always `"prospectai.research_result.v1"`.
* `task_id`: copied from the task.
* `items`: list of opportunities, each with:
  * `kind`: `job`, `client`, `research`, `startup` or `professor` (the task's
    `search.kind`).
  * `title`, `url` (http or https, a public page).
  * `organization`: `name`, optional `website` (homepage), `country` (ISO 3166-1
    alpha-2, for example `DE`), `org_type` (`company`, `university`,
    `research_institute`, `public_body`, `nonprofit`, `other`), optional `description`.
  * Optional: `location_text`, `country`, `remote_policy` (`onsite`, `hybrid`, `remote`,
    `unknown`), `posted_at`, `deadline_at` (ISO dates), `summary`, `requirements_text`,
    `fit_notes`.
  * `evidence` (at least one): `source_url`, `retrieved_at` (ISO date-time, UTC),
    `excerpt` copied from the page, optional `source_title`, `source_type`
    (`official_website`, `job_board_api`, `company_registry`, `research_database`,
    `public_dataset`, `web_search`).
  * `channels` (optional, organization level): `type`, `value`, `source_url`, `excerpt`.
    Types: `published_professional_email`, `published_organizational_email`,
    `unverified_email`, `application_url`, `business_phone`. Emails and phone numbers
    need an `excerpt` that contains them. Only for startups and professors also
    `contact_form`, with the page that has the form as `value`.
  * `contacts` (optional): `full_name`, `role_title`, `is_decision_maker`,
    `profile_url`, `source_url`, `excerpt` (must show the name), optional `channels`
    (no phone numbers for people).
  * Only for startups and professors:
    * `signal`, for a startup: the growth sign, with `type` (`funding`, `launch`,
      `growing_team`), `title`, `url` and `date` (ISO date).
    * `signal`, for a professor: the publication or funded project, with `type` (`publication`,
      `project`), `title`, `url` and `year` (a number).
    * `application_policy` (`email_ok`, `page_only`, `no_unsolicited`),
      `application_policy_quote` and `application_policy_url`: what the startup or the research
      group says about applications without an advertised job. Leave all three out when it says
      nothing.
  * Only for professors: `group`, the research group, with `name` and `url` (its page). The
    `organization` is the university.
* `notes` (optional): anything the user should know, for example why fewer items were
  found.

Example with fictional data:

```json
{
  "format": "prospectai.research_result.v1",
  "task_id": "<copy task_id from the task>",
  "items": [
    {
      "kind": "job",
      "title": "Senior Backend Engineer (Python)",
      "url": "https://jobs.example.com/acme/senior-backend-engineer",
      "organization": {
        "name": "Acme Example GmbH",
        "website": "https://acme.example.com",
        "country": "DE",
        "org_type": "company"
      },
      "location_text": "Berlin, Germany (hybrid)",
      "country": "DE",
      "remote_policy": "hybrid",
      "posted_at": "2026-12-01",
      "summary": "Builds the payments API in Python and FastAPI on PostgreSQL.",
      "requirements_text": "\"Applicants must already have the right to work in the EU.\"",
      "fit_notes": "Python, FastAPI and PostgreSQL match the profile.",
      "evidence": [
        {
          "source_url": "https://jobs.example.com/acme/senior-backend-engineer",
          "source_title": "Senior Backend Engineer - Acme Example",
          "source_type": "official_website",
          "retrieved_at": "2026-12-15T09:30:00Z",
          "excerpt": "We are hiring a Senior Backend Engineer to build our payments API."
        }
      ],
      "channels": [
        {
          "type": "application_url",
          "value": "https://jobs.example.com/acme/senior-backend-engineer/apply",
          "source_url": "https://jobs.example.com/acme/senior-backend-engineer"
        }
      ],
      "contacts": [
        {
          "full_name": "Sam Sample",
          "role_title": "Engineering Manager",
          "is_decision_maker": true,
          "source_url": "https://acme.example.com/team",
          "excerpt": "Sam Sample, Engineering Manager, leads the platform team.",
          "channels": [
            {
              "type": "published_professional_email",
              "value": "sam.sample@acme.example.com",
              "source_url": "https://acme.example.com/team",
              "excerpt": "Questions about the role? Write to sam.sample@acme.example.com."
            }
          ]
        }
      ]
    }
  ],
  "notes": "Found 1 of 3 requested openings that match."
}
```

One entry of `items` for a startup, also with fictional data (the outer object stays the same):

```json
{
  "kind": "startup",
  "title": "Beta Example raises 3 million euros for its warehouse robots",
  "url": "https://beta.example.com",
  "organization": {
    "name": "Beta Example GmbH",
    "website": "https://beta.example.com",
    "country": "DE",
    "org_type": "company",
    "description": "Builds software that plans the routes of warehouse robots."
  },
  "signal": {
    "type": "funding",
    "title": "Beta Example raises 3 million euros for its warehouse robots",
    "url": "https://news.example.org/beta-example-seed-round",
    "date": "<YYYY-MM-DD>"
  },
  "summary": "Plans the routes of robots in warehouses. The backend uses Python and PostgreSQL.",
  "fit_notes": "Python and PostgreSQL match the profile. No source gives the number of employees.",
  "evidence": [
    {
      "source_url": "https://news.example.org/beta-example-seed-round",
      "source_title": "Beta Example raises 3 million euros",
      "source_type": "web_search",
      "retrieved_at": "2026-12-15T09:30:00Z",
      "excerpt": "Beta Example, founded in 2023, raises 3 million euros for its warehouse robots."
    },
    {
      "source_url": "https://beta.example.com/product",
      "source_type": "official_website",
      "retrieved_at": "2026-12-15T09:32:00Z",
      "excerpt": "Our route planner is written in Python and runs on PostgreSQL."
    }
  ],
  "contacts": [
    {
      "full_name": "Robin Sample",
      "role_title": "Mitgründerin & CTO",
      "is_decision_maker": true,
      "source_url": "https://beta.example.com/team",
      "excerpt": "Robin Sample, Mitgründerin & CTO"
    }
  ],
  "channels": [
    {
      "type": "published_organizational_email",
      "value": "jobs@beta.example.com",
      "source_url": "https://beta.example.com/careers",
      "excerpt": "No open position fits? Write to jobs@beta.example.com anyway."
    },
    {
      "type": "contact_form",
      "value": "https://beta.example.com/contact",
      "source_url": "https://beta.example.com/contact"
    }
  ],
  "application_policy": "email_ok",
  "application_policy_quote": "No open position fits? Write to jobs@beta.example.com anyway.",
  "application_policy_url": "https://beta.example.com/careers"
}
```

One entry of `items` for a professor, also with fictional data:

```json
{
  "kind": "professor",
  "title": "Query planning for shared databases",
  "url": "https://cs.uni.example.org/people/robin-sample",
  "organization": {
    "name": "Example University",
    "website": "https://www.uni.example.org",
    "country": "DE",
    "org_type": "university"
  },
  "group": {
    "name": "Data Systems Group",
    "url": "https://cs.uni.example.org/data-systems"
  },
  "signal": {
    "type": "publication",
    "title": "Learned query plans for databases with many users",
    "url": "https://publisher.example.com/articles/learned-query-plans",
    "year": "<YYYY>"
  },
  "summary": "Studies how databases plan queries when many users share them. The group builds its prototypes in Python and PostgreSQL.",
  "fit_notes": "Python, PostgreSQL and the field \"Data and databases\" match the profile and the search.",
  "evidence": [
    {
      "source_url": "https://publisher.example.com/articles/learned-query-plans",
      "source_title": "Learned query plans for databases with many users",
      "source_type": "research_database",
      "retrieved_at": "2026-12-15T09:30:00Z",
      "excerpt": "Robin Sample and others. We learn query plans for databases that many users share."
    },
    {
      "source_url": "https://cs.uni.example.org/people/robin-sample",
      "source_type": "official_website",
      "retrieved_at": "2026-12-15T09:32:00Z",
      "excerpt": "Research topics: query planning for shared databases"
    },
    {
      "source_url": "https://cs.uni.example.org/data-systems",
      "source_type": "official_website",
      "retrieved_at": "2026-12-15T09:34:00Z",
      "excerpt": "We build our prototypes in Python and PostgreSQL."
    }
  ],
  "contacts": [
    {
      "full_name": "Robin Sample",
      "role_title": "Professorin für Datenbanksysteme",
      "is_decision_maker": true,
      "source_url": "https://cs.uni.example.org/people/robin-sample",
      "excerpt": "Prof. Dr. Robin Sample, Professorin für Datenbanksysteme",
      "channels": [
        {
          "type": "published_professional_email",
          "value": "robin.sample@cs.uni.example.org",
          "source_url": "https://cs.uni.example.org/people/robin-sample",
          "excerpt": "E-Mail: robin.sample@cs.uni.example.org"
        }
      ]
    },
    {
      "full_name": "Sam Sample",
      "role_title": "Ansprechpartner für Bewerbungen",
      "is_decision_maker": false,
      "source_url": "https://cs.uni.example.org/data-systems/join",
      "excerpt": "Ansprechpartner für Bewerbungen: Sam Sample"
    }
  ],
  "channels": [
    {
      "type": "published_organizational_email",
      "value": "data-systems@cs.uni.example.org",
      "source_url": "https://cs.uni.example.org/data-systems",
      "excerpt": "Office of the group: data-systems@cs.uni.example.org"
    },
    {
      "type": "application_url",
      "value": "https://cs.uni.example.org/data-systems/join",
      "source_url": "https://cs.uni.example.org/data-systems"
    }
  ],
  "application_policy": "email_ok",
  "application_policy_quote": "Doctoral candidates can apply to our group by email at any time.",
  "application_policy_url": "https://cs.uni.example.org/data-systems/join"
}
```
