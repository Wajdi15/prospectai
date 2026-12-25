# Scoring

Every prospect gets a score out of 100. The score is built from fixed rules over data that
is already stored. No model is asked and nothing is guessed: a missing fact earns no points,
and the explanation says so. The code is `backend/src/prospectai/services/scoring.py`.

**A score is a sorting aid, not a decision.** Whether a person may be contacted is a
separate check (Phase 5), and no score can override it.

## Criteria and default weights

| Criterion | Weight | What it measures |
|---|---|---|
| Professional and technical fit | 35 | Your skills (and, for clients, your services) that the posting mentions |
| Opportunity relevance | 25 | Your target roles or campaign keywords in the title, and your target industries. For professors, your research fields |
| Quality of source evidence | 15 | Excerpt, kind of source, independent confirmation, official register |
| Location and eligibility fit | 15 | Target countries, remote work, and the work authorization you entered |
| Freshness | 10 | Posting age and deadline, or the age of the growth sign or research work |

Each criterion gives a fraction from 0 to 1. Its points are that fraction of its weight,
rounded half up (10.5 becomes 11). The total is the sum of the points, so the numbers on the
prospect page always add up.

Each campaign can use its own weights. They must be whole numbers from 0 to 100 that add up
to 100. Changing them recalculates that campaign's scores.

## Rules

Matching is case-insensitive and on whole words: "Go" does not match "Golang", "C++" and
"Node.js" match as written. Your terms are searched as plain text, never as patterns.

**Fit.** The posting's title, description, published requirements and the organization's
description are searched for your skills (for client prospects: your services and skills).
5 matches earn the full score; with fewer than 5 skills in your profile, matching all of
them does. No skills in your profile: 0 points, with a note to add some.

**Relevance.** Two parts, when you have both kinds of terms:

* roles or keywords (60%): in the title = full, only in the description = half;
* industries (40%): mentioned anywhere = full.

With only one kind of term, that part counts for the whole criterion. Job and research
prospects use your target roles and the campaign's keywords; client prospects use your
services and the campaign's keywords.

Startups and professors have no posting title, so two rules differ:

* **Startups** use your target roles and the campaign's keywords. A match in the growth sign or
  in the description earns the full part. Industries count 40% as above.
* **Professors** use only the research fields chosen for the search and the campaign's keywords.
  One match in the research topic or the description earns the full criterion. Target roles and
  industries are not used.

**Evidence quality.**

| Fact | Share |
|---|---|
| An excerpt was copied from the source page | 40% |
| At least one source is the organization's website, a job board API, an official register, a research database or a public dataset (not only web search) | 30% |
| Two or more different websites confirm it | 15% |
| The organization is linked to an official register record | 15% |

For startups and professors, a page that only shows a person or an address does not count as
evidence here. A register record of the university counts for its research groups.

**Location and eligibility.** Target countries come from the campaign, or from your
profile when the campaign has none.

| Situation | Share |
|---|---|
| In one of your target countries | 100% |
| Remote, in another or an unknown country | 80% |
| Country not published | 40% |
| In another country, not remote | 0% |
| You have not set target countries | 50% |

For every kind except clients, the work authorization you entered for that country is then
applied. Citizen, permanent resident or work permit changes nothing. "Requires sponsorship"
halves the share. "Not authorized" sets it to 0, or halves it for remote work. Nothing is
applied when you have not entered it. Client work is not employment, so authorization is not
applied to client prospects. A research group without a country of its own uses the country of
its university.

**Freshness.**

| Age | Share |
|---|---|
| 7 days or less | 100% |
| 8 to 30 days | 70% |
| 31 to 90 days | 40% |
| Older | 10% |

The age comes from the posting date. When none is published, the date the source was read
is used and the share is capped at 70%. A passed deadline gives 0. A deadline within 7 days
is mentioned in the explanation.

For a **startup**, the age of the growth sign is used with the same table. When the page about
a growing team shows no date, the date it was read is used and the share is capped at 70%. For
a **professor**, research work from this year or last year earns 100%, older work 50%.

## When scores are calculated

* when results are imported (also for existing prospects that get new evidence);
* when you change skills, roles, industries, services, target countries or work
  authorization in your profile;
* when you change a campaign's weights, keywords or target countries;
* when you press "Recalculate scores" on the Campaigns page (for example after a register
  record was linked).

The stored explanation records the weights and the time of calculation.
