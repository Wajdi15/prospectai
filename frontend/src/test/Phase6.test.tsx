import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, type FactEntry, type FactStatement, type Resume } from "@/lib/api";
import { ResumeSettingsCard } from "@/components/ResumeSettingsCard";
import { FactsPage } from "@/pages/Facts";
import { ResumePage } from "@/pages/Resumes";
import { activityText, TrackingForm } from "@/components/outreach";
import { ProspectDetailPage } from "@/pages/ProspectDetail";

const statement: FactStatement = {
  id: 7,
  entry_id: 3,
  text: "Built a REST API with FastAPI.",
  technologies: ["FastAPI"],
  source: "github",
  source_ref: "https://github.com/alex-example/orders-api",
  source_excerpt: "A small REST API built with FastAPI.",
  status: "suggested",
  edited: false,
  sort_order: 0,
  is_demo: false,
};

const entry: FactEntry = {
  id: 3,
  kind: "project",
  title: "orders-api",
  organization: null,
  location: null,
  dates_text: null,
  url: "https://github.com/alex-example/orders-api",
  technologies: ["Python"],
  source: "github",
  source_ref: "https://github.com/alex-example/orders-api",
  status: "approved",
  edited: false,
  sort_order: 0,
  is_demo: false,
  statements: [statement],
};

const result = {
  entries_added: 1,
  statements_added: 2,
  skipped: 0,
  stopped_at_limit: false,
  reset_at: null,
};

function renderPage() {
  return render(
    <MemoryRouter>
      <FactsPage />
    </MemoryRouter>,
  );
}

const repo = (name: string, extra: object = {}) => ({
  name,
  description: null,
  url: `https://github.com/alex-example/${name}`,
  language: "Python",
  fork: false,
  archived: false,
  pushed_at: "2026-12-01T10:00:00Z",
  ...extra,
});

