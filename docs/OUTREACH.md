# Outreach

ProspectAI helps you write **one message to one contact at a time**. It never sends
anything. You review each draft, copy it or download it as an email file, send it yourself
from your own mailbox or the organization's form, and then mark it as sent.

There is no bulk sending, no BCC, no mail merge and no automatic follow-up. A follow-up date
is a reminder for you, shown in the Tracker.

> **Not legal advice.** The rules below summarize official guidance as read on 2026-12-21.
> Laws change, and your situation (for example if you are a sole trader, or the country you
> work from) can change what applies. Check the linked sources, and change any rule in
> **Settings → Outreach rules** to match your own advice.

## The workflow

1. Open a prospect. Its **Outreach** section lists every published contact channel with the
   result of the contact check and the reasons.
2. For an allowed channel, choose **Write a draft** (a template filled in from stored facts
   only) or **Ask Claude to write it** (an Email Writer run in your Claude mode).
3. Edit the draft. Any edit sends it back to review.
4. **Approve** it after reading it as the recipient would.
5. **Show the final text** to copy it, or **Download email file (.eml)**. The file opens as an
   unsent message in your mail program.
6. Send it yourself, then click **I sent it**. This adds "Application sent" or "Message sent"
   to the prospect's timeline and moves its status to Applied or Contacted.
7. Record replies, interviews and notes on the prospect page, and set a follow-up reminder.

The contact check runs again when the draft is created, approved, exported and imported. A
rule change or a do-not-contact entry added later stops a draft that was already approved.

## The contact check

The check is separate from the score. A high score never makes a contact allowed.

Each published channel gets one of three results:

* **Draft allowed**
* **No draft**: the reason is shown.
* **Unclear: no draft**: something ProspectAI cannot check, or a missing setting. The reason
  says what to do.

### Which channels can get a draft

| Channel | Draft? |
|---|---|
| Email published by the organization (`info@`, `jobs@`, …) | Yes, if the rules allow it |
| A person's work email published by the organization | Yes, if the rules allow it |
| Official application or contact page | Applications only, never for offering services |
| Business phone number | Never: phones are for calling |
| Address reported by a provider, not seen on the organization's pages (`unverified_email`, `verified_email`) | Never |
| Address a mailbox check found undeliverable | Never |

### What always blocks a draft

* **Do-not-contact list** (Settings → Outreach rules). An entry can be an address, a domain
  (it covers subdomains, and application pages on that domain) or an organization. Add
  addresses and domains in Settings, and organizations and addresses from the prospect page.
* **No second message**: once you mark a message to a channel as sent, that channel gets no
  new draft for the same prospect.
* **One open draft per channel**: edit the open draft, or discard it first.
* **Client cooldown**: after you send a client message to an organization, nobody at that
  organization gets another client draft for 90 days (configurable).

### Applications and client messages

* **Applications** (jobs, research positions, published openings) are always allowed to
  published channels. The draft is signed with your name.
* **Client messages** (offering your services) are unsolicited commercial email. Two rule
  sets apply, the recipient's country (from the organization, else the opportunity) and the
  country you work from (Profile). **The stricter one wins.** A missing country or a country
  without a rule means no draft.

Each rule has an outcome for an organization's generic address and one for a person's
published work address:

| Outcome | Meaning |
|---|---|
| Allowed without prior consent | A draft is allowed, with the required content |
| Needs prior consent | No draft. ProspectAI cannot know that you have consent |
| Depends on the case | No draft until you decide and change the rule |

Required content is added by ProspectAI at the end of the message, from your profile:

| Requirement | Added text |
|---|---|
| Say who you are | Your signature, or your display name |
| Offer an easy way to refuse | "If you would rather not hear from me again, just reply “no” and I will not write again." |
| Include your postal address | Profile → Outreach → postal address (no draft until it is set) |
| Say where you found the address | "I found your address on <source page>" |
| Say that it is an advertisement | "This is an unsolicited commercial message offering my services." |

### Default rules

