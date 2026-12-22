import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { ApiError, api, type FactEntry, type FactStatement } from "@/lib/api";
import { ResumeSettingsCard } from "@/components/ResumeSettingsCard";
import { FactsPage } from "@/pages/Facts";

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
