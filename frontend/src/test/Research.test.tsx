import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api, type Profile, type ResearchRun } from "@/lib/api";
import { ResearchPage } from "@/pages/Research";
import { ResearchRunPage } from "@/pages/ResearchRunPage";

const profile = {
  id: 1,
  claude_mode: "manual",
  target_countries: ["DE", "NL"],
  target_roles: ["Backend Engineer"],
  daily_targets: { job: 15, client: 10, research: 5, startup: 5, professor: 5 },
} as unknown as Profile;

const baseRun: ResearchRun = {
  id: 7,
  agent: "job_hunter",
  mode: "manual",
  status: "exported",
  campaign_id: 1,
  campaign_name: "Jobs",
  task_id: "a".repeat(32),
  task_file: `tasks/${"a".repeat(32)}.json`,
  result_file: null,
  position: null,
  fields: [],
  requested_count: 15,
  imported_count: 0,
  duplicate_count: 0,
  rejected_count: 0,
  error_message: null,
  is_demo: false,
  created_at: "2026-12-15T10:00:00Z",
  started_at: null,
  finished_at: null,
  import_report: null,
  draft_id: null,
  resume_id: null,
};

/** What every agent has that does not look for startups or professors. */
const plain = { positions: [], fields: [], max_count: 100, default_campaign_id: null, campaign_counts: {} };

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(api, "campaigns").mockResolvedValue([]);
  vi.spyOn(api, "agents").mockResolvedValue([
    { id: "job_hunter", title: "Job Hunter", description: "Finds jobs.", kind: "job", runs_research: true, ...plain, default_count: 12 },
    { id: "company_researcher", title: "Company Researcher", description: "Named orgs.", kind: "client", runs_research: true, ...plain, default_count: null },
    { id: "email_writer", title: "Email Writer", description: "Drafts.", kind: null, runs_research: false, ...plain, default_count: null },
  ]);
  vi.spyOn(api, "runs").mockResolvedValue([baseRun]);
  vi.spyOn(api, "researchSettings").mockRejectedValue(new Error("not needed"));
  vi.spyOn(api, "claudeCli").mockResolvedValue({
    installed: false, version: null, logged_in: null, auth_method: null,
    subscription_type: null, api_key_in_environment: false, note: "not found",
  });
});

describe("Research page", () => {
  it("lists research agents only and creates a run", async () => {
    const create = vi.spyOn(api, "createRun").mockResolvedValue(baseRun);
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/research"]}>
        <Routes>
          <Route path="/research" element={<ResearchPage profile={profile} />} />
          <Route path="/research/:id" element={<p>run page</p>} />
        </Routes>
      </MemoryRouter>,
    );
    const agent = await screen.findByLabelText("Agent");
    await waitFor(() => expect(agent.querySelectorAll("option")).toHaveLength(2));
    expect(screen.getByText("Waiting for results")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Create research task" }));
    expect(create).toHaveBeenCalledWith(
      expect.objectContaining({ agent: "job_hunter", mode: "manual", keywords: [] }),
    );
    expect(await screen.findByText("run page")).toBeInTheDocument();
  });

  it("requires organizations for the Company Researcher", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <ResearchPage profile={profile} />
      </MemoryRouter>,
    );
    const agent = await screen.findByLabelText("Agent");
    await waitFor(() => expect(agent.querySelectorAll("option")).toHaveLength(2));
    // What the backend says it uses when the field stays empty.
    const count = screen.getByLabelText("Number of items (optional)");
    expect(count).toHaveAttribute("placeholder", "12");
    expect(count).toHaveAttribute("max", "100");
    await user.selectOptions(agent, "company_researcher");
    expect(screen.getByRole("button", { name: "Create research task" })).toBeDisabled();
    expect(count).toHaveAttribute("placeholder", "one per organization");
    await user.type(screen.getByLabelText("Organizations to research"), "Acme Example{Enter}");
    expect(count).toHaveAttribute("placeholder", "1");
  });
});

describe("Research run page", () => {
  it("imports a pasted result and shows the report", async () => {
    vi.spyOn(api, "run").mockResolvedValue(baseRun);
    vi.spyOn(api, "runPrompt").mockResolvedValue({
      prompt: "# ProspectAI research task: Job Hunter",
      task_file: baseRun.task_file!,
      result_file: `results/${baseRun.task_id}.json`,
      exchange_root: "/tmp/exchange",
      cowork_instruction: "Read COWORK.md",
    });
    const imported: ResearchRun = {
      ...baseRun,
      status: "imported",
      imported_count: 1,
      rejected_count: 1,
      import_report: [
        { index: 0, title: "Backend Engineer", outcome: "imported", reason: null, prospect_id: 3, warnings: [] },
        { index: 1, title: "Guessed contact", outcome: "rejected", reason: "Personal mailbox providers are not collected.", prospect_id: null, warnings: [] },
      ],
    };
    const importResult = vi.spyOn(api, "importResult").mockResolvedValue({ run: imported, notes: null });
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/research/7"]}>
        <Routes>
          <Route path="/research/:id" element={<ResearchRunPage />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(await screen.findByLabelText("Research prompt")).toHaveValue(
      "# ProspectAI research task: Job Hunter",
    );
    const importButton = screen.getByRole("button", { name: "Import" });
    expect(importButton).toBeDisabled();
    await user.click(screen.getByLabelText("Result JSON"));
    await user.paste('{"format": "prospectai.research_result.v1"}');
    await user.click(importButton);

    expect(importResult).toHaveBeenCalledWith(7, '{"format": "prospectai.research_result.v1"}');
    expect(await screen.findByText("Import report")).toBeInTheDocument();
    expect(screen.getByText("Personal mailbox providers are not collected.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Backend Engineer" })).toHaveAttribute("href", "/prospects/3");
  });
});
