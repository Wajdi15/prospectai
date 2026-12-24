import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api, queryString, type Campaign, type Profile, type ProspectDetail, type ProspectRow } from "@/lib/api";
import { CampaignsPage } from "@/pages/Campaigns";
import { EvidencePage } from "@/pages/Evidence";
import { ProfilePage } from "@/pages/Profile";
import { ProspectDetailPage } from "@/pages/ProspectDetail";
import { ProspectsPage } from "@/pages/Prospects";

const CRITERIA = [
  { key: "fit", label: "Professional and technical fit", default_weight: 35 },
  { key: "relevance", label: "Opportunity relevance", default_weight: 25 },
  { key: "evidence", label: "Quality of source evidence", default_weight: 15 },
  { key: "location", label: "Location and eligibility fit", default_weight: 15 },
  { key: "freshness", label: "Freshness", default_weight: 10 },
] as const;

const campaign: Campaign = {
  id: 5, name: "Berlin backend", kind: "job", status: "active", daily_target: 3,
  target_countries: ["DE"], keywords: ["Payments"],
  scoring_weights: { fit: 35, relevance: 25, evidence: 15, location: 15, freshness: 10 },
  uses_default_weights: true, is_demo: false, created_at: "2026-12-15T10:00:00Z",
  prospect_count: 4, new_today: 1, average_score: 71.5, by_status: { new: 3, shortlisted: 1 },
  run_count: 2, last_run_at: "2026-12-15T10:00:00Z",
};

const row: ProspectRow = {
  id: 3, kind: "job", status: "new", title: "Backend Engineer", organization_name: "Northwind Example GmbH",
  country: "DE", remote_policy: "hybrid", url: "https://careers.northwind.example.com/jobs/1",
  source_name: "claude_manual", evidence_count: 1, contact_count: 1, score_total: 82,
  eligibility_status: "unknown", campaign_id: 5, campaign_name: "Berlin backend", research_run_id: 1,
  posted_at: null, deadline_at: null, is_demo: false, created_at: "2026-12-15T10:00:00Z",
};

beforeEach(() => {
  vi.spyOn(api, "options").mockResolvedValue({
    countries: [{ code: "DE", name: "Germany" }, { code: "NL", name: "Netherlands" }],
    claude_modes: ["manual", "cowork", "claude_code"],
    work_authorization: ["unknown", "citizen"],
    qualification_kinds: ["education"],
  });
  vi.spyOn(api, "scoringCriteria").mockResolvedValue([...CRITERIA]);
  vi.spyOn(api, "campaigns").mockResolvedValue([campaign]);
});

describe("queryString", () => {
  it("repeats array keys and leaves out empty values", () => {
    expect(queryString({ status: ["new", "shortlisted"], kind: "", q: undefined, min_score: 0 })).toBe(
      "?status=new&status=shortlisted&min_score=0",
    );
    expect(queryString({})).toBe("");
  });
});

describe("Campaigns", () => {
  it("shows statistics and only accepts weights that add up to 100", async () => {
    const create = vi.spyOn(api, "createCampaign").mockResolvedValue(campaign);
    const user = userEvent.setup();
    render(<MemoryRouter><CampaignsPage /></MemoryRouter>);
    expect(await screen.findByText("Berlin backend")).toBeInTheDocument();
    expect(screen.getByText("71.5")).toBeInTheDocument();
    expect(screen.getByText("Shortlisted: 1")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "New campaign" }));
    await user.type(screen.getByLabelText("Name"), "Amsterdam data");
    await user.click(screen.getByLabelText("Use custom weights for this campaign"));
    const fit = screen.getByLabelText("Professional and technical fit");
    await user.clear(fit);
    await user.type(fit, "50");
    expect(screen.getByText(/must add up to 100/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create campaign" })).toBeDisabled();
    const relevance = screen.getByLabelText("Opportunity relevance");
    await user.clear(relevance);
    await user.type(relevance, "10");
    await user.click(screen.getByRole("button", { name: "Create campaign" }));
    expect(create).toHaveBeenCalledWith(
      expect.objectContaining({
        name: "Amsterdam data",
        scoring_weights: { fit: 50, relevance: 10, evidence: 15, location: 15, freshness: 10 },
      }),
    );
  });

  it("archives instead of deleting a campaign with prospects", async () => {
    const update = vi.spyOn(api, "updateCampaign").mockResolvedValue({ ...campaign, status: "archived" });
    const user = userEvent.setup();
    render(<MemoryRouter><CampaignsPage /></MemoryRouter>);
    await screen.findByText("Berlin backend");
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Archive" }));
    expect(update).toHaveBeenCalledWith(5, { status: "archived" });
  });
});

