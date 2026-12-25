import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OutreachSettingsCard } from "@/components/OutreachSettingsCard";
import {
  ApiError,
  api,
  type AgentInfo,
  type Campaign,
  type ChannelEligibility,
  type Draft,
  type Eligibility,
  type OutreachRules,
  type PersonWithoutAddress,
  type Profile,
  type ProspectDetail,
  type ProspectKind,
  type ProspectRow,
  type ResearchRun,
  type Resume,
  type TrackerRow,
} from "@/lib/api";
import { CampaignsPage } from "@/pages/Campaigns";
import { Dashboard } from "@/pages/Dashboard";
import { DraftPage } from "@/pages/Drafts";
import { DailyStep } from "@/pages/Onboarding";
import { ProspectDetailPage } from "@/pages/ProspectDetail";
import { ProspectsPage } from "@/pages/Prospects";
import { ResearchPage } from "@/pages/Research";
import { ResearchRunPage } from "@/pages/ResearchRunPage";
import { ResumePage } from "@/pages/Resumes";
import { TrackerPage } from "@/pages/Tracker";

// --- fictional data -------------------------------------------------------------------------

const SITE = "https://acme.example.com";
const PAGE = `${SITE}/careers`;
const QUOTE = "Please use our careers page.";

function channel(id: number, rank: number, extra: Partial<ChannelEligibility> = {}): ChannelEligibility {
  return {
    channel_id: id,
    contact_id: null,
    contact_name: null,
    contact_role: null,
    do_not_contact: false,
    do_not_contact_reason: null,
    channel_type: "published_organizational_email",
    value: "jobs@acme.example.com",
    source_url: `${SITE}/contact`,
    rank,
    rank_label: "Address for applications",
    status: "eligible",
    form: "email",
    reasons: [],
    requirements: ["identify_sender"],
    open_draft_id: null,
    is_demo: false,
    ...extra,
  };
}

const cto = channel(11, 1, {
  contact_id: 7,
  contact_name: "Sam Sample",
  contact_role: "CTO",
  channel_type: "published_professional_email",
  value: "sam.sample@acme.example.com",
  source_url: `${SITE}/team`,
  rank_label: "Head of engineering",
});
const jobs = channel(12, 4);
const page = channel(13, 6, {
  channel_type: "application_url",
  value: PAGE,
  form: "application_page",
  rank_label: "Application page",
});
/** A phone number. The backend never allows a draft for one. */
const PHONE_REASON = "Phone numbers are for calling. ProspectAI drafts emails and application messages only.";
const phone = (id: number, rank: number, value: string, extra: Partial<ChannelEligibility> = {}) =>
  channel(id, rank, {
    channel_type: "business_phone",
    value,
    status: "ineligible",
    form: "none",
    rank_label: "Other",
    reasons: [PHONE_REASON],
    requirements: [],
    ...extra,
  });
const ceo: PersonWithoutAddress = {
  name: "Robin Sample",
  role: "CEO",
  source_url: `${SITE}/about`,
  rank: 2,
  rank_label: "Company head",
  do_not_contact: false,
  do_not_contact_reason: null,
};

function eligibility(extra: Partial<Eligibility> = {}): Eligibility {
  return {
    prospect_id: 3,
    purpose: "application",
    status: "eligible",
    reasons: [],
    checked_at: "2026-12-24T10:00:00Z",
    channels: [cto, jobs, page],
    suggested_channel_id: 11,
    greets: "Sam Sample",
    people: [ceo],
    open_message: null,
    ...extra,
  };
}

const row: ProspectRow = {
  id: 3,
  kind: "startup",
  status: "new",
  title: "Acme Example raises a seed round",
  organization_name: "Acme Example",
  country: "DE",
  remote_policy: "unknown",
  url: SITE,
  source_name: "claude_manual",
  evidence_count: 1,
  contact_count: 2,
  score_total: 70,
  eligibility_status: "eligible",
  campaign_id: 1,
  campaign_name: "Autumn search",
  research_run_id: null,
  posted_at: "2026-12-10T00:00:00Z",
  deadline_at: null,
  is_demo: false,
  created_at: "2026-12-20T10:00:00Z",
};

function detail(extra: Partial<ProspectDetail> = {}): ProspectDetail {
  return {
    ...row,
    eligibility_reasons: [],
    follow_up_at: null,
    summary: null,
    location_text: null,
    requirements_text: null,
    agent_notes: null,
    notes: null,
    first_seen_at: null,
    last_seen_at: null,
    score: null,
    activities: [],
    organization: null,
    evidence: [],
    contacts: [],
    channels: [],
    signal: {
      type: "funding",
      title: "Acme Example raises a seed round",
      url: "https://news.example.org/acme/seed",
      date: "2026-12-10",
      year: null,
    },
    position: "Junior full-time job",
    fields: [],
    application_policy: null,
    application_policy_quote: null,
    application_policy_url: null,
    ...extra,
  };
}

const professor = detail({
  kind: "professor",
  title: "Query planning for shared databases",
  organization_name: "Data Systems Group",
  signal: {
    type: "publication",
    title: "Query planning for shared databases",
    url: "https://cs.example.edu/data-systems-group/publications",
    date: "2026-03-05",
    year: 2026,
  },
  position: "Doctorate",
  fields: ["Data and databases"],
});

const draft: Draft = {
  id: 5,
  prospect_id: 3,
  prospect_kind: "startup",
  prospect_title: "Acme Example raises a seed round",
  organization_name: "Acme Example",
  campaign_id: 1,
  campaign_name: "Startups",
  contact_channel_id: 11,
  research_run_id: null,
  origin: "template",
  purpose: "application",
  recipient: "sam.sample@acme.example.com",
  recipient_name: "Sam Sample",
  subject: "Spontaneous application: Backend Engineer",
  body: "Dear Sam Sample,\n\nI build APIs.\n\nKind regards,",
  closing: "Alex Example",
  resume_id: null,
  resume_choices: [],
  resume_problem: null,
  pdf_to_add: null,
  status: "draft",
  language: "en",
  evidence_ids: [1],
  requirements: ["identify_sender"],
  warnings: [],
  created_at: "2026-12-24T09:00:00Z",
  updated_at: "2026-12-24T09:00:00Z",
  approved_at: null,
  exported_at: null,
  sent_at: null,
  is_demo: false,
};
const pageDraft: Draft = {
  ...draft,
  contact_channel_id: 13,
  recipient: PAGE,
  recipient_name: null,
  status: "approved",
};
const WARNING =
  "This sentence says that you read something: “I read your blog.”. Keep it only if it is true.";

const resume: Resume = {
  id: 8,
  prospect_id: 3,
  kind: "startup",
  title: "Acme Example raises a seed round",
  organization: "Acme Example",
  version: 1,
  language: "en",
  status: "prepared",
  snapshot: { method: "organization_pages", fetched_at: "2026-12-22T10:00:00Z", needs_confirmation: false },
  requirements: [
    { kind: "topic", text: "Our ordering API runs on FastAPI." },
    { kind: "topic", text: "We store orders in PostgreSQL." },
    { kind: "topic", text: "Deployments run on Kubernetes." },
  ],
  selection: { entry_ids: [], statement_ids: [] },
  content: null,
  flags: [],
  review: null,
  writer_run_id: null,
  reviewer_run_id: null,
  outputs: { tex: true, pdf: true },
  pdf_pages: 1,
  prepared_at: "2026-12-22T11:00:00Z",
  is_demo: false,
};

