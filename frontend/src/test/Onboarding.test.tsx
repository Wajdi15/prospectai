import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api, type Profile } from "@/lib/api";
import { Onboarding, STEPS } from "@/pages/Onboarding";

const fictionalProfile = { id: 1, onboarding_completed: true } as Profile;

beforeEach(() => {
  vi.spyOn(api, "options").mockResolvedValue({
    countries: [
      { code: "DE", name: "Germany" },
      { code: "PT", name: "Portugal" },
    ],
    claude_modes: ["cowork", "claude_code", "manual"],
    work_authorization: ["unknown", "citizen", "requires_sponsorship"],
    qualification_kinds: ["education", "certification", "language", "experience"],
  });
  vi.spyOn(api, "cvSuggestions").mockResolvedValue([
    { kind: "skill", text: "Python", source_line: "Experienced with Python" },
  ]);
  vi.spyOn(api, "claudeCli").mockResolvedValue({
    installed: false, version: null, logged_in: null, auth_method: null,
    subscription_type: null, api_key_in_environment: false, note: "not found",
  });
  vi.spyOn(api, "providers").mockResolvedValue([]);
  vi.spyOn(api, "updateProfile").mockResolvedValue(fictionalProfile);
});

describe("Onboarding wizard", () => {
  it("has the ten required steps", () => {
    expect(STEPS).toHaveLength(10);
  });

  it("blocks the country step until the user picks a country, then saves it", async () => {
    const user = userEvent.setup();
    render(<Onboarding profile={null} onComplete={() => undefined} />);

    // CV -> skills -> qualifications -> country
    await user.click(screen.getByRole("button", { name: "Next" }));
    await user.click(await screen.findByRole("button", { name: "Python" }));
    await user.click(screen.getByRole("button", { name: "Next" }));
    await user.click(await screen.findByRole("button", { name: "Next" }));

    expect(await screen.findByText(/Step 4 of 10/)).toBeInTheDocument();
    const next = screen.getByRole("button", { name: "Next" });
    expect(next).toBeDisabled();

    await user.selectOptions(screen.getByLabelText("Country you currently live in"), "PT");
    expect(next).toBeEnabled();
    await user.click(next);

    await waitFor(() =>
      expect(api.updateProfile).toHaveBeenCalledWith({ current_country: "PT" }),
    );
    expect(api.updateProfile).toHaveBeenCalledWith({ skills: ["Python"] });
  });

  it("defaults work authorization to 'Not specified' for new target countries", async () => {
    const user = userEvent.setup();
    render(<Onboarding profile={null} onComplete={() => undefined} />);
    for (let i = 0; i < 3; i++) await user.click(screen.getByRole("button", { name: "Next" }));
    await user.selectOptions(await screen.findByLabelText("Country you currently live in"), "PT");
    await user.click(screen.getByRole("button", { name: "Next" }));

    await user.selectOptions(await screen.findByLabelText("Add a target country"), "DE");
    expect(screen.getByLabelText("Work authorization in Germany")).toHaveValue("unknown");
  });
});