describe("Prospect list", () => {
  it("filters by the campaign in the address and hides closed prospects by default", async () => {
    const list = vi.spyOn(api, "prospects").mockResolvedValue({ items: [row], total: 1 });
    vi.spyOn(api, "prospectFilters").mockResolvedValue({ countries: ["DE"], sources: ["claude_manual"] });
    render(
      <MemoryRouter initialEntries={["/prospects?campaign=5"]}>
        <ProspectsPage />
      </MemoryRouter>,
    );
    expect(await screen.findByText("Backend Engineer")).toBeInTheDocument();
    const query = list.mock.calls.at(-1)?.[0];
    expect(query?.campaign_id).toBe(5);
    expect(query?.status).not.toContain("archived");
    expect(query?.status).not.toContain("rejected");
    expect(screen.getByTitle("Score out of 100")).toHaveTextContent("82");
  });

  it("changes the status of selected prospects and exports with the same filters", async () => {
    vi.spyOn(api, "prospects").mockResolvedValue({ items: [row], total: 1 });
    vi.spyOn(api, "prospectFilters").mockResolvedValue({ countries: [], sources: [] });
    const bulk = vi.spyOn(api, "bulkStatus").mockResolvedValue({ updated: 1 });
    const exportSpy = vi.spyOn(api, "exportProspects").mockResolvedValue("prospectai-prospects.csv");
    const user = userEvent.setup();
    render(<MemoryRouter><ProspectsPage /></MemoryRouter>);
    await user.click(await screen.findByLabelText("Select Backend Engineer"));
    await user.selectOptions(screen.getByLabelText("New status for the selected prospects"), "shortlisted");
    await user.click(screen.getByRole("button", { name: "Set status" }));
    expect(bulk).toHaveBeenCalledWith([3], "shortlisted");
    expect(await screen.findByText("1 prospect set to Shortlisted.")).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Type"), "job");
    await user.click(screen.getByRole("button", { name: "Export CSV" }));
    expect(exportSpy).toHaveBeenCalledWith("csv", expect.objectContaining({ kind: "job" }));
  });
});

