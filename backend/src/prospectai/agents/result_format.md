## Result format (prospectai.research_result.v1)

Return one JSON object. Fields not listed here are ignored. Optional fields may be left
out; never fill them with guesses.

* `format`: always `"prospectai.research_result.v1"`.
* `task_id`: copied from the task.
* `items`: list of opportunities, each with:
  * `kind`: `job`, `client` or `research` (the task's `search.kind`).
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
    need an `excerpt` that contains them.
  * `contacts` (optional): `full_name`, `role_title`, `is_decision_maker`,
    `profile_url`, `source_url`, `excerpt` (must show the name), optional `channels`
    (no phone numbers for people).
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