describe("Facts page", () => {
  it("imports GitHub repos you tick", async () => {
    vi.spyOn(api, "facts").mockResolvedValue([]);
    vi.spyOn(api, "listGithubRepos").mockResolvedValue({
      repos: [repo("orders-api"), repo("old-fork", { fork: true }), repo("legacy", { archived: true })],
      allowance: { remaining: 50, reset_at: null },
    });
    const run = vi.spyOn(api, "importGithub").mockResolvedValue(result);
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("tab", { name: "GitHub" }));
    await user.type(screen.getByLabelText("GitHub username"), "alex-example");
    await user.click(screen.getByRole("button", { name: "List repositories" }));

    expect(await screen.findByLabelText(/orders-api/)).toBeChecked();
    expect(screen.getByLabelText(/old-fork/)).not.toBeChecked();
    expect(screen.getByLabelText(/legacy/)).not.toBeChecked();
    expect(screen.getByText("fork")).toBeInTheDocument();
    expect(screen.getByText("archived")).toBeInTheDocument();

    await user.click(screen.getByLabelText(/legacy/));
    await user.click(screen.getByRole("button", { name: "Import selected" }));
    expect(run).toHaveBeenCalledWith("alex-example", ["orders-api", "legacy"]);
    expect(await screen.findByText("Added 1 facts and 2 statements; skipped 0.")).toBeInTheDocument();
  });

  it("approves a suggestion", async () => {
    const suggested: FactStatement = { ...statement };
    let current: FactEntry = { ...entry, statements: [suggested] };
    vi.spyOn(api, "facts").mockImplementation(async () => [current]);
    const decide = vi.spyOn(api, "setFactStatus").mockImplementation(async () => {
      current = { ...current, statements: [{ ...suggested, status: "approved" }] };
      return current.statements[0];
    });
    const user = userEvent.setup();
    renderPage();

    const suggestions = await screen.findByRole("region", { name: "Suggestions" });
    expect(within(suggestions).getByText("Built a REST API with FastAPI.")).toBeInTheDocument();
    expect(within(suggestions).getByText("A small REST API built with FastAPI.")).toBeInTheDocument();
    expect(within(suggestions).getByText("https://github.com/alex-example/orders-api")).toBeInTheDocument();

    await user.click(within(suggestions).getByRole("button", { name: "Approve" }));
    expect(decide).toHaveBeenCalledWith("statements", 7, "approved");
    const mine = await screen.findByRole("region", { name: "Your facts" });
    expect(await within(mine).findByText("Built a REST API with FastAPI.")).toBeInTheDocument();
    expect(within(suggestions).queryByText("Built a REST API with FastAPI.")).not.toBeInTheDocument();
  });

  it("shows the reset time when GitHub's allowance is used", async () => {
    vi.spyOn(api, "facts").mockResolvedValue([]);
    const detail = "GitHub's hourly allowance is used up. Try again after 2026-12-22T15:00:00+00:00.";
    vi.spyOn(api, "listGithubRepos").mockRejectedValue(new ApiError(429, detail, detail));
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("tab", { name: "GitHub" }));
    await user.type(screen.getByLabelText("GitHub username"), "alex-example");
    await user.click(screen.getByRole("button", { name: "List repositories" }));
    expect(await screen.findByText(/Try again after 2026-12-22T15:00:00\+00:00/)).toBeInTheDocument();
  });

  it("explains a GitHub import that stopped at the allowance", async () => {
    vi.spyOn(api, "facts").mockResolvedValue([]);
    vi.spyOn(api, "listGithubRepos").mockResolvedValue({
      repos: [repo("orders-api")],
      allowance: { remaining: 1, reset_at: null },
    });
    const reset = "2026-12-22T15:00:00Z";
    vi.spyOn(api, "importGithub").mockResolvedValue({
      ...result,
      skipped: 1,
      stopped_at_limit: true,
      reset_at: reset,
    });
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("tab", { name: "GitHub" }));
    await user.type(screen.getByLabelText("GitHub username"), "alex-example");
    await user.click(screen.getByRole("button", { name: "List repositories" }));
    await user.click(await screen.findByRole("button", { name: "Import selected" }));

    const alert = await screen.findByText(
      /GitHub's hourly allowance ran out; imported what was fetched\./,
    );
    expect(alert).toHaveTextContent("Added 1 facts and 2 statements; skipped 1.");
    expect(alert).toHaveTextContent(new Date(reset).toLocaleString());
  });

  it("marks demo facts", async () => {
    const demoStatement = { ...statement, id: 70, status: "approved" as const, is_demo: true };
    vi.spyOn(api, "facts").mockResolvedValue([
      { ...entry, id: 30, title: "Parcel Tracker", is_demo: true, statements: [demoStatement] },
    ]);
    renderPage();
    const mine = await screen.findByRole("region", { name: "Your facts" });
    expect(await within(mine).findByText("Demo (fictional)")).toBeInTheDocument();
  });

  it("edits, rejects and deletes approved facts", async () => {
    const kept = { ...statement, status: "approved" as const };
    vi.spyOn(api, "facts").mockResolvedValue([{ ...entry, status: "approved", statements: [kept] }]);
    const updateStatement = vi.spyOn(api, "updateStatement").mockResolvedValue(kept);
    const updateEntry = vi.spyOn(api, "updateEntry").mockResolvedValue(entry);
    const status = vi.spyOn(api, "setFactStatus").mockResolvedValue(kept);
    const remove = vi.spyOn(api, "deleteStatement").mockResolvedValue(undefined);
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const user = userEvent.setup();
    renderPage();
    const mine = within(await screen.findByRole("region", { name: "Your facts" }));

    await user.click(await mine.findByRole("button", { name: "Edit statement Built a REST API with FastAPI." }));
    const text = mine.getByLabelText("Statement");
    await user.clear(text);
    await user.type(text, "Built a REST API with FastAPI and Python.");
    await user.type(mine.getByLabelText("Technologies"), "Python{Enter}");
    await user.click(mine.getByRole("button", { name: "Save" }));
    expect(updateStatement).toHaveBeenCalledWith(7, "Built a REST API with FastAPI and Python.", [
      "FastAPI",
      "Python",
    ]);

    await user.click(mine.getByRole("button", { name: "Edit entry orders-api" }));
    await user.selectOptions(mine.getByLabelText("Kind"), "job");
    await user.click(mine.getByRole("button", { name: "Save" }));
    expect(updateEntry).toHaveBeenCalledWith(3, expect.objectContaining({ kind: "job", title: "orders-api" }));

    await user.click(mine.getByRole("button", { name: "Reject statement Built a REST API with FastAPI." }));
    expect(status).toHaveBeenCalledWith("statements", 7, "rejected");
    await user.click(mine.getByRole("button", { name: "Delete statement Built a REST API with FastAPI." }));
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining("Résumés that cite it"));
    expect(remove).toHaveBeenCalledWith(7);
  });

  it("shows rejected facts and restores them", async () => {
    const rejected = { ...statement, id: 5, text: "Wrote the docs.", status: "rejected" as const };
    vi.spyOn(api, "facts").mockResolvedValue([
      { ...entry, status: "approved", statements: [{ ...statement, status: "approved" }, rejected] },
      { ...entry, id: 6, title: "old-tool", status: "rejected", statements: [] },
    ]);
    const status = vi.spyOn(api, "setFactStatus").mockResolvedValue(rejected);
    const user = userEvent.setup();
    renderPage();

    expect(await screen.findByText("Built a REST API with FastAPI.")).toBeInTheDocument();
    expect(screen.queryByText("Wrote the docs.")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show rejected" }));
    const list = within(screen.getByRole("region", { name: "Rejected facts" }));
    expect(list.getByText("Wrote the docs.")).toBeInTheDocument();
    await user.click(list.getByRole("button", { name: "Restore old-tool" }));
    expect(status).toHaveBeenCalledWith("entries", 6, "approved");
    await user.click(list.getByRole("button", { name: "Restore Wrote the docs." }));
    expect(status).toHaveBeenCalledWith("statements", 5, "approved");
  });

  it("shows the missing-CV message", async () => {
    vi.spyOn(api, "facts").mockResolvedValue([]);
    vi.spyOn(api, "importCvFacts").mockRejectedValue(
      new ApiError(422, "Upload a CV first.", "Upload a CV first."),
    );
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Import from my CV" }));
    expect(await screen.findByText("Upload a CV first.")).toBeInTheDocument();
  });
});

