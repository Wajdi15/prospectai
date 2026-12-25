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
   result of the contact check and the reasons. For a startup, a professor and a client it is
   called **Who to write to** and is sorted, best first
   (see [Who to write to](#who-to-write-to)).
2. For an allowed channel, choose **Write a draft** (a template filled in from stored facts
   only) or **Ask Claude to write it** (an Email Writer run in your Claude mode).
3. Edit the draft. Any edit sends it back to review. When the draft was changed in another tab
   meanwhile, nothing is overwritten: the page shows the current text, and beside it what you
   typed.
4. **Approve** it after reading it as the recipient would. When sentences are marked, confirm
   them first (see [Warnings](#warnings)).
5. **Show the final text** to copy it, or **Download email file (.eml)**. The file opens as an
   unsent message in your mail program. An email to a startup or professor can carry your
   résumé (see [The attachment](#the-attachment)).
6. Send it yourself, then click **I sent it** and choose the day: any day from the one the draft
   was written on until today. This adds "Application sent" or "Message sent" to the prospect's
   timeline and moves its status to Applied or Contacted.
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
| Contact form on the organization's website | Startups and professors only: you paste the text into the form |
| Business phone number | Never: phones are for calling |
| Address reported by a provider, not seen on the organization's pages (`unverified_email`, `verified_email`) | Never |
| Address a mailbox check found undeliverable | Never |

### What always blocks a draft

* **Do-not-contact list** (Settings → Outreach rules). An entry can be an address, a domain
  (it covers subdomains, and application pages on that domain) or an organization. Add
  addresses and domains in Settings, and organizations and addresses from the prospect page.
  See [People on the do-not-contact list](#people-on-the-do-not-contact-list).
* **No second message**: once you mark a message to a channel as sent, that channel gets no
  new draft for the same prospect.
* **One open draft per channel**: edit the open draft, or discard it first.
* **Client cooldown**: after you send a client message to an organization, nobody at that
  organization gets another client draft for 90 days (configurable).
* **Startups and professors** have more limits: see [Limits](#limits).

### People on the do-not-contact list

An entry on one address of a person is an entry on the person, in every kind of prospect. An entry
on a research group is one on everybody who leads it. An address counts for the person it is stored
with, and also for the person it names: `sam.sample@` means Sam Sample. An entry on an office
address such as `info@` is only about that address.

The rule is broad on purpose, because a message to the wrong person cannot be taken back:

* At the same company or university, everybody counts as listed who has the same last name and a
  first name that can be the same: with a title or a degree, an initial, a middle name more or less,
  in another order, or a short form such as Sam and Samuel. Robin Sample is somebody else than
  Sam Sample, but "Dr. Sample", "M. Sample" and "Ms. Sample, Recruiter" are not: a title, a
  salutation or a common function behind the name tells nobody apart.
* So **a relative or a namesake at the same place can be blocked too**, until you remove the entry.
  A person with the same name somewhere else is not blocked.
* All their addresses are blocked, and so is an address without a name that looks like theirs, for
  example `s.sample@` or `sam+jobs@`.
* The reason says who is meant. For the person on the list it is "On your do-not-contact list", with
  the reason you entered. For somebody who only can be that person it is "This can be Sam Sample, who
  is on your do-not-contact list." When only an address is known, it names the address.
* No message greets or names them. A text with their full name, or with one of their names in the
  greeting, is refused when a result of Claude is imported, on approval and on export. Their last
  name alone further down is marked, and you confirm that somebody else is meant.
* Some names of one person are recognized only when the address is the same: a nickname that does not
  begin like the name (Bill for William), another spelling of a first name (Stefan and Stephan, Marc
  and Mark), and a name in another script, such as Cyrillic or Chinese. Add an entry for such a
  person's other address yourself.

Remove the entry in Settings to write to them again.

### Applications and client messages

* **Applications** (jobs, research positions, published openings) are always allowed to
  published channels. The draft is signed with your name. Messages to startups and professors
  count as applications too, with their own limits
  (see [Startups and professors](#startups-and-professors)).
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

## Who to write to

For a startup, a professor and a client, the prospect page has one list, **Who to write to**:
everybody found, best first, each with the published role, the address or "No published
address", and the source page. An entry that cannot be used shows the reason.

The order comes from fixed rules over the published role title (word lists in English, French
and German) and the kind of address. No model is involved. A title that fits several groups
takes the best one: "Co-founder and CTO" is in group 1.

| Order | Startup or client | Professor |
|---|---|---|
| 1 | Head of engineering: CTO, VP, head or director of engineering | Professor or group leader |
| 2 | Company head: CEO, founder, managing director | Contact for applications: the person named for them, a coordinator, the group's secretary |
| 3 | Influences hiring: head of product, AI or data lead, engineering manager, team lead, person in charge of hiring | Office address of the group or department |
| 4 | Address for applications (`jobs@`, `careers@` and similar) | Application page |
| 5 | General address (`info@`, `contact@` and similar) | Contact form |
| 6 | Application page | |
| 7 | Contact form | |

The first entry that may get a draft is marked **Suggested**. You can choose another one.

Nobody is suggested when no entry with a place in this order may get a draft. These stand last,
as "Other", and are never suggested:

* people with any other role, such as an engineer, a doctoral student or a recruiter of another
  company, with a former role, or with no published title;
* an address that looks like a person's (`kim.other@`) without a name stored with it;
* for a professor, a general address of the whole university, such as `info@` on its main
  domain.

The application page of a startup is the one that the search for this startup found, or the
careers page that the website scan found on its own site. Pages of advertised jobs, for example
from a job board, are not listed.

When one result names a person several times, the best title counts. When a later search finds
another title for a person at a startup, the newer one counts. A professor stays a professor until a
later result says professor or group leader in other words, or that they have left: being the dean or
the contact for applications ends nothing.

For clients the order and these exceptions are the same. The country rules still decide, and application pages
and contact forms are never used to offer services. Job and research prospects keep their list
of channels without an order.

**Greeting.** A message to a person greets that person. A message to a shared address, an
application page or a contact form of a startup greets the best person of group 1 or 2, and one
of a professor's group greets the professor. The full name is used as published, and no gender
is assumed. "Professor" is added only when the published title says so. When an address looks like
a person's but no name is stored with it, the message greets nobody by name. The same holds for a
name with only a short salutation, such as "M. Dupont", because it does not say who that is. In
"Dear Professor M. Huber," the letter can only be an initial, so a professor is greeted like this.

## Startups and professors

Here no job is advertised, so the message is a spontaneous application. It gets a few limits of
its own.

### Limits

They are checked when a draft is started, approved and exported, and when a result of Claude is
imported.

* **One person at a time.** A startup or research group has one open message: a draft that is
  not sent or discarded, or an Email Writer run without a result. Finish or discard it before
  you write to somebody else there.
* **Waiting period.** After you mark a message as sent, nobody at that startup or group gets a
  new draft for 90 days. A message for any prospect there counts, also an application to a job.
  Change it in Settings → Outreach rules, **Days between messages to the same startup or
  research group** (0 to 3650; 0 turns it off). Applying to an advertised job never waits.
* **Other groups of a university** stay open, with two exceptions. Whoever leads a group you wrote
  to waits in every group, also when you wrote to its office. So does any personal address you
  wrote to.
* **Their own statement.** When they publish that they take applications only through their page,
  or that they do not want unsolicited messages, only the application page stays. The sentence is
  shown as the reason, with its page. When they welcome applications by email, that sentence is
  shown too.
* **Do-not-contact list.** Besides the rules for
  [people](#people-on-the-do-not-contact-list), these hold at a university:
  * An entry on a university, or on its domain, covers its groups.
  * An entry on a group, or on the group's own domain, covers everybody who leads it, in the other
    groups of the university too.
  * When everybody who leads a group is on the list, the whole group is blocked, with its office.
  * A person is recognized by name in every group.

### Warnings

ProspectAI marks sentences that may be untrue in a message to a startup or professor, whoever
wrote them, in English, French and German:

* "This sentence says that a job is advertised", for example "your job posting";
* "This sentence says that you read something", for example "I read your paper";
* "This sentence says that something is attached", for example "my résumé is attached", when the
  message goes out without a file.

In every message, also to a client or about a job, it marks a sentence with the last name of
somebody at that place who is on your do-not-contact list.

These are word patterns, so they can miss a sentence or mark a harmless one. You must confirm
that the marked sentences are right before you approve. Every edit asks again.

### The attachment

An email to a startup or professor can carry one résumé of the same prospect
([RESUME.md](RESUME.md)):

* The newest résumé with a built PDF that still fits your facts is selected. Choose another
  version or **No résumé** in the draft. A version that uses a fact you rejected, deleted or
  reworded since is not offered. When the draft has it already, the page says so. Check the résumé
  and build it again to use it.
* The email file contains the PDF, named after your display name, for example
  `resume-Alex-Example.pdf`. ProspectAI adds one line below your signature: "Attachment: résumé
  (PDF)", "Pièce jointe : CV (PDF)" or "Anlage: Lebenslauf (PDF)".
* The PDF is read when you download the file. The export stops and says why when the résumé was
  changed, no longer fits your facts, or was built again after you approved the email, and when its
  PDF is missing, damaged or larger than 5 MB. A résumé that was built again only needs another
  look: review and approve the email again. The attachment is never left out silently.
* Without a TeX engine there is no PDF, and the email file has no attachment.
* Copied text, application pages and contact forms carry no file. The page offers the PDF next
  to the text.
* **I sent it** stores the résumé version in the timeline.

### Why the country rules do not apply

ProspectAI treats a message to a startup or professor as a personal application, so the country
rules for client messages are not used. **This is an interpretation, not legal advice.** No
official text was found that exempts job applications by name. It rests on two sources:

* A personal application offers no goods or services. In case C-102/20 the EU Court of Justice
  treated advertising as direct marketing because it had a commercial purpose
  ([case summary](https://www.thomashelbing.com/en/wissen/dsgvo-hub/rechtsprechung/1.4.35-eugh-stwl-pegnitz)).
* The German employment agency writes that applications to companies without an advertised job
  often pay off at small and medium-sized companies, that they should go to a contact person, and
  that applications by email should be written one by one and never sent as mass email
  ([brochure in German, pages 21 and 22](https://www.arbeitsagentur.de/vor-ort/datei/praktische-bewerbungstipps_ba168188.pdf)).

Other countries can see this differently. If you are not sure, use the application page or ask
for advice.

## Drafts written by Claude

**Ask Claude to write it** creates an Email Writer run (`prospectai.draft_task.v1`) in your
Claude mode: Cowork, Claude Code or manual chat. Claude Code runs it with **no tools at all**
and a three-turn limit.

The task contains the opportunity, the organization, the evidence excerpts and the parts of
your profile used for research: headline, skills, qualifications (not experience entries),
services and target roles. It also contains the recipient's name and role when the channel
belongs to a person.

It never contains an email address, a phone number, your name, your contact details, your country,
your work authorization or your CV. Addresses and phone numbers are taken out of every text,
also an address that is written out, such as "name (at) example (dot) com". Dates and reference
numbers ("Job ID 100234567") stay. The names of people on your do-not-contact list are taken out
of all texts, in every spelling in which they are recognized.

For a startup or professor it also contains the position you look for, your research fields,
the growth sign or research work, the language and the greeting. Only evidence about this
startup or group is included, so no advertised job and no other group. Links that contain an
address, a phone number or the name of a listed person are left out. A task for a professor leaves
out your target roles.

The language is that of the organization's own pages when it is English, French or German, and
otherwise English. Starting the run reads these pages once if there is no copy yet (see
[RESUME.md](RESUME.md#startups-and-research-groups)). The local template is always English.

Claude returns a subject and body (`prospectai.draft_result.v1`) or declines when the facts
are too thin. The result is rejected when:

* it is not valid against the schema, or belongs to another task;
* it contains an email address;
* it contains a placeholder or markup such as `[Your name]` or `{{name}}`;
* it links to a page that is not in the task's evidence;
* it cites evidence that was not in the task;
* it repeats a mark such as "(number removed)", which stands where something was taken out;
* it names or greets a person on your do-not-contact list.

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
Country rule overrides and the two waiting periods are in `preferences.json` in the data
folder.
Removing the demo data also removes its drafts and the do-not-contact entries that point to
demo organizations or people.