function renderAt(path: string, route: string, element: React.ReactNode) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path={route} element={element} />
        <Route path="*" element={<p>another page</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

function showProspect(data: ProspectDetail, contacts: Eligibility = eligibility()) {
  vi.spyOn(api, "prospect").mockResolvedValue(data);
  vi.spyOn(api, "eligibility").mockResolvedValue(contacts);
  return renderAt("/prospects/3", "/prospects/:id", <ProspectDetailPage />);
}

function showDraft(data: Draft) {
  vi.spyOn(api, "draft").mockResolvedValue(data);
  return renderAt("/drafts/5", "/drafts/:id", <DraftPage />);
}

/** The user comes back right after this is on the page, before React has done its other work. */
function focusOnceShown(isShown: () => unknown) {
  const observer = new MutationObserver(() => {
    if (!isShown()) return;
    observer.disconnect();
    window.dispatchEvent(new Event("focus"));
  });
  observer.observe(document.body, { childList: true, subtree: true });
}

/** The people and addresses of the "Who to write to" card, best first. */
async function contactEntries() {
  const list = await screen.findByRole("list", { name: "People and addresses, best first" });
  return within(list)
    .getAllByRole("listitem")
    .filter((item) => item.parentElement === list);
}

beforeEach(() => {
  vi.spyOn(api, "resumes").mockResolvedValue([]);
});

// --- who to write to ------------------------------------------------------------------------

describe("Who to write to", () => {
  it("lists people and addresses together, best first", async () => {
    showProspect(detail());
    expect(await screen.findByText("Who to write to")).toBeInTheDocument();
    expect(screen.queryByText("Outreach")).not.toBeInTheDocument();

    const entries = await contactEntries();
    expect(entries).toHaveLength(4);
    const [first, second, third, last] = entries.map((entry) => within(entry));
    expect(first.getByText("Sam Sample")).toBeInTheDocument();
    expect(first.getByText("CTO")).toBeInTheDocument();
    expect(first.getByText("sam.sample@acme.example.com")).toBeInTheDocument();
    expect(first.getByText("Head of engineering")).toBeInTheDocument();
    expect(first.getByRole("link", { name: /acme\.example\.com\/team/ })).toHaveAttribute(
      "href",
      `${SITE}/team`,
    );
    expect(second.getByText("Robin Sample")).toBeInTheDocument();
    expect(second.getByText("CEO")).toBeInTheDocument();
    expect(second.getByText("Company head")).toBeInTheDocument();
    expect(second.getByText("No published address")).toBeInTheDocument();
    expect(second.queryByRole("button")).not.toBeInTheDocument();
    expect(third.getByText("jobs@acme.example.com")).toBeInTheDocument();
    expect(third.getByText("Address for applications")).toBeInTheDocument();
    expect(last.getByText("Application page")).toBeInTheDocument();
  });

  it("marks only the suggested entry and lets the user pick another", async () => {
    const create = vi.spyOn(api, "createDraft").mockResolvedValue(draft);
    const user = userEvent.setup();
    showProspect(detail());
    const entries = await contactEntries();
    expect(screen.getAllByText("Suggested")).toHaveLength(1);
    expect(within(entries[0]).getByText("Suggested")).toBeInTheDocument();
    // The others can be chosen, but only one of them looks like the main button.
    const write = (entry: HTMLElement) => within(entry).getByRole("button", { name: "Write a draft" });
    expect(write(entries[0]).className).toContain("bg-primary");
    expect(write(entries[2]).className).not.toContain("bg-primary");
    await user.click(write(entries[2]));
    expect(create).toHaveBeenCalledWith(3, 12);
  });

  it("names the person greeted at a shared address", async () => {
    showProspect(detail(), eligibility({ channels: [jobs], suggested_channel_id: 12 }));
    const entries = await contactEntries();
    expect(within(entries[1]).getByText("The message greets Sam Sample by name.")).toBeInTheDocument();
  });

  it("shows why an entry cannot be used and offers no draft for it", async () => {
    const reason = "A check found that this address does not accept mail.";
    showProspect(
      detail(),
      eligibility({ channels: [{ ...cto, status: "ineligible", reasons: [reason] }, jobs], suggested_channel_id: 12 }),
    );
    const [first, , third] = await contactEntries();
    expect(within(first).getByText(reason)).toBeInTheDocument();
    expect(within(first).queryByRole("button", { name: /Write a draft|Ask Claude/ })).toBeNull();
    expect(within(first).queryByText("Suggested")).toBeNull();
    expect(within(third).getByText("Suggested")).toBeInTheDocument();
  });

  it("shows people on the do-not-contact list without a way to write to them", async () => {
    showProspect(
      detail(),
      eligibility({
        channels: [{ ...cto, status: "ineligible", reasons: ["On your do-not-contact list."] }],
        people: [{ ...ceo, do_not_contact: true }],
        suggested_channel_id: null,
        greets: null,
      }),
    );
    const entries = await contactEntries();
    expect(entries).toHaveLength(2);
    for (const entry of entries) {
      expect(within(entry).getByText("On your do-not-contact list.")).toBeInTheDocument();
      expect(within(entry).queryByRole("button", { name: /Write a draft|Ask Claude/ })).toBeNull();
    }
    expect(screen.queryByText("Suggested")).not.toBeInTheDocument();
  });

  it("shows the policy and makes the application page the main action", async () => {
    const reason = `They ask for applications through their page only: “${QUOTE}”`;
    const blocked = { ...cto, status: "ineligible" as const, reasons: [reason] };
    const create = vi.spyOn(api, "createDraft").mockResolvedValue(draft);
    const requests = vi.spyOn(globalThis, "fetch");
    showProspect(
      detail({ application_policy: "page_only", application_policy_quote: QUOTE }),
      eligibility({ channels: [blocked, page], suggested_channel_id: 13 }),
    );
    const open = await screen.findByRole("link", { name: /Open application page/ });
    expect(open).toHaveAttribute("href", PAGE);
    expect(open).toHaveAttribute("target", "_blank");
    expect(open).toHaveAttribute("rel", "noopener noreferrer");
    const entries = await contactEntries();
    // The reason stands above the list and at every address it blocks.
    expect(screen.getAllByText(reason)).toHaveLength(2);
    expect(within(entries[0]).getByText(reason)).toBeInTheDocument();
    // One main button: the draft for the page is still there, but steps back.
    const write = within(entries[2]).getByRole("button", { name: "Write a draft" });
    expect(open.className).toContain("bg-primary");
    expect(write.className).not.toContain("bg-primary");
    expect(create).not.toHaveBeenCalled();
    expect(requests).not.toHaveBeenCalled();
  });

  it.each([
    ["email_ok", "They welcome applications by email"],
    ["page_only", "They ask for applications through their page only"],
    ["no_unsolicited", "They do not accept unsolicited messages"],
  ] as const)("shows what they say about applications with its page (%s)", async (policy, text) => {
    const url = "https://cs.example.edu/data-systems-group/join";
    showProspect(
      { ...professor, application_policy: policy, application_policy_quote: QUOTE, application_policy_url: url },
      eligibility({ channels: [cto] }),
    );
    const said = (await screen.findByText(`${text}: “${QUOTE}”`)).parentElement!;
    expect(within(said).getByRole("link")).toHaveAttribute("href", url);
    expect(said).toHaveTextContent(`Source: ${url}`);
  });

  it("keeps the draft as the main action where an email is welcome", async () => {
    showProspect(
      detail({ application_policy: "email_ok", application_policy_quote: QUOTE }),
      eligibility({ channels: [cto, page] }),
    );
    expect(await screen.findByText(`They welcome applications by email: “${QUOTE}”`)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Open application page/ })).not.toBeInTheDocument();
    const write = screen.getAllByRole("button", { name: "Write a draft" })[0];
    expect(write.className).toContain("bg-primary");
  });

  it("says nothing about emails being welcome without the sentence", async () => {
    showProspect(detail({ application_policy: "email_ok", application_policy_quote: null }));
    await contactEntries();
    expect(screen.queryByText(/They welcome/)).not.toBeInTheDocument();
  });

  it("does not send the user to a blocked application page", async () => {
    showProspect(
      detail({ application_policy: "no_unsolicited", application_policy_quote: null }),
      eligibility({
        channels: [{ ...page, status: "ineligible", reasons: ["On your do-not-contact list."] }],
        suggested_channel_id: null,
      }),
    );
    expect(await screen.findByText("They do not accept unsolicited messages.")).toBeInTheDocument();
    await contactEntries();
    expect(screen.queryByRole("link", { name: /Open application page/ })).not.toBeInTheDocument();
  });

  it("explains an empty list", async () => {
    showProspect(detail(), eligibility({ channels: [], people: [], suggested_channel_id: null }));
    expect(await screen.findByText(/No published contact channel yet/)).toBeInTheDocument();
  });

  it("orders client contacts the same way and keeps the country rules", async () => {
    showProspect(
      detail({ kind: "client", signal: null, position: null }),
      eligibility({ purpose: "client", channels: [cto] }),
    );
    expect(await screen.findByText("Who to write to")).toBeInTheDocument();
    expect(await contactEntries()).toHaveLength(2);
    expect(screen.getByText(/country rules apply/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Tailor résumé" })).not.toBeInTheDocument();
  });

  it.each(["job", "research"] as const)("leaves the card of %s prospects as it is", async (kind) => {
    showProspect(
      detail({ kind, signal: null, position: null }),
      eligibility({ people: [], channels: [channel(12, 99, { rank_label: "Other" })] }),
    );
    expect(await screen.findByText("Outreach")).toBeInTheDocument();
    expect(await screen.findByText("jobs@acme.example.com")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Write a draft" })).toBeInTheDocument();
    expect(screen.queryByText("Who to write to")).not.toBeInTheDocument();
    expect(screen.queryByText("Other")).not.toBeInTheDocument();
    expect(screen.queryByText("Suggested")).not.toBeInTheDocument();
    expect(screen.getByText("Opportunity")).toBeInTheDocument();
    expect(screen.getByText("Deadline")).toBeInTheDocument();
  });
});

describe("One entry per person", () => {
  const entry = async (index: number) => within((await contactEntries())[index]);

  it("puts all addresses and the phone number of a person into one entry", async () => {
    const create = vi.spyOn(api, "createDraft").mockResolvedValue(draft);
    const second = { ...cto, channel_id: 21, value: "sam@acme.example.com" };
    const number = phone(20, 1, "+49 30 5550102", {
      contact_id: 7, contact_name: "Sam Sample", contact_role: "CTO", rank_label: "Head of engineering",
    });
    const user = userEvent.setup();
    showProspect(detail(), eligibility({ channels: [number, cto, second, jobs] }));
    expect(await contactEntries()).toHaveLength(3);
    const sam = await entry(0);
    expect(sam.getAllByText("Sam Sample")).toHaveLength(1);
    expect(sam.getAllByText("Head of engineering")).toHaveLength(1);
    expect(sam.getAllByText("Suggested")).toHaveLength(1);
    expect(sam.getByText("sam.sample@acme.example.com")).toBeInTheDocument();
    expect(sam.getByText("Phone: +49 30 5550102")).toBeInTheDocument();
    expect(sam.queryByText(PHONE_REASON)).not.toBeInTheDocument();
    expect(sam.queryByText("No published address")).not.toBeInTheDocument();
    const buttons = sam.getAllByRole("button", { name: "Write a draft" });
    expect(buttons).toHaveLength(2);
    await user.click(buttons[1]);
    expect(create).toHaveBeenCalledWith(3, 21);
  });

  it("shows somebody with only a phone number at the rank of their role", async () => {
    const robin = phone(20, 2, "+49 30 5550101", {
      contact_id: 8, contact_name: "Robin Sample", contact_role: "CEO", rank_label: "Company head",
    });
    showProspect(detail(), eligibility({ channels: [cto, robin, jobs], people: [] }));
    const second = await entry(1);
    expect(second.getByText("Robin Sample")).toBeInTheDocument();
    expect(second.getByText("Company head")).toBeInTheDocument();
    expect(second.getByText("No published address")).toBeInTheDocument();
    expect(second.getByText("Phone: +49 30 5550101")).toBeInTheDocument();
    expect(second.queryByRole("button")).not.toBeInTheDocument();
  });

  it("says that somebody with only a phone number is on the do-not-contact list", async () => {
    const robin = phone(20, 2, "+49 30 5550101", {
      contact_id: 8, contact_name: "Robin Sample", contact_role: "CEO", rank_label: "Company head",
      do_not_contact: true,
    });
    showProspect(detail(), eligibility({ channels: [cto, robin], people: [] }));
    expect((await entry(1)).getByText("On your do-not-contact list.")).toBeInTheDocument();
  });

  it("names the listed person whom somebody can be", async () => {
    const reason = "This can be Sam Sample, who is on your do-not-contact list.";
    const listed = { do_not_contact: true, do_not_contact_reason: reason };
    const robin = phone(20, 2, "+49 30 5550101", {
      contact_id: 8, contact_name: "S. Sample", contact_role: "CEO", rank_label: "Company head", ...listed,
    });
    const without = { ...ceo, name: "Samuel Sample", ...listed };
    showProspect(detail(), eligibility({ channels: [cto, robin], people: [without] }));
    const entries = await contactEntries();
    expect(entries).toHaveLength(3);
    for (const found of entries.slice(1)) {
      expect(within(found).getByText(reason)).toBeInTheDocument();
      expect(within(found).queryByText("On your do-not-contact list.")).not.toBeInTheDocument();
    }
  });

  it("keeps two people with the same name apart", async () => {
    const other = { ...cto, channel_id: 21, contact_id: 9, value: "s.sample@acme.example.com" };
    showProspect(detail(), eligibility({ channels: [cto, other], people: [] }));
    expect(await contactEntries()).toHaveLength(2);
  });

  it("lists phone numbers without a person at the end", async () => {
    const kim = { ...ceo, name: "Kim Example", role: "Accountant", rank: 99, rank_label: "Other" };
    showProspect(detail(), eligibility({ channels: [cto, phone(20, 99, "+49 30 5550100")], people: [kim] }));
    expect((await entry(1)).getByText("Kim Example")).toBeInTheDocument();
    const last = await entry(2);
    expect(last.getByText("+49 30 5550100")).toBeInTheDocument();
    expect(last.getByText(PHONE_REASON)).toBeInTheDocument();
    expect(last.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("While pages are read", () => {
  const announced = () =>
    screen.getAllByRole("status").map((region) => region.textContent).filter(Boolean);

  it.each([
    ["startup", "Reading their pages. This can take a minute."],
    ["professor", "Reading their pages. This can take a minute."],
    ["job", "Reading the page of the posting. This can take a moment."],
  ] as const)("says so for a résumé (%s)", async (kind, text) => {
    let fail = (_: Error) => {};
    vi.spyOn(api, "startResume").mockReturnValue(new Promise((_, reject) => (fail = reject)));
    const user = userEvent.setup();
    showProspect(detail({ kind }));
    const start = await screen.findByRole("button", { name: "Tailor résumé" });
    const regions = screen.getAllByRole("status");
    expect(announced()).not.toContain(text);
    await user.click(start);
    expect(announced()).toContain(text);
    // The region was there before its text: only then is the change read out.
    expect(regions).toContain(screen.getByText(text));
    fail(new Error("Too little is published."));
    expect(await screen.findByText("Too little is published.")).toBeInTheDocument();
    expect(screen.queryByText(text)).not.toBeInTheDocument();
  });

  const TASK = "Preparing the task. Their pages are read first if needed. This can take a minute.";

  it("says so for an email, beside the button that was pressed", async () => {
    let fail = (_: Error) => {};
    vi.spyOn(api, "createClaudeDraft").mockReturnValue(new Promise((_, reject) => (fail = reject)));
    const user = userEvent.setup();
    showProspect(detail());
    const [first] = await contactEntries();
    await user.click(within(first).getByRole("button", { name: "Ask Claude to write it" }));
    expect(announced()).toEqual([TASK]);
    expect(within(first).getByText(TASK)).toBeInTheDocument();
    fail(new Error("Finish onboarding first."));
    expect(await screen.findByText("Finish onboarding first.")).toBeInTheDocument();
    expect(announced()).toEqual([]);
  });

  it.each([
    ["a client", detail({ kind: "client", signal: null, position: null })],
    ["a job", detail({ kind: "job", signal: null, position: null })],
    ["demo data", detail({ is_demo: true })],
  ])("says nothing where no page is read (%s)", async (_, data) => {
    vi.spyOn(api, "createClaudeDraft").mockReturnValue(new Promise(() => {}));
    vi.spyOn(api, "startResume").mockReturnValue(new Promise(() => {}));
    const user = userEvent.setup();
    showProspect(data);
    const [ask] = await screen.findAllByRole("button", { name: "Ask Claude to write it" });
    await user.click(ask);
    expect(screen.queryByText(TASK)).not.toBeInTheDocument();
    if (data.is_demo) {
      await user.click(screen.getByRole("button", { name: "Tailor résumé" }));
      expect(screen.queryByText(/^Reading/)).not.toBeInTheDocument();
    }
  });
});

describe("An open message to the same place", () => {
  const reason = (what: string) =>
    `There is already an open message to Acme Example (${what}). Finish or discard it first.`;
  const openDraft = { reason: reason("draft 5"), draft_id: 5, run_id: null };
  const writeButtons = () => screen.queryAllByRole("button", { name: /Write a draft|Ask Claude/ });

  it("replaces every write button by one link to the draft", async () => {
    showProspect(
      detail(),
      eligibility({ channels: [{ ...cto, open_draft_id: 5 }, jobs, page], open_message: openDraft }),
    );
    const notice = await screen.findByText(openDraft.reason);
    const entries = await contactEntries();
    expect(
      notice.compareDocumentPosition(entries[0]) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(writeButtons()).toHaveLength(0);
    expect(screen.queryByText("Draft allowed")).not.toBeInTheDocument();
    // Above the list, and at the entry it was written for.
    const links = screen.getAllByRole("link", { name: "Open draft" });
    expect(links.map((link) => link.getAttribute("href"))).toEqual(["/drafts/5", "/drafts/5"]);
    expect(within(entries[0]).getByRole("link", { name: "Open draft" })).toBe(links[1]);
  });

  it("links to a waiting run of the Email Writer", async () => {
    const message = { reason: reason("research run 21"), draft_id: null, run_id: 21 };
    showProspect(detail(), eligibility({ open_message: message }));
    expect(await screen.findByText(message.reason)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open run" })).toHaveAttribute("href", "/research/21");
    expect(writeButtons()).toHaveLength(0);
  });

  it("also counts the draft of another prospect there", async () => {
    const message = { reason: reason("draft 31"), draft_id: 31, run_id: null };
    showProspect(professor, eligibility({ open_message: message }));
    expect(await screen.findByRole("link", { name: "Open draft" })).toHaveAttribute("href", "/drafts/31");
    expect(writeButtons()).toHaveLength(0);
  });

  it("gives the buttons back after the draft was discarded", async () => {
    let open = true;
    vi.spyOn(api, "prospect").mockResolvedValue(detail());
    vi.spyOn(api, "eligibility").mockImplementation(async () =>
      eligibility({ open_message: open ? openDraft : null }),
    );
    vi.spyOn(api, "draft").mockResolvedValue(draft);
    vi.spyOn(api, "discardDraft").mockImplementation(async () => {
      open = false;
      return { ...draft, status: "discarded" };
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/prospects/3"]}>
        <Routes>
          <Route path="/prospects/:id" element={<ProspectDetailPage />} />
          <Route path="/drafts/:id" element={<DraftPage />} />
        </Routes>
      </MemoryRouter>,
    );
    await user.click(await screen.findByRole("link", { name: "Open draft" }));
    await user.click(await screen.findByRole("button", { name: "Discard draft" }));
    expect(await screen.findByText("Discarded.")).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: draft.prospect_title }));
    await contactEntries();
    expect(writeButtons().length).toBeGreaterThan(0);
    expect(screen.queryByText(openDraft.reason)).not.toBeInTheDocument();
  });

  it("notices a draft that was finished in another tab", async () => {
    showProspect(detail(), eligibility({ open_message: openDraft }));
    const check = vi
      .spyOn(api, "eligibility")
      .mockResolvedValueOnce(eligibility({ open_message: openDraft }))
      .mockResolvedValue(eligibility());
    focusOnceShown(() => screen.queryByText(openDraft.reason));
    await waitFor(() => expect(writeButtons().length).toBeGreaterThan(0));
    expect(check).toHaveBeenCalledTimes(2);
    // Nothing is waited for any more, so coming back again asks for nothing.
    window.dispatchEvent(new Event("focus"));
    expect(check).toHaveBeenCalledTimes(2);
  });
});

// --- growth sign and research ---------------------------------------------------------------

describe("Growth sign and research", () => {
  it("shows a startup's growth sign, its date and the position", async () => {
    showProspect(detail());
    expect(await screen.findByText("Growth sign")).toBeInTheDocument();
    expect(screen.queryByText("Opportunity")).not.toBeInTheDocument();
    expect(screen.queryByText("Deadline")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Acme Example raises a seed round/ })).toHaveAttribute(
      "href",
      "https://news.example.org/acme/seed",
    );
    const day = new Date("2026-12-10T12:00:00Z").toLocaleDateString();
    expect(screen.getByText(new RegExp(`Funding · ${day}`))).toBeInTheDocument();
    expect(screen.getByText("Junior full-time job")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Tailor résumé" })).toBeInTheDocument();
  });

  it("does not call the reading date of a growing team its date of publication", async () => {
    const signal = { ...detail().signal!, type: "growing_team" as const };
    const day = new Date("2026-12-10T12:00:00Z").toLocaleDateString();
    showProspect(detail({ signal, posted_at: null }));
    expect(
      await screen.findByText(`Growing team · no date published, page read on ${day}`),
    ).toBeInTheDocument();
  });

  it("shows the date of a growing team when its page has one", async () => {
    const signal = { ...detail().signal!, type: "growing_team" as const };
    const day = new Date("2026-12-10T12:00:00Z").toLocaleDateString();
    showProspect(detail({ signal }));
    expect(await screen.findByText(`Growing team · ${day}`)).toBeInTheDocument();
  });

  it("shows only the year of a professor's publication", async () => {
    showProspect(professor);
    expect(await screen.findByText("Research")).toBeInTheDocument();
    expect(screen.getByText("Publication · 2026")).toBeInTheDocument();
    expect(screen.getByText("Doctorate")).toBeInTheDocument();
    expect(screen.getByText("Data and databases")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Tailor résumé" })).toBeInTheDocument();
  });

  it("shows the card without a sign that is missing", async () => {
    showProspect(detail({ signal: null, position: null, summary: "Builds an ordering API." }));
    expect(await screen.findByText("Growth sign")).toBeInTheDocument();
    expect(screen.getByText("Builds an ordering API.")).toBeInTheDocument();
  });

  it("does not link a sign whose address is not a web page", async () => {
    showProspect(
      detail({ title: "Acme Example", signal: { ...detail().signal!, url: "javascript:alert(1)" } }),
    );
    expect(await screen.findByText("Acme Example raises a seed round")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /raises a seed round/ })).not.toBeInTheDocument();
  });
});

// --- drafts ---------------------------------------------------------------------------------

describe("Warnings of a draft", () => {
  const warned: Draft = { ...draft, warnings: [WARNING] };
  const approve = () => screen.getByRole("button", { name: "I checked it: approve" });
  const confirm = () => screen.getByRole("checkbox", { name: "These sentences are right" });

  it("needs the confirmation before approval", async () => {
    const approved = vi.spyOn(api, "approveDraft").mockResolvedValue({ ...warned, status: "approved" });
    const user = userEvent.setup();
    showDraft(warned);
    const warning = await screen.findByText(WARNING);
    // Above the text, so that it is read first.
    expect(
      warning.compareDocumentPosition(screen.getByLabelText("Text")) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(confirm()).not.toBeChecked();
    expect(approve()).toBeDisabled();
    await user.click(confirm());
    await user.click(approve());
    expect(approved).toHaveBeenCalledWith(5, warned.updated_at, true);
    expect(await screen.findByText("Approved.")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("asks again after every edit", async () => {
    vi.spyOn(api, "updateDraft").mockImplementation(async (_id, data) => ({ ...warned, body: data.body! }));
    const user = userEvent.setup();
    showDraft(warned);
    await user.click(await screen.findByRole("checkbox", { name: "These sentences are right" }));
    await user.type(screen.getByLabelText("Text"), " More.");
    expect(confirm()).not.toBeChecked();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(confirm()).toBeEnabled());
    expect(confirm()).not.toBeChecked();
    expect(approve()).toBeDisabled();
  });

  it("asks again for another draft", async () => {
    vi.spyOn(api, "draft").mockImplementation(async (id) => ({ ...warned, id }));
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/drafts/5", "/drafts/6"]} initialIndex={0}>
        <Routes>
          <Route path="/drafts/:id" element={<><NextDraft /><DraftPage /></>} />
        </Routes>
      </MemoryRouter>,
    );
    await user.click(await screen.findByRole("checkbox", { name: "These sentences are right" }));
    await user.click(screen.getByRole("link", { name: "next draft" }));
    await waitFor(() => expect(api.draft).toHaveBeenCalledWith(6));
    await waitFor(() => expect(confirm()).not.toBeChecked());
  });

  it("shows the refusal of the backend", async () => {
    const refusal = "Check the marked sentences and confirm that they are right before approving.";
    vi.spyOn(api, "approveDraft").mockRejectedValue(new ApiError(409, refusal, refusal));
    const user = userEvent.setup();
    showDraft(draft);
    await user.click(await screen.findByRole("button", { name: "I checked it: approve" }));
    expect(await screen.findByText(refusal)).toBeInTheDocument();
  });

  it("sends the version that was shown, and the confirmation only when it was given", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(async () => new Response(JSON.stringify(draft)));
    // The time goes back as it came: a Date would cut its microseconds.
    const seen = "2026-12-24T10:00:00.123456Z";
    await api.approveDraft(5, seen);
    expect(fetchMock.mock.calls[0][1]?.body).toBe(`{"updated_at":"${seen}"}`);
    await api.approveDraft(5, seen, true);
    expect(fetchMock.mock.calls[1][1]?.body).toBe(`{"updated_at":"${seen}","confirm_warnings":true}`);
  });
});

describe("Draft that was changed in another tab", () => {
  const refusal =
    "This draft was changed since you opened it, for example in another tab. Read its current text first.";
  const refused = () => new ApiError(409, refusal, refusal);
  const other: Draft = {
    ...draft,
    body: "The text from the other tab.",
    updated_at: "2026-12-24T11:00:00.000001Z",
  };
  const text = () => screen.getByLabelText("Text");
  const save = () => screen.getByRole("button", { name: "Save changes" });
  const approve = () => screen.getByRole("button", { name: "I checked it: approve" });
  const focus = () => act(async () => void window.dispatchEvent(new Event("focus")));

  /** The page shows `draft`, then another tab stores `current`. */
  async function openThenChange(current: Draft = other) {
    showDraft(draft);
    await screen.findByLabelText("Text");
    vi.mocked(api.draft).mockResolvedValue(current);
    return userEvent.setup();
  }

  it("shows the current text instead of approving an unread one", async () => {
    const approved = vi.spyOn(api, "approveDraft").mockRejectedValueOnce(refused());
    const user = await openThenChange();
    await user.click(approve());
    expect(await screen.findByDisplayValue(other.body)).toBe(text());
    expect(screen.getByRole("alert")).toHaveTextContent(refusal);
    expect(screen.queryByText("Your changes were not saved")).not.toBeInTheDocument();

    approved.mockResolvedValue({ ...other, status: "approved" });
    await user.click(approve());
    expect(approved).toHaveBeenNthCalledWith(1, 5, draft.updated_at, false);
    expect(approved).toHaveBeenNthCalledWith(2, 5, other.updated_at, false);
    expect(await screen.findByText("Approved.")).toBeInTheDocument();
  });

  it("keeps what was typed next to the current text", async () => {
    const update = vi.spyOn(api, "updateDraft").mockRejectedValueOnce(refused());
    const user = await openThenChange();
    await user.type(text(), " Mine.");
    await user.click(save());
    expect(await screen.findByDisplayValue(other.body)).toBe(text());
    expect(screen.getByText("Your changes were not saved")).toBeInTheDocument();
    expect(screen.getByLabelText("What you typed")).toHaveValue(`${draft.body} Mine.`);
    expect(screen.getByRole("button", { name: "Copy my text" })).toBeInTheDocument();
    expect(save()).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "Use my text" }));
    expect(text()).toHaveValue(`${draft.body} Mine.`);
    expect(screen.queryByText("Your changes were not saved")).not.toBeInTheDocument();
    update.mockImplementation(async (_id, data) => ({ ...other, body: data.body!, updated_at: "later" }));
    await user.click(save());
    expect(update).toHaveBeenLastCalledWith(5, {
      updated_at: other.updated_at,
      subject: draft.subject,
      body: `${draft.body} Mine.`,
    });
  });

  it("keeps a typed subject, and says that the résumé must be chosen again", async () => {
    vi.spyOn(api, "updateDraft").mockRejectedValue(refused());
    const choices: Draft["resume_choices"] = [{ id: 9, version: 2, language: "en" }];
    showDraft({ ...draft, resume_choices: choices });
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("Résumé"), "9");
    vi.mocked(api.draft).mockResolvedValue({ ...other, resume_choices: choices });
    await user.click(save());
    expect(await screen.findByText("Choose the résumé again.")).toBeInTheDocument();
    expect(screen.queryByLabelText("What you typed")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Résumé")).toHaveValue("");

    await user.type(screen.getByLabelText("Subject"), " now");
    vi.mocked(api.draft).mockResolvedValue({ ...other, updated_at: "even later" });
    await user.click(save());
    expect(await screen.findByLabelText("What you typed")).toHaveValue(other.body);
    expect(screen.getByText(`Subject: ${draft.subject} now`)).toBeInTheDocument();
    expect(screen.queryByText("Choose the résumé again.")).not.toBeInTheDocument();
  });

  it("only offers a copy when the draft was sent in the other tab", async () => {
    const reason = "Sent and discarded drafts cannot be changed.";
    vi.spyOn(api, "updateDraft").mockRejectedValue(new ApiError(409, reason, reason));
    const user = await openThenChange({ ...other, status: "exported", sent_at: "2026-12-24T11:00:00Z" });
    await user.type(text(), " Mine.");
    await user.click(save());
    expect(await screen.findByLabelText("What you typed")).toHaveValue(`${draft.body} Mine.`);
    expect(screen.getByRole("button", { name: "Copy my text" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Use my text" })).not.toBeInTheDocument();
  });

  it("leaves the typed text alone when saving failed for another reason", async () => {
    vi.spyOn(api, "updateDraft").mockRejectedValue(new ApiError(409, "The subject cannot be empty."));
    showDraft(draft);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Text"), " Mine.");
    await user.click(save());
    expect(await screen.findByText("The subject cannot be empty.")).toBeInTheDocument();
    expect(text()).toHaveValue(`${draft.body} Mine.`);
    expect(screen.queryByText("Your changes were not saved")).not.toBeInTheDocument();
    expect(save()).toBeEnabled();
  });

  it.each(["Save changes", "I checked it: approve"])("keeps what is typed during: %s", async (name) => {
    let answer: (saved: Draft) => void = () => {};
    const later = () => new Promise<Draft>((resolve) => (answer = resolve));
    vi.spyOn(api, "updateDraft").mockImplementation(later);
    vi.spyOn(api, "approveDraft").mockImplementation(later);
    showDraft(draft);
    const user = userEvent.setup();
    await screen.findByLabelText("Text");
    if (name === "Save changes") await user.type(text(), " One.");
    const sent = (text() as HTMLTextAreaElement).value;
    await user.click(screen.getByRole("button", { name }));
    await user.type(text(), " Two.");
    await act(async () => answer({ ...draft, body: sent, updated_at: "later" }));
    expect(text()).toHaveValue(`${sent} Two.`);
    expect(save()).toBeEnabled();
    expect(approve()).toBeDisabled();
  });

  it("shows the current text when the user comes back to the page", async () => {
    await openThenChange();
    await focus();
    expect(text()).toHaveValue(other.body);
    expect(screen.getByText("This draft was changed somewhere else. This is the current version.")).toBeInTheDocument();
  });

  it("shows the current text when the user comes back at the moment the draft appears", async () => {
    showDraft(draft);
    vi.mocked(api.draft).mockResolvedValue(other);
    focusOnceShown(() => screen.queryByLabelText("Text"));
    expect(await screen.findByDisplayValue(other.body)).toBe(text());
  });

  it("does not touch typed text when the user comes back", async () => {
    const update = vi.spyOn(api, "updateDraft").mockRejectedValue(refused());
    const user = await openThenChange();
    await user.type(text(), " Mine.");
    await focus();
    expect(text()).toHaveValue(`${draft.body} Mine.`);
    // Saving still names the version that the typed text is based on.
    await user.click(save());
    expect(update).toHaveBeenCalledWith(5, expect.objectContaining({ updated_at: draft.updated_at }));
    expect(await screen.findByLabelText("What you typed")).toHaveValue(`${draft.body} Mine.`);
  });
});

describe("Résumé choices of an open draft", () => {
  const focus = () => act(async () => void window.dispatchEvent(new Event("focus")));
  const built: Draft["resume_choices"] = [{ id: 9, version: 1, language: "en" }];

  it("are loaded again when the user comes back from the résumé page", async () => {
    showDraft({ ...draft, warnings: [WARNING] });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("checkbox", { name: "These sentences are right" }));
    expect(screen.queryByLabelText("Résumé")).not.toBeInTheDocument();
    vi.mocked(api.draft).mockResolvedValue({ ...draft, warnings: [WARNING], resume_choices: built });
    await focus();
    expect(screen.getByRole("option", { name: "Version 1 (en)" })).toBeInTheDocument();
    // Nothing else was changed, so the confirmation still holds and there is no message.
    expect(screen.getByRole("checkbox", { name: "These sentences are right" })).toBeChecked();
    expect(screen.queryByText(/changed somewhere else/)).not.toBeInTheDocument();
  });

  it("keep the typed text and the chosen résumé", async () => {
    showDraft({ ...draft, resume_choices: built });
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Text"), " Mine.");
    await user.selectOptions(screen.getByLabelText("Résumé"), "9");
    const more = [{ id: 10, version: 2, language: "en" as const }, ...built];
    vi.mocked(api.draft).mockResolvedValue({ ...draft, resume_choices: more });
    await focus();
    expect(screen.getByRole("option", { name: "Version 2 (en)" })).toBeInTheDocument();
    expect(screen.getByLabelText("Text")).toHaveValue(`${draft.body} Mine.`);
    expect(screen.getByLabelText("Résumé")).toHaveValue("9");
  });

  it("do not bring back an older version while something else is running", async () => {
    let old: (stale: Draft) => void = () => {};
    vi.spyOn(api, "approveDraft").mockResolvedValue({ ...draft, status: "approved", updated_at: "later" });
    showDraft(draft);
    const user = userEvent.setup();
    await screen.findByLabelText("Text");
    vi.mocked(api.draft).mockImplementation(() => new Promise((resolve) => (old = resolve)));
    await focus();
    await user.click(screen.getByRole("button", { name: "I checked it: approve" }));
    expect(await screen.findByText("Approved.")).toBeInTheDocument();
    await act(async () => old(draft));
    expect(screen.getByRole("button", { name: "Approved" })).toBeInTheDocument();
  });

  it("stay as they are when loading fails", async () => {
    showDraft({ ...draft, resume_choices: built });
    await screen.findByLabelText("Text");
    vi.mocked(api.draft).mockRejectedValue(new ApiError(0, "The backend does not answer."));
    await focus();
    expect(screen.getByRole("option", { name: "Version 1 (en)" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("Résumé of a draft", () => {
  const choices: Draft["resume_choices"] = [
    { id: 9, version: 2, language: "en" },
    { id: 8, version: 1, language: "fr" },
  ];
  const withResume: Draft = { ...draft, resume_id: 9, resume_choices: choices };
  const labels = (select: HTMLElement) =>
    within(select).getAllByRole("option").map((option) => option.textContent);

  it("lets the user choose another résumé or none", async () => {
    const update = vi
      .spyOn(api, "updateDraft")
      .mockImplementation(async (_id, data) => ({ ...withResume, resume_id: data.resume_id ?? null }));
    const user = userEvent.setup();
    showDraft(withResume);
    const select = await screen.findByLabelText("Résumé");
    expect(select).toHaveValue("9");
    expect(labels(select)).toEqual(["No résumé", "Version 2 (en)", "Version 1 (fr)"]);

    await user.selectOptions(select, "8");
    expect(screen.getByRole("button", { name: "I checked it: approve" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(update).toHaveBeenLastCalledWith(5, expect.objectContaining({ resume_id: 8 }));
    await user.selectOptions(await screen.findByLabelText("Résumé"), "No résumé");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(update).toHaveBeenLastCalledWith(5, expect.objectContaining({ resume_id: null }));
  });

  it("keeps text that is not saved yet when another résumé is chosen", async () => {
    const update = vi.spyOn(api, "updateDraft").mockResolvedValue(withResume);
    const user = userEvent.setup();
    showDraft(withResume);
    await user.type(await screen.findByLabelText("Text"), " More.");
    await user.selectOptions(screen.getByLabelText("Résumé"), "8");
    expect(screen.getByLabelText("Text")).toHaveValue(`${draft.body} More.`);
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(update).toHaveBeenCalledWith(5, {
      updated_at: draft.updated_at,
      subject: draft.subject,
      body: `${draft.body} More.`,
      resume_id: 8,
    });
  });

  it("shows a chosen résumé that changed since as an option of its own", async () => {
    vi.spyOn(api, "resumes").mockResolvedValue([
      { ...resume, id: 10, version: 3, status: "draft", outputs: { tex: true, pdf: false } },
    ]);
    showDraft({ ...withResume, resume_id: 10 });
    const select = await screen.findByLabelText("Résumé");
    expect(select).toHaveValue("10");
    expect(await within(select).findByRole("option", { name: "Version 3, changed since" })).toBeInTheDocument();
    expect(select).toHaveValue("10");
  });

  it.each([
    ["a job", { ...draft, prospect_kind: "job" as const }],
    ["a client", { ...draft, prospect_kind: "client" as const, purpose: "client" as const }],
    ["an application page", pageDraft],
  ])("has no select for %s", async (_name, data) => {
    showDraft(data);
    expect(await screen.findByLabelText("Text")).toBeInTheDocument();
    expect(screen.queryByLabelText("Résumé")).not.toBeInTheDocument();
    expect(screen.queryByText(/has no attachment/)).not.toBeInTheDocument();
  });

  it("says that an email without a built résumé has no attachment", async () => {
    showDraft(draft);
    expect(await screen.findByText(/No résumé PDF is ready .* so the email file has no attachment\./)).toBeInTheDocument();
  });

  it("reminds the user to add the PDF next to copied text", async () => {
    vi.spyOn(api, "exportDraft").mockResolvedValue({
      recipient: draft.recipient, subject: draft.subject, text: "The text", is_email: true,
    });
    const user = userEvent.setup();
    showDraft({ ...withResume, status: "approved" });
    expect(await screen.findByLabelText("Résumé")).toBeInTheDocument();
    expect(screen.queryByText("Add this PDF yourself")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show the final text" }));
    expect(await screen.findByText("Add this PDF yourself")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download résumé version 2 (PDF)" })).toBeInTheDocument();
  });

  it("says why the chosen résumé cannot go out, and that a new review is needed", async () => {
    const problem =
      "Résumé version 2 was built again after you approved this email. Review the email again.";
    const outdated: Draft = { ...withResume, status: "approved", resume_problem: problem };
    const approve = vi
      .spyOn(api, "approveDraft")
      .mockResolvedValue({ ...withResume, status: "approved" });
    const user = userEvent.setup();
    showDraft(outdated);
    expect(await screen.findByText(problem)).toBeInTheDocument();
    expect(screen.getByText("Needs review")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show the final text" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Download email file (.eml)" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "I checked it: approve" }));
    expect(approve).toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByText(problem)).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Show the final text" })).toBeEnabled();
  });

  it("asks for the marked sentences again when the résumé was built again", async () => {
    showDraft({ ...withResume, status: "approved", warnings: [WARNING], resume_problem: "Built again." });
    expect(await screen.findByRole("checkbox", { name: "These sentences are right" })).not.toBeChecked();
    expect(screen.getByRole("button", { name: "I checked it: approve" })).toBeDisabled();
  });

  it("does not repeat the problem of a résumé that is about to be replaced", async () => {
    const user = userEvent.setup();
    showDraft({ ...withResume, resume_id: 10, resume_problem: "It no longer fits your facts." });
    expect(await screen.findByText("It no longer fits your facts.")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Résumé"), "8");
    expect(screen.queryByText("It no longer fits your facts.")).not.toBeInTheDocument();
    expect(screen.getByText("The PDF is attached to the email file.")).toBeInTheDocument();
  });

  it("keeps an email that was downloaded before the new build ready to be marked as sent", async () => {
    showDraft({ ...withResume, status: "exported", resume_problem: "Built again." });
    expect(await screen.findByRole("button", { name: "I sent it" })).toBeEnabled();
  });

  it("cannot be marked as sent while something typed is not saved", async () => {
    const sent = vi.spyOn(api, "markSent");
    const user = userEvent.setup();
    showDraft({ ...withResume, status: "exported" });
    const step = within((await screen.findByText("Mark as sent")).closest("li")!);
    const button = step.getByRole("button", { name: "I sent it" });
    const note = "Save or undo your changes first.";
    expect(button).toBeEnabled();
    expect(step.queryByText(note)).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("Text"), " More.");
    expect(button).toBeDisabled();
    expect(step.getByText(note)).toBeInTheDocument();
    await user.click(button);
    expect(sent).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Undo" }));
    expect(button).toBeEnabled();
    expect(step.queryByText(note)).not.toBeInTheDocument();
  });

  it("shows the refusal when the chosen résumé was changed since", async () => {
    const refusal =
      "Résumé version 3 changed after it was attached. Build it again, or choose another or none.";
    vi.spyOn(api, "exportDraft").mockRejectedValue(new ApiError(409, refusal, refusal));
    const user = userEvent.setup();
    showDraft({ ...withResume, resume_id: 10, status: "approved" });
    await user.click(await screen.findByRole("button", { name: "Show the final text" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(refusal);
    expect(screen.queryByLabelText("Final text")).not.toBeInTheDocument();
    expect(screen.queryByText("Add this PDF yourself")).not.toBeInTheDocument();
  });

  it("asks for a new review when the export was refused because the résumé was built again", async () => {
    const problem =
      "Résumé version 2 was built again after you approved this email. Review the email again.";
    vi.spyOn(api, "exportDraft").mockRejectedValue(new ApiError(409, problem, problem));
    const user = userEvent.setup();
    const approved: Draft = { ...withResume, status: "approved" };
    showDraft(approved);
    const button = await screen.findByRole("button", { name: "Show the final text" });
    // A new build does not change the draft, so its version is the same.
    vi.mocked(api.draft).mockResolvedValue({ ...approved, resume_problem: problem });
    await user.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent(problem);
    expect(await screen.findByText("Needs review")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "I checked it: approve" })).toBeEnabled();
    expect(button).toBeDisabled();
  });

  it("keeps typed text and offers the new choices when saving was refused", async () => {
    const refusal = "Choose a built résumé of this prospect.";
    vi.spyOn(api, "updateDraft").mockRejectedValue(new ApiError(409, refusal, refusal));
    const user = userEvent.setup();
    showDraft(withResume);
    const text = await screen.findByLabelText("Text");
    await user.type(text, " More.");
    await user.selectOptions(screen.getByLabelText("Résumé"), "8");
    vi.mocked(api.draft).mockResolvedValue({ ...withResume, resume_choices: [choices[0]] });
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(refusal);
    expect(text).toHaveValue(`${withResume.body} More.`);
    expect(screen.getByRole("button", { name: "Save changes" })).toBeEnabled();
  });

  it("says nothing about the attachment when the draft cannot be changed any more", async () => {
    showDraft({ ...withResume, resume_id: 10, status: "exported", sent_at: "2026-12-24T12:00:00Z" });
    expect(await screen.findByLabelText("Résumé")).toBeDisabled();
    expect(screen.queryByText(/attached to the email file/)).not.toBeInTheDocument();
  });

  it("describes a contact form and an application page alike", async () => {
    showDraft({ ...pageDraft, recipient: `${SITE}/contact` });
    expect(await screen.findByRole("link", { name: /the page/ })).toHaveAttribute("href", `${SITE}/contact`);
    expect(screen.queryByText(/application page/)).not.toBeInTheDocument();
  });

  it("has no reminder when no résumé is chosen", async () => {
    vi.spyOn(api, "exportDraft").mockResolvedValue({
      recipient: draft.recipient, subject: draft.subject, text: "The text", is_email: true,
    });
    const user = userEvent.setup();
    showDraft({ ...withResume, resume_id: null, status: "approved" });
    await user.click(await screen.findByRole("button", { name: "Show the final text" }));
    expect(await screen.findByLabelText("Final text")).toBeInTheDocument();
    expect(screen.queryByText("Add this PDF yourself")).not.toBeInTheDocument();
  });

  it("offers the PDF next to the text for an application page", async () => {
    vi.spyOn(api, "exportDraft").mockResolvedValue({
      recipient: PAGE, subject: draft.subject, text: "The text", is_email: false,
    });
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("x", { headers: { "Content-Disposition": 'attachment; filename="resume.pdf"' } }),
    );
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const user = userEvent.setup();
    showDraft({ ...pageDraft, pdf_to_add: { id: 8, version: 2, language: "en" } });
    await user.click(await screen.findByRole("button", { name: "Show the final text" }));
    expect(await screen.findByText("Add this PDF yourself")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Download résumé version 2 (PDF)" }));
    expect(fetchMock).toHaveBeenCalledWith("/api/resumes/8/resume.pdf", expect.anything());
  });

  it("says in one sentence that there is no PDF for an application page", async () => {
    vi.spyOn(api, "exportDraft").mockResolvedValue({
      recipient: PAGE, subject: draft.subject, text: "The text", is_email: false,
    });
    const user = userEvent.setup();
    showDraft(pageDraft);
    await user.click(await screen.findByRole("button", { name: "Show the final text" }));
    expect(await screen.findByText(/No résumé PDF is ready .* so there is no file to add\./)).toBeInTheDocument();
    expect(screen.queryByText("Add this PDF yourself")).not.toBeInTheDocument();
  });

  it("changes nothing for the application page of an advertised job", async () => {
    vi.spyOn(api, "exportDraft").mockResolvedValue({
      recipient: PAGE, subject: draft.subject, text: "The text", is_email: false,
    });
    const user = userEvent.setup();
    showDraft({ ...pageDraft, prospect_kind: "job" });
    await user.click(await screen.findByRole("button", { name: "Show the final text" }));
    expect(await screen.findByLabelText("Final text")).toBeInTheDocument();
    expect(screen.queryByText("Add this PDF yourself")).not.toBeInTheDocument();
  });
});

function NextDraft() {
  return <Link to="/drafts/6">next draft</Link>;
}

// --- résumé page ----------------------------------------------------------------------------

describe("Résumé page for direct applications", () => {
  const LESS = "This résumé is less specific, because the site says little about their work.";
  const show = (data: Resume) => {
    vi.spyOn(api, "resume").mockResolvedValue(data);
    vi.spyOn(api, "facts").mockResolvedValue([]);
    renderAt("/resumes/8", "/resumes/:id", <ResumePage />);
  };

  it.each(["startup", "professor"] as const)("lists what a %s works on", async (kind) => {
    show({ ...resume, kind });
    expect(await screen.findByText("What they work on")).toBeInTheDocument();
    expect(screen.queryByText("Requirements")).not.toBeInTheDocument();
    expect(screen.getByText("Our ordering API runs on FastAPI.")).toBeInTheDocument();
    expect(screen.queryByText(LESS)).not.toBeInTheDocument();
  });

  it("says when the site gives fewer than 3 topics", async () => {
    show({ ...resume, requirements: resume.requirements.slice(0, 2) });
    expect(await screen.findByText(LESS)).toBeInTheDocument();
  });

  it("never asks whether a job is still open", async () => {
    show({
      ...resume,
      snapshot: { method: "stored", fetched_at: "2026-12-22T10:00:00Z", needs_confirmation: true },
    });
    expect(await screen.findByText("What they work on")).toBeInTheDocument();
    expect(screen.queryByText(/still open/)).not.toBeInTheDocument();
  });

  it("keeps the requirements of a posting", async () => {
    show({ ...resume, kind: "job", requirements: [{ kind: "required", text: "Python" }] });
    expect(await screen.findByText("Requirements")).toBeInTheDocument();
    expect(screen.queryByText("What they work on")).not.toBeInTheDocument();
    expect(screen.queryByText(LESS)).not.toBeInTheDocument();
  });
});

// --- research groups ------------------------------------------------------------------------

describe("Organization of a prospect", () => {
  const organization: NonNullable<ProspectDetail["organization"]> = {
    id: 4,
    name: "Data Systems Group",
    parent_name: "Example University",
    org_type: "research_group",
    country: "DE",
    domain: null,
    website_url: "https://cs.example.edu/data-systems-group",
    description: null,
    registry_source: null,
    registry_id: null,
    registry_status: null,
    is_demo: false,
    evidence: [],
  };
  const WEBSITE_TOOLS = ["Read contact pages", "Ask Hunter"];
  const TOOLS = [...WEBSITE_TOOLS, "Search register"];
  const NOTE = "Registers list the university, not the group.";

  it("names the university of a group and offers its register, but no website tools", async () => {
    showProspect({ ...professor, organization });
    expect(
      await screen.findByText("research group at Example University · DE"),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /data-systems-group/ })).toBeInTheDocument();
    for (const name of WEBSITE_TOOLS) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
    expect(screen.queryByLabelText("Official website")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Search register" })).toBeInTheDocument();
    expect(screen.getByLabelText("Official register")).toBeInTheDocument();
    expect(screen.getByLabelText("Search for (optional)")).toHaveAttribute(
      "placeholder",
      "Example University",
    );
    expect(screen.getByText(NOTE)).toBeInTheDocument();
    expect(screen.getByText(/Each action below runs only when you click it/)).toBeInTheDocument();
  });

  it("searches and links the register through the group", async () => {
    const search = vi.spyOn(api, "registrySearch").mockResolvedValue({
      note: null,
      candidates: [
        {
          source: "openalex",
          registry_id: "I100",
          name: "Example University",
          summary: "Education, Germany",
          page_url: "https://registry.example.org/I100",
          name_matches: true,
        },
      ],
    } as Awaited<ReturnType<typeof api.registrySearch>>);
    const link = vi.spyOn(api, "registryLink").mockResolvedValue({
      created: 0,
      upgraded: 0,
      unchanged: 0,
      messages: ["Education, Germany"],
      skipped: [],
      suggestions: {},
    } as Awaited<ReturnType<typeof api.registryLink>>);
    const user = userEvent.setup();
    showProspect({ ...professor, organization });
    await user.click(await screen.findByRole("button", { name: "Search register" }));
    expect(search).toHaveBeenCalledWith(4, "openalex", "");
    await user.click(await screen.findByRole("button", { name: "This is the one" }));
    expect(link).toHaveBeenCalledWith(4, "openalex", "I100");
    expect((await screen.findByText("Education, Germany")).closest("[role=status]")).toBeInTheDocument();
  });

  it("shows the record a group has from its university and a refusal", async () => {
    const refusal = "This source is turned off in Settings.";
    vi.spyOn(api, "registrySearch").mockRejectedValue(new ApiError(409, refusal, refusal));
    const user = userEvent.setup();
    showProspect({
      ...professor,
      organization: { ...organization, registry_source: "openalex", registry_id: "I100" },
    });
    expect(await screen.findByText(/Linked to openalex record I100/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Search register" }));
    expect(await screen.findByText(refusal)).toBeInTheDocument();
  });

  it("offers no tools for a demo group", async () => {
    showProspect({ ...professor, organization: { ...organization, is_demo: true } });
    expect(await screen.findByText(/research group at Example University/)).toBeInTheDocument();
    for (const name of TOOLS) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
    expect(screen.queryByText(NOTE)).not.toBeInTheDocument();
  });

  it("shows an organization without a university as before", async () => {
    showProspect(
      detail({
        organization: { ...organization, org_type: "company", parent_name: null },
      }),
    );
    expect(await screen.findByText("company · DE")).toBeInTheDocument();
    for (const name of TOOLS) expect(screen.getByRole("button", { name })).toBeInTheDocument();
    expect(screen.getByLabelText("Official website")).toBeInTheDocument();
    expect(screen.getByLabelText("Search for (optional)")).toHaveAttribute(
      "placeholder",
      "Data Systems Group",
    );
    expect(screen.queryByText(NOTE)).not.toBeInTheDocument();
  });
});

// --- settings -------------------------------------------------------------------------------

describe("Waiting period", () => {
  const LABEL = "Days between messages to the same startup or research group";
  const rules: OutreachRules = {
    reviewed: "2026-12-21",
    client_cooldown_days: 60,
    direct_cooldown_days: 90,
    outcomes: { allowed: "Allowed", consent: "Needs consent", review: "Decide yourself", unknown: "Unknown" },
    requirements: {} as OutreachRules["requirements"],
    rules: [],
  };

  beforeEach(() => {
    vi.spyOn(api, "outreachRules").mockResolvedValue(rules);
    vi.spyOn(api, "options").mockRejectedValue(new Error("not needed"));
    vi.spyOn(api, "suppression").mockResolvedValue([]);
  });

  const open = async () => {
    render(
      <MemoryRouter>
        <OutreachSettingsCard />
      </MemoryRouter>,
    );
    const input = await screen.findByLabelText(LABEL);
    await waitFor(() => expect(input).toHaveValue(90));
    const save = within(input.parentElement!).getByRole("button", { name: "Save" });
    return { input, save };
  };

  it("is saved without touching the one for clients", async () => {
    const put = vi
      .spyOn(api, "setCooldowns")
      .mockResolvedValue({ ...rules, direct_cooldown_days: 0 });
    const user = userEvent.setup();
    const { input, save } = await open();
    expect(save).toBeDisabled();
    expect(screen.getByText(/After you mark a message to one of them as sent/)).toBeInTheDocument();
    await user.clear(input);
    await user.type(input, "0");
    await user.click(save);
    expect(put).toHaveBeenCalledWith({ client_cooldown_days: 60, direct_cooldown_days: 0 });
    expect(await screen.findByText(/^Saved\./)).toBeInTheDocument();
    expect(input).toHaveValue(0);
  });

  it("waits for one save before the next, so that no value is lost", async () => {
    let finish = (_rules: OutreachRules) => {};
    const put = vi
      .spyOn(api, "setCooldowns")
      .mockImplementationOnce(() => new Promise((resolve) => (finish = resolve)))
      .mockResolvedValue({ ...rules, client_cooldown_days: 30, direct_cooldown_days: 10 });
    const user = userEvent.setup();
    const { input, save } = await open();
    const client = screen.getByLabelText("Days between client messages to the same organization");
    const saveClient = within(client.parentElement!).getByRole("button", { name: "Save" });
    await user.clear(input);
    await user.type(input, "10");
    await user.clear(client);
    await user.type(client, "30");
    await user.click(save);
    expect(save).toBeDisabled();
    expect(saveClient).toBeDisabled();
    finish({ ...rules, direct_cooldown_days: 10 });
    await waitFor(() => expect(saveClient).toBeEnabled());
    await user.click(saveClient);
    expect(put).toHaveBeenLastCalledWith({ client_cooldown_days: 30, direct_cooldown_days: 10 });
  });

  it.each(["3651", "-1", "1.5"])("does not accept %s days", async (days) => {
    const user = userEvent.setup();
    const { input, save } = await open();
    await user.clear(input);
    await user.type(input, days);
    expect(save).toBeDisabled();
  });
});

// --- labels ---------------------------------------------------------------------------------

describe("Startups and professors in lists", () => {
  // A type that a later version adds must not break the pages of this one.
  const unknown = "company_visit" as ProspectKind;
  const kinds: ProspectKind[] = ["startup", "professor", unknown];

  it("names them in the prospect list and its filter", async () => {
    vi.spyOn(api, "campaigns").mockResolvedValue([]);
    vi.spyOn(api, "prospectFilters").mockResolvedValue({ countries: [], sources: [] });
    const list = vi.spyOn(api, "prospects").mockResolvedValue({
      items: kinds.map((kind, i) => ({ ...row, id: i + 1, kind })),
      total: 3,
    });
    const user = userEvent.setup();
    render(<MemoryRouter><ProspectsPage /></MemoryRouter>);
    expect(await screen.findByText("Startup")).toBeInTheDocument();
    expect(screen.getByText("Professor")).toBeInTheDocument();
    expect(screen.getByText("company visit")).toBeInTheDocument();
    const filter = screen.getByLabelText("Type");
    expect(within(filter).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "All", "Jobs", "Clients", "Research", "Startups", "Professors",
    ]);
    await user.selectOptions(filter, "Professors");
    await waitFor(() =>
      expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ kind: "professor" })),
    );
  });

  it("names them for campaigns", async () => {
    vi.spyOn(api, "options").mockRejectedValue(new Error("not needed"));
    vi.spyOn(api, "scoringCriteria").mockResolvedValue([]);
    vi.spyOn(api, "campaigns").mockResolvedValue(kinds.map((kind, i) => campaign(i + 1, { kind })));
    const user = userEvent.setup();
    render(<MemoryRouter><CampaignsPage /></MemoryRouter>);
    expect(await screen.findByText("Startups")).toBeInTheDocument();
    expect(screen.getByText("Professors")).toBeInTheDocument();
    expect(screen.getByText("company visit")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "New campaign" }));
    expect(within(screen.getByLabelText("Prospects")).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "Jobs", "Clients", "Research", "Startups", "Professors", "Mixed",
    ]);
  });

  it.each([
    ["Startups", "startup"],
    ["Professors", "professor"],
  ])("creates a campaign for %s like any other", async (label, kind) => {
    vi.spyOn(api, "options").mockResolvedValue({
      countries: [{ code: "DE", name: "Germany" }],
      claude_modes: ["manual"],
      work_authorization: [],
      qualification_kinds: [],
    });
    vi.spyOn(api, "scoringCriteria").mockResolvedValue([]);
    vi.spyOn(api, "campaigns").mockResolvedValue([]);
    const create = vi.spyOn(api, "createCampaign").mockResolvedValue(campaign(1));
    const user = userEvent.setup();
    render(<MemoryRouter><CampaignsPage /></MemoryRouter>);
    await user.click(await screen.findByRole("button", { name: "New campaign" }));
    await user.type(screen.getByLabelText("Name"), "Autumn search");
    await user.selectOptions(screen.getByLabelText("Prospects"), label);
    await user.type(screen.getByLabelText("Daily target"), "7");
    await user.type(screen.getByLabelText("Keywords"), "payments{Enter}");
    await user.click(screen.getByRole("button", { name: "Create campaign" }));
    expect(create).toHaveBeenCalledWith(
      expect.objectContaining({ name: "Autumn search", kind, daily_target: 7, keywords: ["payments"] }),
    );
  });

  it("names them in the tracker", async () => {
    vi.spyOn(api, "campaigns").mockResolvedValue([]);
    vi.spyOn(api, "tracker").mockResolvedValue(
      kinds.map((kind, i): TrackerRow => ({
        prospect_id: i + 1, kind, title: `Entry ${i + 1}`, organization_name: "Acme Example",
        campaign_id: 1, campaign_name: "Autumn search", status: "applied", eligibility_status: "eligible",
        follow_up_at: null, overdue: false, sent_at: null, last_activity: null, is_demo: false,
      })),
    );
    render(<MemoryRouter><TrackerPage /></MemoryRouter>);
    expect(await screen.findByText("Acme Example · Startup · Autumn search")).toBeInTheDocument();
    expect(screen.getByText("Acme Example · Professor · Autumn search")).toBeInTheDocument();
    expect(screen.getByText("Acme Example · company visit · Autumn search")).toBeInTheDocument();
  });

  it("opens a prospect of an unknown type", async () => {
    showProspect(detail({ kind: unknown, signal: null }));
    expect(await screen.findByText("company visit")).toBeInTheDocument();
    expect(screen.getByText("Opportunity")).toBeInTheDocument();
  });
});

// --- the search form ------------------------------------------------------------------------

function campaign(id: number, extra: Partial<Campaign> = {}): Campaign {
  return {
    id,
    name: `Search ${id}`,
    kind: "startup",
    status: "active",
    daily_target: 0,
    target_countries: [],
    keywords: [],
    scoring_weights: { fit: 35, relevance: 25, evidence: 15, location: 15, freshness: 10 },
    uses_default_weights: true,
    is_demo: false,
    created_at: "2026-12-20T10:00:00Z",
    prospect_count: 1,
    new_today: 0,
    average_score: null,
    by_status: {},
    run_count: 0,
    last_run_at: null,
    ...extra,
  };
}

const run: ResearchRun = {
  id: 7,
  agent: "startup_hunter",
  mode: "manual",
  status: "exported",
  campaign_id: 1,
  campaign_name: "Startups",
  task_id: "a".repeat(32),
  task_file: null,
  result_file: null,
  position: "Junior full-time job",
  fields: [],
  requested_count: 5,
  imported_count: 0,
  duplicate_count: 0,
  rejected_count: 0,
  error_message: null,
  is_demo: false,
  created_at: "2026-12-24T10:00:00Z",
  started_at: null,
  finished_at: null,
  import_report: null,
  draft_id: null,
  resume_id: null,
};

describe("Search for startups", () => {
  const agent = (id: string, title: string, kind: ProspectKind, extra: Partial<AgentInfo> = {}): AgentInfo => ({
    id,
    title,
    description: `About ${title}.`,
    kind,
    runs_research: true,
    positions: [],
    fields: [],
    max_count: 100,
    default_campaign_id: null,
    default_count: 5,
    campaign_counts: {},
    ...extra,
  });
  const agents = [
    agent("job_hunter", "Job Hunter", "job"),
    agent("startup_hunter", "Startup Hunter", "startup", {
      positions: [
        { id: "junior_job", label: "Junior full-time job" },
        { id: "internship", label: "Internship or graduate job" },
      ],
      max_count: 10,
    }),
    agent("company_researcher", "Company Researcher", "client"),
  ];
  const profile = {
    id: 1,
    claude_mode: "claude_code",
    target_countries: ["DE"],
    target_roles: ["Backend Engineer"],
    daily_targets: { job: 15, client: 10, research: 5, startup: 5, professor: 5 },
  } as unknown as Profile;
  const settings = {
    watch_results: false,
    watch_interval_seconds: 10,
    claude_timeout_minutes: 15,
    claude_max_turns: 40,
    claude_max_runs_per_day: 5,
  };

  /** The form with Startup Hunter chosen. */
  async function open({
    campaigns = [] as Campaign[],
    changes = {} as Partial<Profile>,
    list = agents,
    limits = Promise.resolve(settings),
  } = {}) {
    vi.spyOn(api, "agents").mockResolvedValue(list);
    vi.spyOn(api, "campaigns").mockResolvedValue(campaigns);
    vi.spyOn(api, "runs").mockResolvedValue([]);
    vi.spyOn(api, "researchSettings").mockReturnValue(limits);
    const create = vi.spyOn(api, "createRun").mockResolvedValue(run);
    const user = userEvent.setup();
    renderAt("/research", "/research", <ResearchPage profile={{ ...profile, ...changes }} />);
    await screen.findByRole("option", { name: "Startup Hunter" });
    await user.selectOptions(screen.getByLabelText("Agent"), "Startup Hunter");
    return { create, user };
  }
  const createButton = () => screen.getByRole("button", { name: "Create research task" });
  const count = () => screen.getByLabelText("Number of items (optional)");

  it("offers Startup Hunter and Professor Hunter", async () => {
    const professors = agent("professor_hunter", "Professor Hunter", "professor", {
      fields: ["Fintech"],
    });
    await open({ list: [...agents, professors] });
    const options = within(screen.getByLabelText("Agent")).getAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual([
      "Job Hunter", "Startup Hunter", "Company Researcher", "Professor Hunter",
    ]);
  });

  it("requires a position and sends it", async () => {
    const { create, user } = await open();
    const position = screen.getByLabelText("Position");
    expect(position).toBeRequired();
    expect(position).toHaveValue("");
    expect(within(position).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "Choose a position", "Junior full-time job", "Internship or graduate job",
    ]);
    expect(createButton()).toBeDisabled();
    await user.selectOptions(position, "Internship or graduate job");
    await user.click(createButton());
    expect(create).toHaveBeenCalledWith({
      agent: "startup_hunter", mode: "claude_code", count: undefined, keywords: [],
      organizations: [], campaign_id: undefined, position: "internship",
    });
    expect(await screen.findByText("another page")).toBeInTheDocument();
  });

  it("forgets the position when the agent changes and never sends it to another", async () => {
    const { create, user } = await open();
    await user.selectOptions(screen.getByLabelText("Position"), "Junior full-time job");
    await user.selectOptions(screen.getByLabelText("Agent"), "Job Hunter");
    expect(screen.queryByLabelText("Position")).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Agent"), "Startup Hunter");
    expect(screen.getByLabelText("Position")).toHaveValue("");
    await user.selectOptions(screen.getByLabelText("Agent"), "Job Hunter");
    await user.click(createButton());
    expect(create).toHaveBeenCalledTimes(1);
    expect(create.mock.calls[0][0].agent).toBe("job_hunter");
    expect(create.mock.calls[0][0].position).toBeUndefined();
  });

  it("shows the Claude runs of a full round next to the daily limit", async () => {
    const { user } = await open();
    const note = (runs: number) =>
      `A full round needs about ${runs} Claude runs: 1 search, then 1 email and 1 résumé per startup. Your daily limit is 5. ` +
      "It counts only Claude Code runs that ProspectAI starts, not Cowork or manual chat.";
    expect(await screen.findByText(note(11))).toBeInTheDocument();
    await user.type(count(), "3");
    expect(screen.getByText(note(7))).toBeInTheDocument();
    // A round can mix the modes, so what the limit counts is said in all of them.
    for (const mode of ["Manual chat (copy and paste)", "Cowork (exchange folder)", "Claude Code (local CLI)"]) {
      await user.selectOptions(screen.getByLabelText("Run with"), mode);
      expect(screen.getByText(note(7))).toBeInTheDocument();
    }
    await user.selectOptions(screen.getByLabelText("Agent"), "Job Hunter");
    expect(screen.queryByText(/A full round needs/)).not.toBeInTheDocument();
  });

  it("leaves out the limit when it cannot be read", async () => {
    await open({ limits: Promise.reject(new Error("not available")) });
    expect(screen.getByText(/about 11 Claude runs/)).toBeInTheDocument();
    expect(screen.queryByText(/daily limit/)).not.toBeInTheDocument();
  });

  it.each([3, 10])("shows the default count that the backend names: %i", async (expected) => {
    const list = agents.map((a) => ({ ...a, default_count: expected }));
    await open({ list, campaigns: [campaign(4, { daily_target: 7 })] });
    expect(count()).toHaveAttribute("placeholder", String(expected));
    expect(screen.getByText(new RegExp(`about ${1 + 2 * expected} Claude runs`))).toBeInTheDocument();
  });

  it("uses the chosen campaign", async () => {
    const own = campaign(2, { name: "Berlin", daily_target: 50, target_countries: ["FR"], keywords: ["payments"] });
    const list = agents.map((a) => ({ ...a, default_count: 3, campaign_counts: { 1: 3, 2: 9 } }));
    const { create, user } = await open({ list, campaigns: [campaign(1, { daily_target: 3 }), own] });
    expect(count()).toHaveAttribute("placeholder", "3");
    await user.selectOptions(screen.getByLabelText("Campaign"), "Berlin");
    expect(count()).toHaveAttribute("placeholder", "9");
    expect(screen.getByText(/about 19 Claude runs/)).toBeInTheDocument();
    expect(screen.getByText(/Countries: FR \(from the campaign\)\. Keywords: payments/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Position"), "Junior full-time job");
    await user.click(createButton());
    expect(create).toHaveBeenCalledWith(expect.objectContaining({ campaign_id: 2, count: undefined }));
  });

  it("names the countries and keywords of the campaign it will go to", async () => {
    const campaigns = [
      campaign(1, { target_countries: ["FR"] }),
      campaign(2, { target_countries: ["NL"], keywords: ["robotics"], status: "paused" }),
    ];
    const list = agents.map((a) => ({ ...a, default_campaign_id: 2 }));
    await open({ list, campaigns });
    expect(screen.getByText(/Countries: NL \(from the campaign\)\. Keywords: robotics/)).toBeInTheDocument();
  });

  it("names the countries of the profile when the campaign is yet to be made", async () => {
    await open({ campaigns: [campaign(1, { target_countries: ["FR"], status: "archived" })] });
    expect(screen.getByText("Countries: DE (from your profile).")).toBeInTheDocument();
  });

  it.each(["11", "0", "2.5"])("does not accept %s startups", async (value) => {
    const { user } = await open();
    await user.selectOptions(screen.getByLabelText("Position"), "Junior full-time job");
    expect(count()).toHaveAttribute("max", "10");
    await user.type(count(), value);
    expect(screen.getByText("Enter a whole number from 1 to 10.")).toBeInTheDocument();
    expect(count()).toBeInvalid();
    expect(createButton()).toBeDisabled();
    expect(screen.queryByText(/A full round needs/)).not.toBeInTheDocument();
  });

  it("asks for a target role first and links to Profile", async () => {
    const { user } = await open({ changes: { target_roles: [] } });
    const hint = screen.getByText(/Startup Hunter needs at least one target role/);
    expect(within(hint).getByRole("link", { name: "Add one in Profile" })).toHaveAttribute("href", "/profile");
    await user.selectOptions(screen.getByLabelText("Position"), "Junior full-time job");
    expect(createButton()).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Agent"), "Job Hunter");
    expect(screen.queryByText(/needs at least one target role/)).not.toBeInTheDocument();
    expect(createButton()).toBeEnabled();
  });

  it("shows the refusal of the backend", async () => {
    const { create, user } = await open();
    create.mockRejectedValue(new ApiError(422, "Add at least one target role in Profile first."));
    await user.selectOptions(screen.getByLabelText("Position"), "Junior full-time job");
    await user.click(createButton());
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Add at least one target role in Profile first.",
    );
  });

  it("says what the task contains", async () => {
    const { user } = await open();
    const names = /For startups it also contains the names of those you already have/;
    expect(screen.getByText(names)).toBeInTheDocument();
    expect(screen.getByText(/Never your name, contact details, location or work authorization/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Agent"), "Job Hunter");
    expect(screen.queryByText(names)).not.toBeInTheDocument();
  });

  describe("for professors", () => {
    const FIELDS = [
      "AI and machine learning",
      "Software engineering",
      "Data and databases",
      "Security, cloud and networks",
      "Health tech",
      "Quantum computing",
      "Fintech",
    ];
    const professors = agent("professor_hunter", "Professor Hunter", "professor", {
      positions: [{ id: "doctorate", label: "Doctorate" }],
      fields: FIELDS,
      max_count: 10,
    });
    const OWN = "Fields of your own (optional)";
    const SUBJECT = "The email template names the first one you chose in its subject:";

    async function openProfessors(changes: Partial<Profile> = {}) {
      const form = await open({ list: [...agents, professors], changes });
      await form.user.selectOptions(screen.getByLabelText("Agent"), "Professor Hunter");
      await form.user.selectOptions(screen.getByLabelText("Position"), "doctorate");
      return form;
    }
    const box = (name: string) => screen.getByRole("checkbox", { name });
    const own = () => screen.getByRole("textbox", { name: OWN });
    const ownList = () =>
      within(screen.getByRole("list", { name: `${OWN} list` }))
        .getAllByRole("listitem")
        .map((item) => item.textContent);

    it("offers the fields of the backend as checkboxes and requires one", async () => {
      const { user } = await openProfessors();
      const group = within(screen.getByRole("group", { name: "Research fields" }));
      expect(group.getAllByRole("checkbox")).toHaveLength(FIELDS.length);
      for (const name of FIELDS) expect(group.getByRole("checkbox", { name })).not.toBeChecked();
      expect(createButton()).toBeDisabled();
      expect(screen.getByRole("group", { name: "Research fields" })).toHaveAccessibleDescription(
        "Choose at least one.",
      );
      expect(screen.queryByText(SUBJECT, { exact: false })).not.toBeInTheDocument();

      await user.click(box("Health tech"));
      expect(createButton()).toBeEnabled();
      expect(screen.queryByText("Choose at least one.")).not.toBeInTheDocument();
      await user.click(box("Health tech"));
      expect(createButton()).toBeDisabled();

      await user.type(own(), "Robotics{Enter}");
      expect(createButton()).toBeEnabled();
    });

    it("keeps the order of choosing and names the first one for the template", async () => {
      const { create, user } = await openProfessors();
      await user.click(box("Fintech"));
      await user.type(own(), "Robotics{Enter}");
      await user.click(box("Health tech"));
      expect(screen.getByText(`${SUBJECT} Fintech.`)).toBeInTheDocument();
      expect(ownList()).toEqual(["Robotics"]);
      await user.click(box("Fintech"));
      expect(screen.getByText(`${SUBJECT} Robotics.`)).toBeInTheDocument();
      await user.click(box("Fintech"));
      await user.click(createButton());
      expect(create).toHaveBeenCalledWith({
        agent: "professor_hunter", mode: "claude_code", count: undefined, keywords: [],
        organizations: [], campaign_id: undefined, position: "doctorate",
        fields: ["Robotics", "Health tech", "Fintech"],
      });
    });

    it("ticks an offered field that is typed, in any case", async () => {
      const { user } = await openProfessors();
      await user.type(own(), "fintech{Enter}");
      expect(box("Fintech")).toBeChecked();
      expect(own()).toHaveValue("");
      expect(screen.queryByRole("list", { name: `${OWN} list` })).not.toBeInTheDocument();
      expect(screen.getByText(`${SUBJECT} Fintech.`)).toBeInTheDocument();
      await user.type(own(), "FINTECH{Enter}");
      expect(box("Fintech")).toBeChecked();
    });

    it("stops at 5 fields of your own, but still ticks an offered one", async () => {
      const { create, user } = await openProfessors();
      create.mockRejectedValue(new Error("stays on the form"));
      expect(own()).toHaveAttribute("maxlength", "60");
      for (const n of [1, 2, 3, 4]) await user.type(own(), `Topic ${n}{Enter}`);
      expect(screen.queryByText("At most 5.")).not.toBeInTheDocument();
      expect(own()).not.toHaveAccessibleDescription();
      await user.type(own(), "Topic 5{Enter}");
      expect(screen.getByText("At most 5.")).toBeInTheDocument();
      expect(own()).toHaveAccessibleDescription("At most 5.");

      await user.type(own(), "Topic 6{Enter}");
      await user.click(screen.getAllByRole("button", { name: "Add" })[0]);
      expect(ownList()).toHaveLength(5);
      expect(own()).toHaveValue("Topic 6");

      await user.clear(own());
      await user.type(own(), "quantum  Computing{Enter}");
      expect(box("Quantum computing")).toBeChecked();
      expect(own()).toHaveValue("");
      await user.click(createButton());
      expect(create.mock.calls[0][0].fields).toEqual([
        "Topic 1", "Topic 2", "Topic 3", "Topic 4", "Topic 5", "Quantum computing",
      ]);

      await user.click(screen.getByRole("button", { name: "Remove Topic 1" }));
      expect(screen.queryByText("At most 5.")).not.toBeInTheDocument();
      expect(box("Quantum computing")).toBeChecked();
    });

    it("announces that there is no place for another field", async () => {
      const { user } = await openProfessors();
      const announced = () => screen.getAllByRole("status").map((region) => region.textContent);
      expect(announced()).not.toContain("At most 5.");
      // The region is there before its text: only then is the change read out.
      const regions = screen.getAllByRole("status");
      for (const n of [1, 2, 3, 4, 5]) await user.type(own(), `Topic ${n}{Enter}`);
      expect(announced()).toContain("At most 5.");
      expect(regions).toContain(screen.getByText("At most 5."));
    });

    it("counts a field once, however it is written", async () => {
      const { create, user } = await openProfessors();
      create.mockRejectedValue(new Error("stays on the form"));
      await user.type(own(), "Compiler   design{Enter}");
      await user.type(own(), "compiler design{Enter}");
      await user.type(own(), "  COMPILER  Design {Enter}");
      expect(ownList()).toEqual(["Compiler design"]);
      expect(own()).toHaveValue("");
      await user.click(createButton());
      expect(create.mock.calls[0][0].fields).toEqual(["Compiler design"]);
    });

    it("adds a typed field when the run is created", async () => {
      const { create, user } = await openProfessors();
      create.mockRejectedValue(new Error("stays on the form"));
      await user.type(own(), "Compiler  design");
      expect(createButton()).toBeEnabled();
      expect(screen.queryByText("Choose at least one.")).not.toBeInTheDocument();
      await user.click(createButton());
      expect(create.mock.calls[0][0].fields).toEqual(["Compiler design"]);
      // Now it stands in the list, so that a second try looks the same.
      expect(await screen.findByText("stays on the form")).toBeInTheDocument();
      expect(ownList()).toEqual(["Compiler design"]);
      expect(own()).toHaveValue("");

      await user.type(own(), "fintech");
      await user.click(createButton());
      expect(create.mock.calls[1][0].fields).toEqual(["Compiler design", "Fintech"]);
      expect(box("Fintech")).toBeChecked();
    });

    it("says that a sixth field cannot be added instead of dropping it", async () => {
      const { create, user } = await openProfessors();
      for (const n of [1, 2, 3, 4, 5]) await user.type(own(), `Topic ${n}{Enter}`);
      await user.type(own(), "Topic 6");
      await user.click(createButton());
      expect(await screen.findByRole("alert")).toHaveTextContent(
        "“Topic 6” was not added: at most 5 fields of your own. Remove one, or clear the text.",
      );
      expect(create).not.toHaveBeenCalled();
      expect(own()).toHaveValue("Topic 6");
      // One of the five again, or an offered one, needs no place.
      await user.clear(own());
      await user.type(own(), "topic 5");
      await user.click(createButton());
      expect(create.mock.calls[0][0].fields).toHaveLength(5);
    });

    it("does not add what was typed for another agent", async () => {
      const { create, user } = await openProfessors();
      await user.type(own(), "Robotics");
      await user.selectOptions(screen.getByLabelText("Agent"), "Job Hunter");
      await user.selectOptions(screen.getByLabelText("Agent"), "Professor Hunter");
      expect(own()).toHaveValue("");
      await user.selectOptions(screen.getByLabelText("Agent"), "Job Hunter");
      await user.click(createButton());
      expect(create.mock.calls[0][0]).not.toHaveProperty("fields");
    });

    it("forgets position and fields when the agent changes and sends none to another", async () => {
      const { create, user } = await openProfessors();
      create.mockRejectedValue(new Error("stays on the form"));
      await user.click(box("Fintech"));
      await user.type(own(), "Robotics{Enter}");
      await user.selectOptions(screen.getByLabelText("Agent"), "Job Hunter");
      expect(screen.queryByRole("group", { name: "Research fields" })).not.toBeInTheDocument();
      expect(screen.queryByText(SUBJECT, { exact: false })).not.toBeInTheDocument();
      await user.click(createButton());
      expect(create.mock.calls[0][0]).not.toHaveProperty("fields");

      await user.selectOptions(screen.getByLabelText("Agent"), "Professor Hunter");
      expect(screen.getByLabelText("Position")).toHaveValue("");
      expect(box("Fintech")).not.toBeChecked();
      expect(screen.queryByRole("list", { name: `${OWN} list` })).not.toBeInTheDocument();
    });

    it("needs no target role and counts the runs per professor", async () => {
      const { user } = await openProfessors({ target_roles: [] });
      await user.click(box("Fintech"));
      expect(createButton()).toBeEnabled();
      expect(screen.queryByText(/needs at least one target role/)).not.toBeInTheDocument();
      expect(screen.getByText(/1 email and 1 résumé per professor\./)).toBeInTheDocument();
    });

    it("says that the task names the groups you already have", async () => {
      const { user } = await openProfessors();
      const names =
        /For professors it also contains the names of the groups you already have, so that Claude skips them\./;
      expect(screen.getByText(names)).toBeInTheDocument();
      expect(screen.queryByText(/For startups it also contains/)).not.toBeInTheDocument();
      await user.selectOptions(screen.getByLabelText("Agent"), "Job Hunter");
      expect(screen.queryByText(names)).not.toBeInTheDocument();
    });
  });

  it("shows the position, the reasons and the warnings on the page of the run", async () => {
    vi.spyOn(api, "runPrompt").mockRejectedValue(new Error("not needed"));
    vi.spyOn(api, "claudeCli").mockRejectedValue(new Error("not needed"));
    const warning = "Kim Example was left out: pages on linkedin.com are not accepted as a source.";
    vi.spyOn(api, "run").mockResolvedValue({
      ...run,
      status: "imported",
      imported_count: 1,
      rejected_count: 1,
      import_report: [
        { index: 0, title: "Acme Example raises a seed round", outcome: "imported", reason: null, prospect_id: 3, warnings: [warning] },
        { index: 1, title: "Beta Example launches", outcome: "rejected", reason: "The growth sign has no date.", prospect_id: null, warnings: [] },
      ],
    });
    renderAt("/research/7", "/research/:id", <ResearchRunPage />);
    expect(await screen.findByText(/up to 5 items · position: Junior full-time job/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Acme Example raises a seed round" })).toHaveAttribute("href", "/prospects/3");
    expect(screen.getByText(`Note: ${warning}`)).toBeInTheDocument();
    expect(screen.getByText("The growth sign has no date.")).toBeInTheDocument();
  });

  it("shows the research fields beside the position", async () => {
    vi.spyOn(api, "runPrompt").mockRejectedValue(new Error("not needed"));
    vi.spyOn(api, "claudeCli").mockRejectedValue(new Error("not needed"));
    vi.spyOn(api, "run").mockResolvedValue({
      ...run, agent: "professor_hunter", position: "Doctorate", fields: ["Robotics", "Health tech"],
    });
    renderAt("/research/7", "/research/:id", <ResearchRunPage />);
    expect(
      await screen.findByText(/position: Doctorate · fields: Robotics, Health tech · created/),
    ).toBeInTheDocument();
  });

  it("shows no position for a run that has none", async () => {
    vi.spyOn(api, "runPrompt").mockRejectedValue(new Error("not needed"));
    vi.spyOn(api, "claudeCli").mockRejectedValue(new Error("not needed"));
    vi.spyOn(api, "run").mockResolvedValue({ ...run, agent: "job_hunter", position: null });
    renderAt("/research/7", "/research/:id", <ResearchRunPage />);
    expect(await screen.findByText(/up to 5 items · created/)).toBeInTheDocument();
  });
});

// --- dashboard and daily targets ------------------------------------------------------------

describe("Counts and targets", () => {
  it("shows both on the dashboard and names the next phase", async () => {
    vi.spyOn(api, "analytics").mockRejectedValue(new Error("not needed"));
    vi.spyOn(api, "summary").mockResolvedValue({
      today: { job: 1, client: 2, research: 3, startup: 4, professor: 6 },
      total: { job: 10, client: 20, research: 30, startup: 41, professor: 52 },
      demo_prospects: 0,
      runs_waiting: 0,
      claude_code_running: null,
    });
    const profile = {
      display_name: "Alex Example",
      claude_mode: "manual",
      target_countries: [],
      skills: [],
      target_roles: [],
      daily_targets: { job: 15, client: 10, research: 5, startup: 7, professor: 8 },
    } as unknown as Profile;
    render(<MemoryRouter><Dashboard profile={profile} /></MemoryRouter>);
    expect(await screen.findByText("41 in total")).toBeInTheDocument();
    expect(screen.getByText("52 in total")).toBeInTheDocument();
    expect(screen.getByText("Startups found today").nextElementSibling).toHaveTextContent("4 / 7");
    expect(screen.getByText("Professors found today").nextElementSibling).toHaveTextContent("6 / 8");
    expect(screen.getByText("Phase 8")).toBeInTheDocument();
    expect(screen.queryByText("Phase 6")).not.toBeInTheDocument();
  });

  it("lets the user set both targets", async () => {
    const change = vi.fn();
    const user = userEvent.setup();
    const targets = { job: 15, client: 10, research: 5, startup: 5, professor: 5 };
    render(<DailyStep draft={{ daily_targets: targets }} onChange={change} />);
    expect(screen.getByLabelText("Startups")).toHaveValue(5);
    expect(screen.getByText(/Total: 40 per day/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Professors"), "0");
    expect(change).toHaveBeenCalledWith({ daily_targets: { ...targets, professor: 50 } });
  });
});