describe("Prospect detail", () => {
  const detail: ProspectDetail = {
    ...row, eligibility_reasons: [], follow_up_at: null,
    summary: null, location_text: null, requirements_text: null, agent_notes: null,
    notes: null, first_seen_at: "2026-12-15T10:00:00Z", last_seen_at: null,
    score: {
      total: 82,
      weights: { fit: 35, relevance: 25, evidence: 15, location: 15, freshness: 10 },
      scored_at: "2026-12-15T10:00:00Z",
      criteria: [
        { key: "fit", label: "Professional and technical fit", weight: 35, fraction: 0.6, points: 21,
          reasons: ["Mentions 3 of your skills: Python, FastAPI, PostgreSQL."] },
        { key: "relevance", label: "Opportunity relevance", weight: 25, fraction: 1, points: 25, reasons: ["The title matches."] },
        { key: "evidence", label: "Quality of source evidence", weight: 15, fraction: 0.7, points: 11, reasons: ["Excerpt."] },
        { key: "location", label: "Location and eligibility fit", weight: 15, fraction: 1, points: 15, reasons: ["In Germany."] },
        { key: "freshness", label: "Freshness", weight: 10, fraction: 1, points: 10, reasons: ["Posted 3 days ago."] },
      ],
    },
    activities: [
      {
        id: 1,
        kind: "status_change",
        description: "New → Reviewing",
        occurred_at: "2026-12-15T11:00:00Z",
        resume_id: null,
        resume_version: null,
      },
    ],
    organization: null, evidence: [], contacts: [], channels: [],
    signal: null, position: null, fields: [], application_policy: null, application_policy_quote: null,
    application_policy_url: null,
  };

  it("explains every point and records status changes and notes", async () => {
    vi.spyOn(api, "prospect").mockResolvedValue(detail);
    const update = vi.spyOn(api, "updateProspect").mockResolvedValue({ ...detail, status: "shortlisted" });
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/prospects/3"]}>
        <Routes>
          <Route path="/prospects/:id" element={<ProspectDetailPage />} />
        </Routes>
      </MemoryRouter>,
    );
    const fit = await screen.findByRole("meter", { name: "Professional and technical fit: 21 of 35 points" });
    expect(fit).toBeInTheDocument();
    expect(screen.getByText(/Python, FastAPI, PostgreSQL/)).toBeInTheDocument();
    expect(screen.getByText(/New → Reviewing/)).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Status"), "shortlisted");
    expect(update).toHaveBeenCalledWith(3, { status: "shortlisted" });
    await user.type(screen.getByLabelText("Notes"), "Ask about the team");
    await user.click(screen.getByRole("button", { name: "Save notes" }));
    expect(update).toHaveBeenLastCalledWith(3, { notes: "Ask about the team" });
  });
});

describe("Evidence", () => {
  it("shows the evidence of one prospect when linked from it", async () => {
    const list = vi.spyOn(api, "evidence").mockResolvedValue({
      total: 1,
      items: [{
        id: 1, source_url: "https://careers.northwind.example.com/jobs/1", source_title: "Backend Engineer",
        source_type: "official_website", retrieved_at: "2026-12-15T10:00:00Z", excerpt: "We are hiring.",
        is_demo: false, research_run_id: 1,
        supports: { kind: "opportunity", label: "Backend Engineer", prospect_id: 3 },
      }],
    });
    render(
      <MemoryRouter initialEntries={["/evidence?prospect=3"]}>
        <EvidencePage />
      </MemoryRouter>,
    );
    expect(await screen.findByText("We are hiring.")).toBeInTheDocument();
    expect(list.mock.calls.at(-1)?.[0]).toMatchObject({ prospect_id: 3 });
    expect(screen.getByRole("link", { name: "Backend Engineer" })).toHaveAttribute("href", "/prospects/3");
  });
});

describe("Profile editing", () => {
  const profile: Profile = {
    id: 1, display_name: "Alex Example", headline: "Backend engineer", summary: null,
    current_country: "PT", target_countries: ["DE"], work_authorization: {},
    signature: null, postal_address: null,
    target_roles: ["Backend Engineer"], target_industries: [], services_offered: [],
    skills: ["Python"], qualifications: [], daily_targets: { job: 10, client: 5, research: 2, startup: 5, professor: 5 },
    claude_mode: "manual", cv: null, onboarding_completed: true, is_demo: false,
  };

  it("saves only the changed fields and says scores were recalculated", async () => {
    vi.spyOn(api, "cvSuggestions").mockResolvedValue([]);
    const update = vi.spyOn(api, "updateProfile").mockResolvedValue(profile);
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<MemoryRouter><ProfilePage profile={profile} onChange={onChange} /></MemoryRouter>);
    const save = screen.getByRole("button", { name: "Save changes" });
    expect(save).toBeDisabled();

    const roles = screen.getByLabelText("Target job roles");
    await user.type(roles, "Platform Engineer{Enter}");
    expect(screen.getByText("1 unsaved change")).toBeInTheDocument();
    await user.click(save);
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith({ target_roles: ["Backend Engineer", "Platform Engineer"] }),
    );
    expect(await screen.findByText("Saved. Every score was recalculated.")).toBeInTheDocument();
    expect(onChange).toHaveBeenCalled();
  });
});