describe("Résumé settings card", () => {
  const settings = {
    engine: "pdflatex" as const,
    engine_path: null,
    engine_found: false,
    page_limit: 1,
    section_titles: {
      en: { summary: "Summary", experience: "Experience", projects: "Projects", skills: "Skills", education: "Education" },
      fr: { summary: "Profil", experience: "Expérience", projects: "Projets", skills: "Compétences", education: "Formation" },
      de: { summary: "Profil", experience: "Berufserfahrung", projects: "Projekte", skills: "Kenntnisse", education: "Ausbildung" },
    },
  };
  const template = { files: ["cv.tex"], main: "cv.tex", uploaded_at: "2026-12-22T10:00:00Z" };

  it("shows problems with line numbers and copies the snippet", async () => {
    vi.spyOn(api, "resumeSettings").mockResolvedValue(settings);
    vi.spyOn(api, "resumeTemplate").mockResolvedValue(template);
    vi.spyOn(api, "resumeSnippet").mockResolvedValue({ snippet: "\\newcommand{\\paSection}[1]{#1}" });
    vi.spyOn(api, "checkResumeTemplate").mockResolvedValue({
      ok: false,
      blocks: ["summary"],
      problems: [
        { line: 12, message: "Block 'summary' is never ended." },
        { line: null, message: "No template uploaded." },
      ],
    });
    const user = userEvent.setup();
    const write = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue(undefined);
    render(<ResumeSettingsCard />);

    expect(await screen.findByText("cv.tex")).toBeInTheDocument();
    expect(await screen.findByText("No engine found — you can still download the .tex files.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByText("Line 12: Block 'summary' is never ended.")).toBeInTheDocument();
    expect(screen.getByText("No template uploaded.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Copy" }));
    expect(write).toHaveBeenCalledWith("\\newcommand{\\paSection}[1]{#1}");
  });

  it("saves the settings", async () => {
    vi.spyOn(api, "resumeSettings").mockResolvedValue({ ...settings, engine_found: true });
    vi.spyOn(api, "resumeTemplate").mockResolvedValue(null);
    vi.spyOn(api, "resumeSnippet").mockResolvedValue({ snippet: "x" });
    const save = vi.spyOn(api, "saveResumeSettings").mockResolvedValue(settings);
    const user = userEvent.setup();
    render(<ResumeSettingsCard />);

    expect(await screen.findByText("Engine found")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Page limit"), "2");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(save).toHaveBeenCalledWith(expect.objectContaining({ page_limit: 2, engine: "pdflatex" }));
  });
});

const approvedStatement: FactStatement = { ...statement, status: "approved" };
const approvedEntry: FactEntry = { ...entry, statements: [approvedStatement, { ...approvedStatement, id: 8, text: "Led a team of three." }] };

const baseResume: Resume = {
  id: 5,
  prospect_id: 2,
  kind: "job",
  title: "Backend Engineer",
  organization: "Example Labs",
  version: 1,
  language: "en",
  status: "draft",
  snapshot: { method: "page", fetched_at: "2026-12-22T10:00:00Z", needs_confirmation: false },
  requirements: [
    { kind: "must", text: "Python" },
    { kind: "must", text: "Kubernetes" },
  ],
  selection: { entry_ids: [3], statement_ids: [7, 8] },
  content: null,
  flags: [],
  review: null,
  writer_run_id: null,
  reviewer_run_id: null,
  pdf_pages: null,
  prepared_at: null,
  is_demo: false,
  outputs: { tex: false, pdf: false },
};

const written: Resume = {
  ...baseResume,
  content: {
    summary: null,
    entries: [{ entry_id: 3, bullets: [{ text: "Built a REST API with FastAPI.", statement_ids: [7], origin: "claude" }] }],
    skills: [],
    coverage: [
      { requirement_id: 0, statement_ids: [7], status: "covered" },
      { requirement_id: 1, statement_ids: [], status: "gap" },
    ],
  },
};

function renderResume() {
  return render(
    <MemoryRouter initialEntries={["/resumes/5"]}>
      <Routes>
        <Route path="/resumes/:id" element={<ResumePage />} />
        <Route path="/research/:id" element={<p>run page</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("Résumé pages", () => {
  afterEach(() => vi.restoreAllMocks());

  it("starts a résumé from a prospect", async () => {
    vi.spyOn(api, "prospect").mockResolvedValue({
      id: 2, kind: "job", title: "Backend Engineer", campaign_id: 1, campaign_name: "c",
      score_total: 50, score: null, channels: [], contacts: [], evidence: [], organization: null,
      is_demo: false, eligibility_status: "eligible", eligibility_reasons: [], activities: [], status: "new", requirements_text: null,
    } as never);
    vi.spyOn(api, "resumes").mockResolvedValue([]);
    const start = vi.spyOn(api, "startResume").mockResolvedValue(baseResume);
    vi.spyOn(api, "resume").mockResolvedValue(baseResume);
    vi.spyOn(api, "facts").mockResolvedValue([]);
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/prospects/2"]}>
        <Routes>
          <Route path="/prospects/:id" element={<ProspectDetailPage />} />
          <Route path="/resumes/:id" element={<p>editor opened</p>} />
        </Routes>
      </MemoryRouter>,
    );
    await user.click(await screen.findByRole("button", { name: "Tailor résumé" }));
    expect(start).toHaveBeenCalledWith(2);
    expect(await screen.findByText("editor opened")).toBeInTheDocument();
  });

  it("saves the selection when a fact is unticked", async () => {
    vi.spyOn(api, "resume").mockResolvedValue(baseResume);
    vi.spyOn(api, "facts").mockResolvedValue([approvedEntry]);
    const update = vi.spyOn(api, "updateResume").mockResolvedValue({
      ...baseResume,
      selection: { entry_ids: [3], statement_ids: [7] },
    });
    const user = userEvent.setup();
    renderResume();

    const second = await screen.findByLabelText("Led a team of three.");
    expect(second).toBeChecked();
    expect(screen.getByLabelText("Built a REST API with FastAPI.")).toBeChecked();
    await user.click(second);
    expect(update).toHaveBeenCalledWith(5, { selection: { entry_ids: [3], statement_ids: [7] } });
    expect(await screen.findByLabelText("Led a team of three.")).not.toBeChecked();
  });

  it("keeps education entries in the selection and lets you untick them", async () => {
    const degree: FactEntry = {
      ...entry,
      id: 9,
      kind: "education",
      title: "MSc Computer Science",
      url: null,
      source: "manual",
      source_ref: null,
      statements: [],
    };
    vi.spyOn(api, "resume").mockResolvedValue({
      ...baseResume,
      selection: { entry_ids: [3, 9], statement_ids: [7, 8] },
    });
    vi.spyOn(api, "facts").mockResolvedValue([approvedEntry, degree]);
    const update = vi
      .spyOn(api, "updateResume")
      .mockImplementation(async (_id, body) => ({ ...baseResume, selection: body.selection ?? baseResume.selection }));
    const user = userEvent.setup();
    renderResume();

    await user.click(await screen.findByLabelText("Led a team of three."));
    expect(update).toHaveBeenLastCalledWith(5, { selection: { entry_ids: [3, 9], statement_ids: [7] } });
    const school = screen.getByLabelText("Show MSc Computer Science");
    expect(school).toBeChecked();
    await user.click(school);
    expect(update).toHaveBeenLastCalledWith(5, { selection: { entry_ids: [3], statement_ids: [7] } });
  });

  it("offers only facts of the same kind (demo or real) as the résumé", async () => {
    vi.spyOn(api, "resume").mockResolvedValue(baseResume);
    const demoEntry: FactEntry = {
      ...approvedEntry,
      id: 30,
      is_demo: true,
      statements: [
        { ...approvedStatement, id: 70, entry_id: 30, text: "Wrote a demo parcel tracker.", is_demo: true },
      ],
    };
    vi.spyOn(api, "facts").mockResolvedValue([approvedEntry, demoEntry]);
    renderResume();
    expect(await screen.findByLabelText("Led a team of three.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Wrote a demo parcel tracker.")).not.toBeInTheDocument();
  });

  it("flags an edited number and adds it as an approved fact", async () => {
    vi.spyOn(api, "resume").mockResolvedValue(written);
    vi.spyOn(api, "facts").mockResolvedValue([approvedEntry]);
    const edited = { ...written.content!, entries: [{ entry_id: 3, bullets: [{ text: "Built 40 REST APIs.", statement_ids: [7], origin: "user" as const }] }] };
    const update = vi
      .spyOn(api, "updateResume")
      .mockResolvedValueOnce({
        ...written,
        content: edited,
        flags: [{ entry_id: 3, bullet_index: 0, kind: "number", value: "40" }],
      })
      .mockResolvedValueOnce({
        ...written,
        content: { ...edited, entries: [{ entry_id: 3, bullets: [{ text: "Built 40 REST APIs.", statement_ids: [7, 99], origin: "user" }] }] },
      });
    const add = vi.spyOn(api, "addStatement").mockResolvedValue({ ...approvedStatement, id: 99, text: "Built 40 REST APIs." });
    const decide = vi.spyOn(api, "setFactStatus").mockResolvedValue({ ...approvedStatement, id: 99 });
    const user = userEvent.setup();
    renderResume();

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const box = screen.getByLabelText("Bullet 1 text");
    await user.clear(box);
    await user.type(box, "Built 40 REST APIs.");
    await user.click(screen.getByRole("button", { name: "Save bullet" }));
    expect(update).toHaveBeenNthCalledWith(1, 5, { content: edited });
    expect(await screen.findByText(/The number “40” is not in this bullet's facts/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Add as a fact" }));
    expect(add).toHaveBeenCalledWith(3, "Built 40 REST APIs.");
    expect(decide).toHaveBeenCalledWith("statements", 99, "approved");
    expect(update).toHaveBeenNthCalledWith(2, 5, {
      content: expect.objectContaining({
        entries: [{ entry_id: 3, bullets: [expect.objectContaining({ statement_ids: [7, 99] })] }],
      }),
    });
    await vi.waitFor(() => expect(screen.queryByText(/is not in this bullet's facts/)).not.toBeInTheDocument());
  });

  it("shows the summary's facts, flags and verdict and edits or removes it", async () => {
    const summarized: Resume = {
      ...written,
      content: {
        ...written.content!,
        summary: { text: "Backend engineer for 7 years.", statement_ids: [7], origin: "user" },
      },
      flags: [{ entry_id: null, bullet_index: null, kind: "number", value: "7" }],
      review: {
        content_version: 3,
        verdicts: [{ entry_id: null, bullet_index: null, verdict: "overstated", reason: "No years in the facts." }],
      },
    };
    vi.spyOn(api, "resume").mockResolvedValue(summarized);
    vi.spyOn(api, "facts").mockResolvedValue([approvedEntry]);
    const update = vi.spyOn(api, "updateResume").mockResolvedValue(summarized);
    const user = userEvent.setup();
    renderResume();

    const card = within(await screen.findByRole("region", { name: "Summary" }));
    expect(card.getByText("Backend engineer for 7 years.")).toBeInTheDocument();
    expect(card.getByText("Edited by you")).toBeInTheDocument();
    expect(card.getByText("Fact: Built a REST API with FastAPI.")).toBeInTheDocument();
    expect(card.getByText(/The number “7” is not in the summary's facts/)).toBeInTheDocument();
    expect(card.getByText("No years in the facts.")).toBeInTheDocument();

    await user.click(card.getByRole("button", { name: "Edit summary" }));
    const box = card.getByLabelText("Summary text");
    await user.clear(box);
    await user.type(box, "Backend engineer.");
    await user.click(card.getByRole("button", { name: "Save summary" }));
    expect(update).toHaveBeenLastCalledWith(5, {
      content: expect.objectContaining({
        summary: { text: "Backend engineer.", statement_ids: [7], origin: "user" },
      }),
    });
    await user.click(card.getByRole("button", { name: "Remove summary" }));
    expect(update).toHaveBeenLastCalledWith(5, { content: expect.objectContaining({ summary: null }) });
  });

  it("explains a stale fact and removes an entry", async () => {
    vi.spyOn(api, "resume").mockResolvedValue({
      ...written,
      flags: [
        { kind: "stale_fact", entry_id: 3, bullet_index: 0, value: 7 },
        { kind: "stale_fact", entry_id: 3, bullet_index: null, value: 3 },
      ],
    });
    vi.spyOn(api, "facts").mockResolvedValue([approvedEntry]);
    const update = vi.spyOn(api, "updateResume").mockResolvedValue(written);
    const user = userEvent.setup();
    renderResume();

    expect(
      await screen.findByText("This fact was removed or rejected. Remove the bullet or cite another fact."),
    ).toBeInTheDocument();
    expect(screen.getByText(/This entry was removed or rejected/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add as a fact" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove entry orders-api" }));
    expect(update).toHaveBeenCalledWith(5, { content: expect.objectContaining({ entries: [] }) });
  });

  it("lists gaps and adds a bullet from facts", async () => {
    vi.spyOn(api, "resume").mockResolvedValue(written);
    vi.spyOn(api, "facts").mockResolvedValue([approvedEntry]);
    const update = vi.spyOn(api, "updateResume").mockResolvedValue(written);
    const user = userEvent.setup();
    renderResume();

    const gaps = (await screen.findByText("Gaps")).parentElement!;
    expect(within(gaps).getByText("Kubernetes")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Fact to add to orders-api"), "8");
    await user.click(screen.getByRole("button", { name: "Add from facts" }));
    const bullets = (update.mock.calls[0][1].content!.entries[0].bullets);
    expect(bullets[1]).toEqual({ text: "Led a team of three.", statement_ids: [8], origin: "user" });
  });

  it("asks to confirm a stored posting", async () => {
    vi.spyOn(api, "resume").mockResolvedValue({
      ...baseResume,
      snapshot: { method: "stored", fetched_at: "2026-12-22T10:00:00Z", needs_confirmation: true },
    });
    vi.spyOn(api, "facts").mockResolvedValue([]);
    const update = vi.spyOn(api, "updateResume").mockResolvedValue(baseResume);
    const user = userEvent.setup();
    renderResume();

    expect(await screen.findByText(/could not be re-read/)).toBeInTheDocument();
    await user.click(screen.getByLabelText(/I checked that the posting is still open/));
    expect(update).toHaveBeenCalledWith(5, { confirm_open: true });
  });

  it("approves, builds and downloads", async () => {
    vi.spyOn(api, "resume").mockResolvedValue(written);
    vi.spyOn(api, "facts").mockResolvedValue([approvedEntry]);
    vi.spyOn(api, "approveResume").mockResolvedValue({ ...written, status: "approved" });
    const build = vi
      .spyOn(api, "buildResume")
      .mockResolvedValue({ ...written, status: "prepared", pdf_pages: 1, outputs: { tex: true, pdf: true } });
    const fetchMock = vi.fn().mockResolvedValue(
      new Response("x", { headers: { "Content-Disposition": 'attachment; filename="resume.pdf"' } }),
    );
    vi.stubGlobal("fetch", fetchMock);
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const user = userEvent.setup();
    renderResume();

    await user.click(await screen.findByRole("button", { name: "Approve" }));
    await user.click(await screen.findByRole("button", { name: "Build" }));
    expect(build).toHaveBeenCalledWith(5);
    expect(await screen.findByText("Built: 1 page.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Download .pdf" }));
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/resumes/5/resume.pdf",
      expect.objectContaining({ headers: { "X-ProspectAI-Request": "1" } }),
    );
    vi.unstubAllGlobals();
  });

  it("shows the build log and offers the .tex of a failed build", async () => {
    vi.spyOn(api, "resume").mockResolvedValue({
      ...written,
      status: "approved",
      flags: [{ kind: "build", message: "LaTeX stopped with an error.", log: "! Undefined control sequence.\nl.12 \\paFoo" }],
      outputs: { tex: true, pdf: false },
    });
    vi.spyOn(api, "facts").mockResolvedValue([approvedEntry]);
    const user = userEvent.setup();
    renderResume();

    expect(await screen.findByText("LaTeX stopped with an error.")).toBeInTheDocument();
    await user.click(screen.getByText("Build log"));
    expect(screen.getByText(/Undefined control sequence/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Download .tex" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download .zip" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Download .pdf" })).not.toBeInTheDocument();
  });

  it("blocks Approve on an unsupported verdict and starts a review", async () => {
    vi.spyOn(api, "resume").mockResolvedValue({
      ...written,
      review: {
        content_version: 1,
        verdicts: [{ entry_id: 3, bullet_index: 0, verdict: "unsupported", reason: "No fact says this." }],
      },
    });
    vi.spyOn(api, "facts").mockResolvedValue([approvedEntry]);
    const review = vi.spyOn(api, "reviewResume").mockResolvedValue({ run_id: 9 });
    const user = userEvent.setup();
    renderResume();

    expect(await screen.findByText("No fact says this.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Review with Claude" }));
    expect(review).toHaveBeenCalledWith(5, "manual");
    expect(await screen.findByText("run page")).toBeInTheDocument();
  });

  it("lets a prepared résumé be edited", async () => {
    const prepared: Resume = { ...written, status: "prepared", pdf_pages: 1, outputs: { tex: true, pdf: true } };
    vi.spyOn(api, "resume").mockResolvedValue(prepared);
    vi.spyOn(api, "facts").mockResolvedValue([approvedEntry]);
    const update = vi.spyOn(api, "updateResume").mockResolvedValue({ ...written, status: "draft" });
    const user = userEvent.setup();
    renderResume();

    expect(await screen.findByText(/Editing returns this résumé to draft/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download .pdf" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove" }));
    expect(update).toHaveBeenCalledWith(5, {
      content: expect.objectContaining({ entries: [{ entry_id: 3, bullets: [] }] }),
    });
    expect(await screen.findByRole("button", { name: "Approve" })).toBeInTheDocument();
  });

  it("lets a prepared résumé be discarded", async () => {
    vi.spyOn(api, "resume").mockResolvedValue({ ...written, status: "prepared", pdf_pages: 1 });
    vi.spyOn(api, "facts").mockResolvedValue([approvedEntry]);
    const discard = vi
      .spyOn(api, "discardResume")
      .mockResolvedValue({ ...written, status: "discarded" });
    const user = userEvent.setup();
    renderResume();

    await user.click(await screen.findByRole("button", { name: "Discard" }));
    expect(discard).toHaveBeenCalledWith(5);
    await vi.waitFor(() => expect(screen.queryByRole("button", { name: "Discard" })).not.toBeInTheDocument());
  });
});


describe("Tracking a sent résumé", () => {
  it("records which résumé was sent with an application", async () => {
    vi.spyOn(api, "resumes").mockResolvedValue([
      { ...baseResume, id: 5, prospect_id: 2, version: 2, language: "fr", status: "prepared" },
      { ...baseResume, id: 6, prospect_id: 2, version: 3, status: "discarded" },
    ]);
    const add = vi.spyOn(api, "addActivity").mockResolvedValue({} as never);
    const user = userEvent.setup();
    render(<TrackingForm detail={{ id: 2, follow_up_at: null } as never} onSaved={() => undefined} />);

    const picker = await screen.findByLabelText("Résumé sent");
    expect(within(picker).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "Résumé sent (optional)",
      "Version 2 (fr, prepared)",
    ]);
    await user.selectOptions(picker, "5");
    await user.click(screen.getByRole("button", { name: "Add to timeline" }));
    expect(add).toHaveBeenCalledWith(2, expect.objectContaining({ kind: "application_submitted", resume_id: 5 }));

    await user.selectOptions(screen.getByLabelText("What happened"), "note");
    expect(screen.queryByLabelText("Résumé sent")).not.toBeInTheDocument();
  });

  it("names the résumé version on the timeline", () => {
    const sent = { kind: "application_submitted", description: null, resume_id: 5, resume_version: 2 };
    expect(activityText(sent)).toBe("Application sent: Résumé version 2");
    expect(activityText({ ...sent, description: "Via the careers page." })).toBe(
      "Application sent: Via the careers page. (Résumé version 2)",
    );
    expect(activityText({ kind: "application_submitted", description: null })).toBe("Application sent");
  });
});