| Country | Organization address | Person's work address | Must include | Sources |
|---|---|---|---|---|
| Australia (AU) | Depends on the case | Depends on the case | — | [1](https://business.gov.au/marketing-and-advertising/promoting-your-business-by-email-or-text-messages) |
| Belgium (BE) | Allowed | Needs prior consent | your name, a way to refuse, where you found the address | [1](https://www.ejustice.just.fgov.be/eli/arrete/2003/04/04/2003011238/justel) |
| Canada (CA) | Depends on the case | Depends on the case | — | [1](https://ised-isde.canada.ca/site/canada-anti-spam-legislation/en/getting-consent-send-email) |
| France (FR) | Allowed | Allowed | your name, a way to refuse, where you found the address | [1](https://www.cnil.fr/fr/la-prospection-commerciale-par-courrier-electronique) |
| Germany (DE) | Needs prior consent | Needs prior consent | — | [1](https://www.gesetze-im-internet.de/uwg_2004/__7.html) |
| Ireland (IE) | Allowed | Depends on the case | your name, a way to refuse, where you found the address | [1](https://www.dataprotection.ie/en/faqs/direct-marketing/can-my-mobile-phone-be-targeted-marketing-phone-calls) |
| Italy (IT) | Needs prior consent | Needs prior consent | — | [1](https://www.garanteprivacy.it/web/guest/home/docweb/-/docweb-display/docweb/10197559) |
| Netherlands (NL) | Needs prior consent | Needs prior consent | — | [1](https://www.acm.nl/nl/verkoop-aan-consumenten/reclame-en-verleiden/spam-voorkomen-uw-reclame) |
| Spain (ES) | Needs prior consent | Needs prior consent | — | [1](https://www.boe.es/buscar/act.php?id=BOE-A-2002-13758) |
| Switzerland (CH) | Depends on the case | Depends on the case | — | [1](https://www.bakom.admin.ch/de/wann-ist-der-massenversand-erlaubt) |
| United Kingdom (GB) | Allowed, registered companies only | Allowed, registered companies only | your name, a way to refuse, where you found the address | [1](https://www.legislation.gov.uk/uksi/2003/2426/regulation/22) [2](https://www.legislation.gov.uk/uksi/2003/2426/regulation/23) [3](https://www.legislation.gov.uk/uksi/2003/2426/regulation/2) |
| United States (US) | Allowed | Allowed | your name, a way to refuse, your postal address, an advertisement notice | [1](https://www.ftc.gov/business-guidance/resources/can-spam-act-compliance-guide-business) |

UK rules for unsolicited email differ for companies and for sole traders and partnerships.
ProspectAI treats a UK organization as a company only when it is linked to an active
Companies House record whose number is not a limited partnership number (`LP`, `SL`, `NL`).
Use **Link to official register** on the prospect page.

Each rule's note in Settings explains its outcome. Every other country has no rule until you
add one.

## Drafts written by Claude

**Ask Claude to write it** creates an Email Writer run (`prospectai.draft_task.v1`) in your
Claude mode: Cowork, Claude Code or manual chat. Claude Code runs it with **no tools at all**
and a three-turn limit.

The task contains the opportunity, the organization, the evidence excerpts and the parts of
your profile used for research: headline, skills, qualifications (not experience entries),
services and target roles. It also contains the recipient's name and role when the channel
belongs to a person.

It never contains an email address (addresses in excerpts are removed), your name, your
contact details, your country, your work authorization or your CV.

Claude returns a subject and body (`prospectai.draft_result.v1`) or declines when the facts
are too thin. The result is rejected when:

* it is not valid against the schema, or belongs to another task;
* it contains an email address;
* it contains a placeholder or markup such as `[Your name]` or `{{name}}`;
* it links to a page that is not in the task's evidence;
* it cites evidence that was not in the task.

ProspectAI adds the recipient, your signature and the required notices itself. The draft is
labelled "Written by Claude: check every sentence" and starts at review, like every draft.

## Tracker and analytics

* **Tracker**: everything you have applied to or contacted, or that has a reminder. The
  earliest reminder is first, and overdue reminders are highlighted.
* **Analytics**: how many prospects reached each stage (found, shortlisted, applied or
  contacted, replied, interview, offer), per campaign and per source, messages and replies
  per week, and draft counts. Stages come only from what you recorded. Demo data is left
  out unless you include it.

## Data

Drafts, timeline entries, reminders and the do-not-contact list stay in the local database.
Country rule overrides and the cooldown are in `preferences.json` in the data folder.
Removing the demo data also removes its drafts and the do-not-contact entries that point to
demo organizations or people.
