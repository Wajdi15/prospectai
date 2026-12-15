// Client for the local ProspectAI backend. Every request carries the custom header the
// backend requires, which a foreign website cannot send without failing CORS.

export type ClaudeMode = "cowork" | "claude_code" | "manual";
export type WorkAuthorization =
  | "citizen"
  | "permanent_resident"
  | "work_permit"
  | "requires_sponsorship"
  | "not_authorized"
  | "unknown";
export type QualificationKind = "education" | "certification" | "language" | "experience";

export interface Qualification {
  kind: QualificationKind;
  text: string;
  source: "cv" | "manual";
}

export interface DailyTargets {
  job: number;
  client: number;
  research: number;
}

export interface CvInfo {
  original_name: string;
  size_bytes: number;
  sha256: string;
  uploaded_at: string;
  text_characters: number;
}

export interface Profile {
  id: number;
  display_name: string | null;
  headline: string | null;
  summary: string | null;
  current_country: string | null;
  target_countries: string[];
  work_authorization: Record<string, WorkAuthorization>;
  target_roles: string[];
  target_industries: string[];
  services_offered: string[];
  skills: string[];
  qualifications: Qualification[];
  daily_targets: DailyTargets;
  claude_mode: ClaudeMode;
  cv: CvInfo | null;
  onboarding_completed: boolean;
  is_demo: boolean;
}

export type ProfileUpdate = Partial<
  Omit<Profile, "id" | "cv" | "onboarding_completed" | "is_demo">
>;

export interface Suggestion {
  kind: "skill" | "education" | "certification" | "language";
  text: string;
  source_line: string;
}

export interface Options {
  countries: { code: string; name: string }[];
  claude_modes: ClaudeMode[];
  work_authorization: WorkAuthorization[];
  qualification_kinds: QualificationKind[];
}

export interface ClaudeCliStatus {
  installed: boolean;
  version: string | null;
  logged_in: boolean | null;
  auth_method: string | null;
  subscription_type: string | null;
  api_key_in_environment: boolean;
  note: string;
}

export interface ProviderStatus {
  id: string;
  name: string;
  purpose: string;
  website: string;
  configured: boolean;
  enabled: boolean;
  implemented: boolean;
  note: string;
}

export interface DataLocations {
  data_root: string;
  exchange_root: string;
  database_file: string;
  cv_dir: string;
  backups_dir: string;
  logs_dir: string;
  remote_processing_note: string;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public detail?: unknown,
  ) {
    super(message);
  }
}

function messageFrom(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => (typeof item === "object" && item && "msg" in item ? String(item.msg) : ""))
      .filter(Boolean)
      .join("; ");
  }
  if (detail && typeof detail === "object" && "missing" in detail) {
    return `Missing: ${(detail as { missing: string[] }).missing.join(", ")}`;
  }
  return `Request failed (${status})`;
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-ProspectAI-Request", "1");
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const response = await fetch(path, { ...init, headers, credentials: "omit" });
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => undefined);
  if (!response.ok) {
    const detail = body && typeof body === "object" && "detail" in body ? body.detail : body;
    throw new ApiError(response.status, messageFrom(detail, response.status), detail);
  }
  return body as T;
}

const json = (method: string, data: unknown): RequestInit => ({
  method,
  body: JSON.stringify(data),
});

export const api = {
  options: () => request<Options>("/api/meta/options"),
  getProfile: async (): Promise<Profile | null> => {
    try {
      return await request<Profile>("/api/profile");
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return null;
      throw error;
    }
  },
  updateProfile: (data: ProfileUpdate) => request<Profile>("/api/profile", json("PUT", data)),
  uploadCv: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<{ cv: CvInfo; suggestions: Suggestion[] }>("/api/profile/cv", {
      method: "POST",
      body: form,
    });
  },
  cvSuggestions: () => request<Suggestion[]>("/api/profile/cv/suggestions"),
  deleteCv: () => request<void>("/api/profile/cv", { method: "DELETE" }),
  completeOnboarding: () =>
    request<Profile>("/api/profile/complete-onboarding", { method: "POST" }),
  deleteProfile: () => request<void>("/api/profile?confirm=DELETE", { method: "DELETE" }),
  dataLocations: () => request<DataLocations>("/api/settings/data-locations"),
  backup: () =>
    request<{ file: string; size_bytes: number }>("/api/settings/backup", { method: "POST" }),
  claudeCli: () => request<ClaudeCliStatus>("/api/settings/claude-cli"),
  providers: () => request<ProviderStatus[]>("/api/settings/providers"),
  setProviderKey: (id: string, apiKey: string) =>
    request<void>(`/api/settings/providers/${encodeURIComponent(id)}/key`, json("PUT", { api_key: apiKey })),
  deleteProviderKey: (id: string) =>
    request<void>(`/api/settings/providers/${encodeURIComponent(id)}/key`, { method: "DELETE" }),
};
