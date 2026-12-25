import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { OutreachPanel } from "@/components/outreach";
import { OutreachSettingsCard } from "@/components/OutreachSettingsCard";
import {
  api,
  type Analytics,
  type Draft,
  type Eligibility,
  type OutreachRules,
  type SuppressionEntry,
} from "@/lib/api";
import { AnalyticsPage } from "@/pages/Analytics";
import { DraftPage } from "@/pages/Drafts";
import { TrackerPage } from "@/pages/Tracker";

const eligibility: Eligibility = {
  prospect_id: 3,
  purpose: "client",
  status: "eligible",
  reasons: ["1 of 2 contact channels can be used."],
  checked_at: "2026-12-21T10:00:00Z",
  channels: [
    {
      channel_id: 11,
      contact_id: null,
      do_not_contact: false,
      do_not_contact_reason: null,
      contact_name: null,
      contact_role: null,
      channel_type: "published_organizational_email",
      rank: 5,
      rank_label: "General address",
      value: "contact@fournil.example.com",
      source_url: "https://fournil.example.com/contact",
      status: "eligible",
      form: "email",
      reasons: [],
      requirements: ["identify_sender", "opt_out"],
      open_draft_id: null,
      is_demo: false,
    },
    {
      channel_id: 12,
      contact_id: 7,
      do_not_contact: false,
      do_not_contact_reason: null,
      contact_name: "Sam Sample",
      contact_role: "CTO",
      channel_type: "published_professional_email",
      rank: 1,
      rank_label: "Head of engineering",
      value: "sam.sample@fournil.example.com",
      source_url: "https://fournil.example.com/team",
      status: "ineligible",
      form: "email",
      reasons: ["France: unsolicited client email to a person's work address needs prior consent."],
      requirements: [],
      open_draft_id: null,
      is_demo: false,
    },
  ],
  suggested_channel_id: 11,
  greets: null,
  people: [],
  open_message: null,
};

const draft: Draft = {
  id: 5,
  prospect_id: 3,
  prospect_kind: "client",
  prospect_title: "Ordering API rebuild",
  organization_name: "Fournil Example SAS",
  campaign_id: 1,
  campaign_name: "Clients",
  contact_channel_id: 11,
  research_run_id: null,
  origin: "claude",
  purpose: "client",
  recipient: "contact@fournil.example.com",
  recipient_name: null,
  subject: "API development for Fournil Example SAS",
  body: "Hello,\n\nI build ordering APIs.\n\nKind regards,",
  closing: "Alex Example\n\nIf you would rather not hear from me again, just reply “no”.",
  resume_id: null,
  resume_choices: [],
  resume_problem: null,
  pdf_to_add: null,
  status: "draft",
  language: "en",
  evidence_ids: [1],
  requirements: ["identify_sender", "opt_out"],
  warnings: [],
  created_at: "2026-12-21T09:00:00Z",
  updated_at: "2026-12-21T09:00:00Z",
  approved_at: null,
  exported_at: null,
  sent_at: null,
  is_demo: false,
};

