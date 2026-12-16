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

export interface SourceCredential {
  name: string;
  label: string;
  is_set: boolean;
}

export interface SourceStatus {
  id: string;
  name: string;
  kind: "public_source" | "provider";
  purpose: string;
  sends: string;
  docs_url: string;
  limits: string;
  available: boolean;
  unavailable_reason: string | null;
  credentials: SourceCredential[];
  credentials_optional: boolean;
  enabled: boolean;
  max_requests_per_period: number | null;
  usage: {
    period: "day" | "month" | "total";
    period_start: string;
    request_count: number;
    blocked_reason: string | null;
  };
  keychain_error: string | null;
}

export interface SourceBalance {
  detail: string;
  remaining: number | null;
  resets_at: string | null;
  plan: string | null;
}

export interface CordisStatus {
  imports_folder: string;
  files: string[];
  indexed_file: string | null;
  indexed_at: string | null;
  projects: number;
  organizations: number;
}

export interface SourceOutcome {
  created: number;
  upgraded: number;
  unchanged: number;
  skipped: string[];
  messages: string[];
  suggestions: Record<string, string[]>;
}

export type RegistrySource = "companies_house" | "recherche_entreprises" | "openalex";

export interface RegistryCandidate {
  source: RegistrySource;
  registry_id: string;
  name: string;
  country: string;
  status: string | null;
  summary: string;
  page_url: string;
  name_matches: boolean;
}

export type VerificationStatus =
  | "not_checked"
  | "deliverable"
  | "risky"
  | "undeliverable"
  | "unknown";

export interface ImportResult {
  run: ResearchRun;
  notes: string | null;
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

export type ProspectKind = "job" | "client" | "research";
export type RunStatus = "pending" | "exported" | "running" | "imported" | "failed" | "cancelled";
export type ChannelType =
  | "published_professional_email"
  | "published_organizational_email"
  | "verified_email"
  | "unverified_email"
  | "application_url"
  | "business_phone";

export interface AgentInfo {
  id: string;
  title: string;
  description: string;
  kind: ProspectKind | null;
  runs_research: boolean;
}

export interface ItemReport {
  index: number;
  title: string | null;
  outcome: "imported" | "duplicate" | "rejected";
  reason: string | null;
  prospect_id: number | null;
  warnings: string[];
}

export interface ResearchRun {
  id: number;
  agent: string;
  mode: string;
  status: RunStatus;
  campaign_id: number | null;
  task_id: string | null;
  task_file: string | null;
  result_file: string | null;
  requested_count: number;
  imported_count: number;
  duplicate_count: number;
  rejected_count: number;
  error_message: string | null;
  is_demo: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  import_report: ItemReport[] | null;
}

export interface RunCreate {
  agent: string;
  mode: ClaudeMode;
  count?: number;
  keywords?: string[];
  countries?: string[];
  organizations?: string[];
}

export interface RunPrompt {
  prompt: string;
  task_file: string;
  result_file: string;
  exchange_root: string;
  cowork_instruction: string;
}

export interface FolderImport {
  file: string;
  run_id: number | null;
  status: "imported" | "failed" | "skipped";
  message: string;
  imported: number;
  duplicates: number;
  rejected: number;
}

export interface ResearchSettings {
  watch_results: boolean;
  watch_interval_seconds: number;
  claude_timeout_minutes: number;
  claude_max_turns: number;
  claude_max_runs_per_day: number;
}

export interface KindCounts {
  job: number;
  client: number;
  research: number;
}

export interface ResearchSummary {
  today: KindCounts;
  total: KindCounts;
  demo_prospects: number;
  runs_waiting: number;
  claude_code_running: number | null;
}

export interface Evidence {
  id: number;
  source_url: string;
  source_title: string | null;
  source_type: string;
  retrieved_at: string;
  excerpt: string | null;
  is_demo: boolean;
}

export interface Channel {
  id: number;
  type: ChannelType;
  value: string;
  source_url: string;
  verified_at: string | null;
  verification_method: string | null;
  verification_status: VerificationStatus;
  verification_detail: string | null;
  is_demo: boolean;
  evidence: Evidence[];
}

export interface Contact {
  id: number;
  full_name: string;
  role_title: string | null;
  is_decision_maker: boolean;
  profile_url: string | null;
  is_demo: boolean;
  channels: Channel[];
  evidence: Evidence[];
}

export interface ProspectRow {
  id: number;
  kind: ProspectKind;
  status: string;
  title: string | null;
  organization_name: string | null;
  country: string | null;
  remote_policy: string | null;
  url: string | null;
  evidence_count: number;
  contact_count: number;
  score_total: number | null;
  eligibility_status: "unknown" | "eligible" | "ineligible";
  research_run_id: number | null;
  is_demo: boolean;
  created_at: string;
}

export interface ProspectDetail extends ProspectRow {
  summary: string | null;
  location_text: string | null;
  requirements_text: string | null;
  posted_at: string | null;
  deadline_at: string | null;
  agent_notes: string | null;
  organization: {
    id: number;
    name: string;
    org_type: string;
    country: string | null;
    domain: string | null;
    website_url: string | null;
    description: string | null;
    registry_source: string | null;
    registry_id: string | null;
    registry_status: string | null;
    is_demo: boolean;
    evidence: Evidence[];
  } | null;
  evidence: Evidence[];
  contacts: Contact[];
  channels: Channel[];
}

export interface ProspectQuery {
  kind?: ProspectKind | "";
  q?: string;
  include_demo?: boolean;
  limit?: number;
  offset?: number;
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
  sources: () => request<SourceStatus[]>("/api/sources"),
  updateSource: (id: string, data: { enabled: boolean; max_requests_per_period: number | null }) =>
    request<void>(`/api/sources/${encodeURIComponent(id)}/settings`, json("PUT", data)),
  setCredentials: (id: string, values: Record<string, string>) =>
    request<void>(`/api/sources/${encodeURIComponent(id)}/credentials`, json("PUT", { values })),
  deleteCredentials: (id: string) =>
    request<void>(`/api/sources/${encodeURIComponent(id)}/credentials`, { method: "DELETE" }),
  sourceBalance: (id: string) =>
    request<SourceBalance>(`/api/sources/${encodeURIComponent(id)}/balance`),
  importJobBoard: (data: {
    source: "greenhouse" | "lever";
    board: string;
    organization?: string;
    website?: string;
    keywords: string[];
    limit?: number;
  }) => request<ImportResult>("/api/sources/job-board", json("POST", data)),
  cordis: () => request<CordisStatus>("/api/sources/cordis"),
  indexCordis: () => request<CordisStatus>("/api/sources/cordis/index", { method: "POST" }),
  searchCordis: (data: { keywords: string[]; kind: "research" | "client"; limit?: number }) =>
    request<ImportResult>("/api/sources/cordis/search", json("POST", data)),
  setWebsite: (organizationId: number, url: string) =>
    request<void>(`/api/organizations/${organizationId}/website`, json("PUT", { url })),
  scanWebsite: (organizationId: number) =>
    request<SourceOutcome>(`/api/organizations/${organizationId}/scan-website`, { method: "POST" }),
  registrySearch: (organizationId: number, source: RegistrySource, query?: string) =>
    request<{ candidates: RegistryCandidate[]; note: string | null }>(
      `/api/organizations/${organizationId}/registry/search`,
      json("POST", { source, query: query || null }),
    ),
  registryLink: (organizationId: number, source: RegistrySource, registryId: string) =>
    request<SourceOutcome>(
      `/api/organizations/${organizationId}/registry/link`,
      json("POST", { source, registry_id: registryId }),
    ),
  hunterSearch: (organizationId: number) =>
    request<SourceOutcome>(`/api/organizations/${organizationId}/hunter`, { method: "POST" }),
  verifyChannel: (channelId: number, provider: "hunter" | "verifalia") =>
    request<{ status: VerificationStatus; method: string; detail: string }>(
      `/api/channels/${channelId}/verify`,
      json("POST", { provider }),
    ),

