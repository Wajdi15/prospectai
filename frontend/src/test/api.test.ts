import { describe, expect, it, vi } from "vitest";
import { api, ApiError, request } from "@/lib/api";

function mockFetch(status: number, body: unknown) {
  return vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response(status === 204 ? null : JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
}

describe("api client", () => {
  it("always sends the ProspectAI request header and omits credentials", async () => {
    const fetchSpy = mockFetch(200, { status: "ok" });
    await request("/api/health");
    const [, init] = fetchSpy.mock.calls[0];
    expect(new Headers(init?.headers).get("X-ProspectAI-Request")).toBe("1");
    expect(init?.credentials).toBe("omit");
  });

  it("returns null when no profile exists yet", async () => {
    mockFetch(404, { detail: "No profile yet." });
    await expect(api.getProfile()).resolves.toBeNull();
  });

  it("turns validation errors into readable messages", async () => {
    mockFetch(422, { detail: [{ msg: "Unknown ISO 3166-1 alpha-2 country code" }] });
    await expect(api.updateProfile({ current_country: "XX" })).rejects.toThrow(/Unknown ISO/);
  });

  it("reports missing onboarding fields", async () => {
    mockFetch(422, { detail: { missing: ["current_country"] } });
    const error = await api.completeOnboarding().catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.message).toBe("Missing: current_country");
  });
});