function renderAt(path: string, route: string, element: React.ReactNode) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path={route} element={element} />
        <Route path="/drafts/:id" element={<p>Draft page</p>} />
        <Route path="/research/:id" element={<p>Run page</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("Outreach panel", () => {
  it("offers drafts only for allowed channels and explains the others", async () => {
    vi.spyOn(api, "eligibility").mockResolvedValue(eligibility);
    const create = vi.spyOn(api, "createDraft").mockResolvedValue({ ...draft, id: 9 });
    const user = userEvent.setup();
    renderAt(
      "/prospects/3",
      "/prospects/:id",
      <OutreachPanel prospectId={3} organizationId={2} claudeMode="manual" onChanged={() => {}} />,
    );
    expect(await screen.findByText(/needs prior consent/)).toBeInTheDocument();
    expect(screen.getByText(/The draft will include: Your name, A way to refuse/)).toBeInTheDocument();
    // One allowed channel: one pair of draft buttons.
    expect(screen.getAllByRole("button", { name: "Write a draft" })).toHaveLength(1);
    expect(screen.getByText("No draft")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Write a draft" }));
    expect(create).toHaveBeenCalledWith(3, 11);
    expect(await screen.findByText("Draft page")).toBeInTheDocument();
  });

  it("starts a Claude draft run in the user's mode", async () => {
    vi.spyOn(api, "eligibility").mockResolvedValue(eligibility);
    const run = vi.spyOn(api, "createClaudeDraft").mockResolvedValue({ run_id: 21 });
    const user = userEvent.setup();
    renderAt(
      "/prospects/3",
      "/prospects/:id",
      <OutreachPanel prospectId={3} organizationId={2} claudeMode="cowork" onChanged={() => {}} />,
    );
    await user.click(await screen.findByRole("button", { name: "Ask Claude to write it" }));
    expect(run).toHaveBeenCalledWith(3, 11, "cowork");
    expect(await screen.findByText("Run page")).toBeInTheDocument();
  });
});

describe("Draft page", () => {
  it("walks through review, copy and marking as sent", async () => {
    let current: Draft = { ...draft };
    vi.spyOn(api, "draft").mockImplementation(async () => current);
    vi.spyOn(api, "approveDraft").mockImplementation(async () => (current = { ...current, status: "approved" }));
    vi.spyOn(api, "exportDraft").mockImplementation(async () => {
      current = { ...current, status: "exported" };
      return {
        recipient: current.recipient,
        subject: current.subject,
        text: `${current.body}\n${current.closing}\n`,
        is_email: true,
      };
    });
    const sent = vi
      .spyOn(api, "markSent")
      .mockImplementation(async () => (current = { ...current, sent_at: "2026-12-21T11:00:00Z" }));
    const user = userEvent.setup();
    renderAt("/drafts/5", "/drafts/:id", <DraftPage />);

    expect(await screen.findByText(/Written by Claude: check every sentence/)).toBeInTheDocument();
    expect(screen.getByText(/just reply “no”/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "I sent it" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Show the final text" })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "I checked it: approve" }));
    await user.click(await screen.findByRole("button", { name: "Show the final text" }));
    expect(await screen.findByLabelText("Final text")).toHaveValue(
      `${draft.body}\n${draft.closing}\n`,
    );
    await user.click(screen.getByRole("button", { name: "I sent it" }));
    expect(sent).toHaveBeenCalledWith(5, undefined);
    expect(await screen.findByText(/You marked this as sent/)).toBeInTheDocument();
    expect(screen.getByLabelText("Text")).toHaveAttribute("readonly");
  });

  it("requires saving edits before approval", async () => {
    vi.spyOn(api, "draft").mockResolvedValue(draft);
    const update = vi.spyOn(api, "updateDraft").mockResolvedValue({ ...draft, body: "Hello again" });
    const user = userEvent.setup();
    renderAt("/drafts/5", "/drafts/:id", <DraftPage />);
    const body = await screen.findByLabelText("Text");
    await user.clear(body);
    await user.type(body, "Hello again");
    expect(screen.getByRole("button", { name: "I checked it: approve" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(update).toHaveBeenCalledWith(5, {
      updated_at: draft.updated_at,
      subject: draft.subject,
      body: "Hello again",
    });
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "I checked it: approve" })).toBeEnabled(),
    );
  });
});

describe("Outreach settings", () => {
  const rules: OutreachRules = {
    reviewed: "2026-12-21",
    client_cooldown_days: 90,
    direct_cooldown_days: 90,
    outcomes: { allowed: "Allowed", consent: "Needs consent", review: "Decide yourself", unknown: "Unknown" },
    requirements: {
      identify_sender: "Say who you are",
      opt_out: "Opt-out",
      postal_address: "Postal address",
      address_source: "Address source",
      ad_notice: "Ad notice",
    },
    rules: [
      {
        country: "FR",
        country_name: "France",
        default: {
          organizational: "allowed",
          named: "allowed",
          requirements: ["identify_sender", "opt_out", "address_source"],
          company_register: null,
          note: "",
        },
        sources: ["https://www.cnil.fr/"],
        override: null,
        effective: {
          organizational: "allowed",
          named: "allowed",
          requirements: ["identify_sender", "opt_out", "address_source"],
          company_register: null,
          note: "",
        },
      },
    ],
  };

  it("shows the sources, says it is not legal advice and saves a changed rule", async () => {
    vi.spyOn(api, "outreachRules").mockResolvedValue(rules);
    vi.spyOn(api, "options").mockResolvedValue({
      countries: [{ code: "FR", name: "France" }],
      claude_modes: [],
      work_authorization: [],
      qualification_kinds: [],
    });
    vi.spyOn(api, "suppression").mockResolvedValue([]);
    const save = vi.spyOn(api, "setRule").mockResolvedValue(rules);
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <OutreachSettingsCard />
      </MemoryRouter>,
    );
    expect(await screen.findByText(/They are not legal advice/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Source 1/ })).toHaveAttribute("href", "https://www.cnil.fr/");
    await user.click(screen.getByRole("button", { name: "Change" }));
    await user.selectOptions(screen.getByLabelText(/A person's published work address/), "consent");
    await user.click(screen.getByRole("button", { name: "Save rule" }));
    expect(save).toHaveBeenCalledWith("FR", expect.objectContaining({ named: "consent", organizational: "allowed" }));
  });

  it("says that an address on the do-not-contact list can cover others too", async () => {
    const COVERS =
      /An address of a person also covers others there who can be the same person, for example with another spelling\./;
    vi.spyOn(api, "outreachRules").mockResolvedValue(rules);
    vi.spyOn(api, "options").mockRejectedValue(new Error("not needed"));
    vi.spyOn(api, "suppression").mockResolvedValue([]);
    const add = vi.spyOn(api, "addSuppression").mockResolvedValue({} as SuppressionEntry);
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <OutreachSettingsCard />
      </MemoryRouter>,
    );
    expect(await screen.findByText(COVERS)).toHaveTextContent(/^Addresses, domains and organizations/);
    await user.type(screen.getByLabelText("Email address"), "sam.sample@example.com");
    await user.click(screen.getByRole("button", { name: "Add" }));
    expect(add).toHaveBeenCalledWith({ kind: "email", value: "sam.sample@example.com", reason: null });
    expect(await screen.findByText(/^Added\./)).toHaveTextContent(COVERS);
    // A domain is about no person.
    await user.selectOptions(screen.getByLabelText("Type"), "domain");
    await user.type(screen.getByLabelText("Domain"), "example.org");
    await user.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(screen.getByText(/^Added\./)).not.toHaveTextContent(COVERS));
  });
});

describe("Tracker and analytics", () => {
  it("lists tracked prospects with due reminders", async () => {
    vi.spyOn(api, "campaigns").mockResolvedValue([]);
    vi.spyOn(api, "tracker").mockResolvedValue([
      {
        prospect_id: 3,
        kind: "job",
        title: "Backend Engineer",
        organization_name: "Acme Example GmbH",
        campaign_id: 1,
        campaign_name: "Jobs",
        status: "applied",
        eligibility_status: "eligible",
        follow_up_at: "2026-12-20T12:00:00Z",
        overdue: true,
        sent_at: "2026-12-10T12:00:00Z",
        last_activity: {
          kind: "application_submitted",
          label: "Application sent",
          description: "Portal",
          occurred_at: "2026-12-10T12:00:00Z",
        },
        is_demo: false,
      },
    ]);
    render(
      <MemoryRouter>
        <TrackerPage />
      </MemoryRouter>,
    );
    expect(await screen.findByRole("link", { name: "Backend Engineer" })).toHaveAttribute("href", "/prospects/3");
    expect(screen.getByText(/1 follow-up reminder is due/)).toBeInTheDocument();
    expect(screen.getByText(/^Due /)).toBeInTheDocument();
  });

  it("shows the funnel with step-to-step rates", async () => {
    const funnel = { found: 10, shortlisted: 6, reached: 4, replied: 2, interviewed: 1, offers: 0 };
    const data: Analytics = {
      total: funnel,
      by_campaign: [{ ...funnel, name: "Jobs", campaign_id: 1 }],
      by_source: [{ ...funnel, name: "greenhouse" }],
      by_status: { New: 4, Applied: 4 },
      drafts: { created: 5, sent: 4 },
      weekly: [{ week_start: "2026-12-14", sent: 3, replies: 1 }],
      follow_ups_due: 0,
      notes: ["Stages come from what you recorded."],
    };
    vi.spyOn(api, "analytics").mockResolvedValue(data);
    render(
      <MemoryRouter>
        <AnalyticsPage />
      </MemoryRouter>,
    );
    expect(await screen.findByRole("list", { name: "Funnel" })).toBeInTheDocument();
    expect(screen.getByTitle("Got a reply: 2 (50% of the step before)")).toBeInTheDocument();
    expect(screen.getByText("50% reply rate")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Jobs" })).toHaveAttribute("href", "/prospects?campaign=1");
  });
});