  agents: () => request<AgentInfo[]>("/api/research/agents"),
  createRun: (data: RunCreate) => request<ResearchRun>("/api/research/runs", json("POST", data)),
  runs: () => request<ResearchRun[]>("/api/research/runs"),
  run: (id: number) => request<ResearchRun>(`/api/research/runs/${id}`),
  runPrompt: (id: number) => request<RunPrompt>(`/api/research/runs/${id}/prompt`),
  importResult: (id: number, content: string) =>
    request<ImportResult>(
      `/api/research/runs/${id}/import`,
      json("POST", { content }),
    ),
  importFolder: () => request<FolderImport[]>("/api/research/import-folder", { method: "POST" }),
  startClaude: (id: number) =>
    request<ResearchRun>(`/api/research/runs/${id}/claude`, { method: "POST" }),
  cancelRun: (id: number) =>
    request<ResearchRun>(`/api/research/runs/${id}/cancel`, { method: "POST" }),
  researchSettings: () => request<ResearchSettings>("/api/research/settings"),
  updateResearchSettings: (data: ResearchSettings) =>
    request<ResearchSettings>("/api/research/settings", json("PUT", data)),
  summary: () => request<ResearchSummary>("/api/research/summary"),
  loadDemo: () => request<FolderImport[]>("/api/research/demo", { method: "POST" }),
  removeDemo: () =>
    request<{ removed: number }>("/api/research/demo?confirm=DELETE", { method: "DELETE" }),
  prospects: (query: ProspectQuery = {}) => {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== "") params.set(key, String(value));
    }
    const suffix = params.size ? `?${params}` : "";
    return request<{ items: ProspectRow[]; total: number }>(`/api/prospects${suffix}`);
  },
  prospect: (id: number) => request<ProspectDetail>(`/api/prospects/${id}`),
};
