import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { PublicSourcesCard } from "@/components/PublicSourcesCard";
import { SourcesPanel } from "@/components/SourcesPanel";
import { api, type SourceStatus } from "@/lib/api";

function source(overrides: Partial<SourceStatus>): SourceStatus {
  return {
    id: "hunter", name: "Hunter", kind: "provider", purpose: "Finds published addresses.",
    sends: "The organization's domain.", docs_url: "https://hunter.io/api-documentation/v2",
    limits: "Read from your account before each search.", available: true, unavailable_reason: null,
    credentials: [{ name: "api_key", label: "API key", is_set: false }], credentials_optional: false,
    enabled: false, max_requests_per_period: null,
    usage: { period: "month", period_start: "2026-12-01", request_count: 0, blocked_reason: null },
    keychain_error: null,
    ...overrides,
  };
}

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("Sources panel", () => {
  it("keeps a provider off until a key is stored and explains unsupported ones", async () => {
    vi.spyOn(api, "sources").mockResolvedValue([
      source({}),
      source({
        id: "prospeo", name: "Prospeo", available: false,
        unavailable_reason: "Its addresses come without a source page and may be guessed.",
      }),
    ]);
    render(<SourcesPanel kind="provider" />);
    const hunter = await screen.findByTestId("source-hunter");
    expect(within(hunter).getByRole("button", { name: "Turn on Hunter" })).toBeDisabled();
    expect(within(hunter).getByText("No key")).toBeInTheDocument();
    const prospeo = screen.getByTestId("source-prospeo");
    expect(within(prospeo).getByText("Not supported")).toBeInTheDocument();
    expect(within(prospeo).getByText(/may be guessed/)).toBeInTheDocument();
    expect(within(prospeo).queryByRole("button", { name: /Turn on/ })).toBeNull();
  });

  it("stores credentials and a local limit, and shows when a source is blocked", async () => {
    vi.spyOn(api, "sources").mockResolvedValue([
      source({
        credentials: [{ name: "api_key", label: "API key", is_set: true }],
        enabled: true,
        usage: {
          period: "month", period_start: "2026-12-01", request_count: 3,
          blocked_reason: "Hunter's free allowance is used up until 2027-01-01.",
        },
      }),
    ]);
    const update = vi.spyOn(api, "updateSource").mockResolvedValue(undefined);
    const store = vi.spyOn(api, "setCredentials").mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<SourcesPanel kind="provider" />);
    expect(await screen.findByText(/used up until 2027-01-01/)).toBeInTheDocument();
    expect(screen.getByText(/Used 3 times this month/)).toBeInTheDocument();

    await user.type(screen.getByLabelText("Your own limit this month"), "5");
    await user.click(screen.getByRole("button", { name: "Save limit" }));
    expect(update).toHaveBeenCalledWith("hunter", { enabled: true, max_requests_per_period: 5 });

    await user.type(screen.getByLabelText("API key"), "fictional-key");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(store).toHaveBeenCalledWith("hunter", { api_key: "fictional-key" });
  });
});

describe("Public sources card", () => {
  it("imports a job board and opens the run report", async () => {
    const importBoard = vi.spyOn(api, "importJobBoard").mockRejectedValue(
      new Error("Greenhouse is turned off. Turn it on in Settings."),
    );
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <PublicSourcesCard />
      </MemoryRouter>,
    );
    const button = screen.getByRole("button", { name: "Import open jobs" });
    expect(button).toBeDisabled();
    await user.type(screen.getByLabelText("Board name"), "acme-example");
    await user.click(button);
    expect(importBoard).toHaveBeenCalledWith({
      source: "greenhouse", board: "acme-example", organization: undefined, keywords: [],
    });
    expect(await screen.findByText(/turned off/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Search projects" })).toBeDisabled();
  });
});
