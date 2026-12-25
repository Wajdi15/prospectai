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

export type DailyTargets = Record<ProspectKind, number>;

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
  signature: string | null;
  postal_address: string | null;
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

export type ProspectKind = "job" | "client" | "research" | "startup" | "professor";
export type RunStatus = "pending" | "exported" | "running" | "imported" | "failed" | "cancelled";
export type ChannelType =
  | "published_professional_email"
  | "published_organizational_email"
  | "verified_email"
  | "unverified_email"
  | "application_url"
  | "business_phone"
  | "contact_form";

export interface AgentInfo {
  id: string;
  title: string;
  description: string;
  kind: ProspectKind | null;
  runs_research: boolean;
  /** What the user must choose from before a run. Empty: the agent does not ask for it. */
  positions: { id: string; label: string }[];
  fields: string[];
  max_count: number;
  /** Where a run goes when no campaign is chosen. Null: the run makes one from the profile. */
  default_campaign_id: number | null;
  /** How many results a run without a number asks for. Null: one per named organization. */
  default_count: number | null;
  /** The same for each campaign that can be chosen, by its id. */
  campaign_counts: Record<number, number>;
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
  campaign_name: string | null;
  task_id: string | null;
  task_file: string | null;
  result_file: string | null;
  /** What the user looked for, in words. Null for agents that do not ask for it. */
  position: string | null;
  /** The chosen research fields. Empty for agents that do not use them. */
  fields: string[];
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
  draft_id: number | null;
  resume_id: number | null;
}

export interface RunCreate {
  agent: string;
  mode: ClaudeMode;
  count?: number;
  keywords?: string[];
  countries?: string[];
  organizations?: string[];
  campaign_id?: number;
  position?: string;
  /** In the order of choosing: the email template names the first one in its subject. */
  fields?: string[];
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

export type KindCounts = Record<ProspectKind, number>;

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

export type ProspectStatus =
  | "new"
  | "reviewing"
  | "shortlisted"
  | "contacted"
  | "applied"
  | "interviewing"
  | "offer"
  | "rejected"
  | "archived";
export type RemotePolicy = "onsite" | "hybrid" | "remote" | "unknown";
export type ProspectSort = "newest" | "score" | "deadline" | "posted" | "organization";

export interface ProspectRow {
  id: number;
  kind: ProspectKind;
  status: ProspectStatus;
  title: string | null;
  organization_name: string | null;
  country: string | null;
  remote_policy: RemotePolicy | null;
  url: string | null;
  source_name: string | null;
  evidence_count: number;
  contact_count: number;
  score_total: number | null;
  eligibility_status: EligibilityStatus;
  campaign_id: number;
  campaign_name: string;
  research_run_id: number | null;
  posted_at: string | null;
  deadline_at: string | null;
  is_demo: boolean;
  created_at: string;
}

export interface ScoreCriterion {
  key: ScoreKey;
  label: string;
  weight: number;
  fraction: number;
  points: number;
  reasons: string[];
}

export interface Score {
  total: number;
  weights: Weights;
  criteria: ScoreCriterion[];
  scored_at: string;
}

export interface Activity {
  id: number;
  kind: string;
  description: string | null;
  occurred_at: string;
  /** The résumé recorded with the entry, if any. */
  resume_id: number | null;
  resume_version: number | null;
}

/** The published growth sign of a startup, or the research work of a professor. */
export interface DirectSignal {
  type: "funding" | "launch" | "growing_team" | "publication" | "project";
  title: string;
  url: string;
  date: string | null;
  year: number | null;
}

export type ApplicationPolicy = "email_ok" | "page_only" | "no_unsolicited";

export interface ProspectDetail extends ProspectRow {
  eligibility_reasons: string[];
  follow_up_at: string | null;
  summary: string | null;
  location_text: string | null;
  requirements_text: string | null;
  agent_notes: string | null;
  notes: string | null;
  first_seen_at: string | null;
  last_seen_at: string | null;
  score: Score | null;
  activities: Activity[];
  organization: {
    id: number;
    name: string;
    /** The university of a research group. Null for every other organization. */
    parent_name: string | null;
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
  /** For startups and professors. Null when missing, or when the stored value cannot be read. */
  signal: DirectSignal | null;
  position: string | null;
  fields: string[];
  application_policy: ApplicationPolicy | null;
  application_policy_quote: string | null;
  /** The page with that sentence. */
  application_policy_url: string | null;
}

export interface ProspectQuery {
  campaign_id?: number | "";
  kind?: ProspectKind | "";
  status?: ProspectStatus[];
  country?: string;
  source?: string;
  remote_policy?: RemotePolicy | "";
  min_score?: number | "";
  has_contact?: boolean | "";
  eligibility?: EligibilityStatus | "";
  q?: string;
  include_demo?: boolean;
  sort?: ProspectSort;
  limit?: number;
  offset?: number;
}

export interface ProspectFilterOptions {
  countries: string[];
  sources: string[];
}

export type ScoreKey = "fit" | "relevance" | "evidence" | "location" | "freshness";
export type Weights = Record<ScoreKey, number>;
export type CampaignKind = ProspectKind | "mixed";
export type CampaignStatus = "active" | "paused" | "archived";

export interface ScoringCriterion {
  key: ScoreKey;
  label: string;
  default_weight: number;
}

export interface Campaign {
  id: number;
  name: string;
  kind: CampaignKind;
  status: CampaignStatus;
  daily_target: number;
  target_countries: string[];
  keywords: string[];
  scoring_weights: Weights;
  uses_default_weights: boolean;
  is_demo: boolean;
  created_at: string;
  prospect_count: number;
  new_today: number;
  average_score: number | null;
  by_status: Partial<Record<ProspectStatus, number>>;
  run_count: number;
  last_run_at: string | null;
}

export interface CampaignInput {
  name?: string;
  kind?: CampaignKind;
  status?: CampaignStatus;
  daily_target?: number;
  target_countries?: string[];
  keywords?: string[];
  scoring_weights?: Weights | null;
}

export interface RunQuery {
  campaign_id?: number | "";
  status?: RunStatus[];
  agent?: string;
  include_demo?: boolean;
  limit?: number;
  offset?: number;
}

export type SourceType =
  | "official_website"
  | "job_board_api"
  | "company_registry"
  | "research_database"
  | "public_dataset"
  | "web_search";

export interface EvidenceRow extends Evidence {
  research_run_id: number | null;
  supports: {
    kind: "opportunity" | "organization" | "contact" | "channel" | "none";
    label: string;
    prospect_id: number | null;
  };
}

export interface EvidenceQuery {
  q?: string;
  source_type?: SourceType | "";
  research_run_id?: number;
  prospect_id?: number;
  include_demo?: boolean;
  limit?: number;
  offset?: number;
}

// --- outreach -----------------------------------------------------------------------------

export type EligibilityStatus = "unknown" | "eligible" | "ineligible";
export type OutreachPurpose = "application" | "client";
export type DraftStatus = "draft" | "approved" | "exported" | "discarded";
export type RuleOutcome = "allowed" | "consent" | "review" | "unknown";
export type Requirement =
  | "identify_sender"
  | "opt_out"
  | "postal_address"
  | "address_source"
  | "ad_notice";
export type SuppressionKind = "email" | "domain" | "organization" | "contact";
export type ActivityKind =
  | "created"
  | "status_change"
  | "note"
  | "application_submitted"
  | "message_sent_manually"
  | "reply_received"
  | "interview"
  | "follow_up_due"
  | "resume_prepared";

export interface ChannelEligibility {
  channel_id: number;
  /** Whose channel it is. Two people can have the same name. */
  contact_id: number | null;
  contact_name: string | null;
  contact_role: string | null;
  /** This person counts as on the do-not-contact list. */
  do_not_contact: boolean;
  /** Set when the entry is on somebody they can be, and not on them. */
  do_not_contact_reason: string | null;
  channel_type: ChannelType;
  value: string;
  source_url: string;
  /** Order in which to write. Job and research prospects have one rank for everything. */
  rank: number;
  rank_label: string;
  status: EligibilityStatus;
  form: "email" | "application_page" | "none";
  reasons: string[];
  requirements: Requirement[];
  open_draft_id: number | null;
  is_demo: boolean;
}

/** Somebody who was found without a published way to reach them. */
export interface PersonWithoutAddress {
  name: string;
  role: string | null;
  source_url: string | null;
  rank: number;
  rank_label: string;
  do_not_contact: boolean;
  do_not_contact_reason: string | null;
}

/** The draft or waiting run to finish before another message can be written there. */
export interface OpenMessage {
  reason: string;
  draft_id: number | null;
  run_id: number | null;
}

export interface Eligibility {
  prospect_id: number;
  purpose: OutreachPurpose;
  status: EligibilityStatus;
  reasons: string[];
  checked_at: string;
  channels: ChannelEligibility[];
  suggested_channel_id: number | null;
  /** The name in the greeting of a message to the suggested channel. */
  greets: string | null;
  people: PersonWithoutAddress[];
  /** Only for startups and professors. It may belong to another prospect at the same place. */
  open_message: OpenMessage | null;
}

export interface ResumeChoice {
  id: number;
  version: number;
  language: ResumeLanguage;
}

/** Lists leave out what needs the facts and files: the choices, the problem and the PDF to add. */
export interface Draft {
  id: number;
  prospect_id: number;
  prospect_kind: ProspectKind;
  prospect_title: string;
  organization_name: string | null;
  campaign_id: number;
  campaign_name: string;
  contact_channel_id: number | null;
  research_run_id: number | null;
  origin: "template" | "claude";
  purpose: OutreachPurpose;
  recipient: string;
  recipient_name: string | null;
  subject: string;
  body: string;
  closing: string;
  resume_id: number | null;
  /** Empty unless a résumé can be attached. A chosen one that was changed since is missing. */
  resume_choices: ResumeChoice[];
  /** Why the chosen résumé cannot go out as it is. */
  resume_problem: string | null;
  /** The file to add by hand on the page of a startup or professor. */
  pdf_to_add: ResumeChoice | null;
  status: DraftStatus;
  language: string;
  evidence_ids: number[];
  requirements: Requirement[];
  /** Sentences the user must confirm before approving. */
  warnings: string[];
  created_at: string;
  updated_at: string;
  approved_at: string | null;
  exported_at: string | null;
  sent_at: string | null;
  is_demo: boolean;
}

export interface DraftExport {
  recipient: string;
  subject: string;
  text: string;
  is_email: boolean;
}

export interface DraftQuery {
  prospect_id?: number;
  status?: DraftStatus[];
  sent?: boolean | "";
  include_demo?: boolean;
}

export interface CountryRule {
  organizational: RuleOutcome;
  named: RuleOutcome;
  requirements: Requirement[];
  company_register: "companies_house" | null;
  note: string;
}

export interface RuleRow {
  country: string;
  country_name: string;
  default: CountryRule | null;
  sources: string[];
  override: CountryRule | null;
  effective: CountryRule | null;
}

export interface OutreachRules {
  reviewed: string;
  client_cooldown_days: number;
  direct_cooldown_days: number;
  outcomes: Record<RuleOutcome, string>;
  requirements: Record<Requirement, string>;
  rules: RuleRow[];
}

export interface SuppressionEntry {
  id: number;
  kind: SuppressionKind;
  value: string;
  label: string;
  reason: string | null;
  expires_at: string | null;
  created_at: string;
}

export interface TrackerRow {
  prospect_id: number;
  kind: ProspectKind;
  title: string;
  organization_name: string | null;
  campaign_id: number;
  campaign_name: string;
  status: ProspectStatus;
  eligibility_status: EligibilityStatus;
  follow_up_at: string | null;
  overdue: boolean;
  sent_at: string | null;
  last_activity: {
    kind: ActivityKind;
    label: string;
    description: string | null;
    occurred_at: string;
  } | null;
  is_demo: boolean;
}

export interface Funnel {
  found: number;
  shortlisted: number;
  reached: number;
  replied: number;
  interviewed: number;
  offers: number;
}

export interface Analytics {
  total: Funnel;
  by_campaign: (Funnel & { name: string; campaign_id: number | null })[];
  by_source: (Funnel & { name: string })[];
  by_status: Record<string, number>;
  drafts: Record<string, number>;
  weekly: { week_start: string; sent: number; replies: number }[];
  follow_ups_due: number;
  notes: string[];
}

/** Query string from an object. Empty values are left out; arrays repeat the key. */
export function queryString(query: object): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) value.forEach((item) => params.append(key, String(item)));
    else params.set(key, String(value));
  }
  return params.size ? `?${params}` : "";
}

/** Fetches a file with the required header and saves it through the browser. */
export async function download(path: string, method: "GET" | "POST" = "GET"): Promise<string> {
  const response = await fetch(path, {
    method,
    headers: { "X-ProspectAI-Request": "1" },
    credentials: "omit",
  });
  if (!response.ok) {
    const body = await response.json().catch(() => undefined);
    const detail = body && typeof body === "object" && "detail" in body ? body.detail : body;
    throw new ApiError(response.status, messageFrom(detail, response.status), detail);
  }
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? "prospectai-export";
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return name;
}

export type FactKind = "job" | "project" | "education" | "certification" | "other";
export type FactSource = "cv" | "github" | "portfolio" | "manual";
export type FactStatus = "suggested" | "approved" | "rejected";

export interface FactStatement {
  id: number;
  entry_id: number;
  text: string;
  technologies: string[];
  source: FactSource;
  source_ref: string | null;
  source_excerpt: string | null;
  status: FactStatus;
  edited: boolean;
  sort_order: number;
  is_demo: boolean;
}

export interface FactEntry {
  id: number;
  kind: FactKind;
  title: string;
  organization: string | null;
  location: string | null;
  dates_text: string | null;
  url: string | null;
  technologies: string[];
  source: FactSource;
  source_ref: string | null;
  status: FactStatus;
  edited: boolean;
  sort_order: number;
  is_demo: boolean;
  statements: FactStatement[];
}

export interface EntryInput {
  kind?: FactKind;
  title?: string;
  organization?: string | null;
  location?: string | null;
  dates_text?: string | null;
  url?: string | null;
  technologies?: string[];
}

export interface FactImportResult {
  entries_added: number;
  statements_added: number;
  skipped: number;
  stopped_at_limit: boolean;
  reset_at: string | null;
}

export interface GithubRepo {
  name: string;
  description: string | null;
  url: string;
  language: string | null;
  fork: boolean;
  archived: boolean;
  pushed_at: string;
}

export interface ResumeTemplateInfo {
  files: string[];
  main: string;
  uploaded_at: string;
}

export interface ResumeTemplateCheck {
  ok: boolean;
  blocks: string[];
  problems: { line: number | null; message: string }[];
}

export type ResumeEngine = "pdflatex" | "xelatex" | "lualatex";

export interface ResumeSettings {
  engine: ResumeEngine;
  engine_path: string | null;
  engine_found: boolean;
  page_limit: number;
  section_titles: Record<string, Record<string, string>>;
}

export type ResumeSettingsInput = Omit<ResumeSettings, "engine_found">;

export type ResumeLanguage = "en" | "fr" | "de";
export type ResumeStatus = "draft" | "approved" | "prepared" | "discarded";
export type ResumeOrigin = "claude" | "user";

export interface ResumeBullet {
  text: string;
  statement_ids: number[];
  origin: ResumeOrigin;
}

export interface ResumeContent {
  summary: { text: string; statement_ids: number[]; origin: ResumeOrigin } | null;
  entries: { entry_id: number; bullets: ResumeBullet[] }[];
  skills: string[];
  coverage: { requirement_id: number | string; statement_ids: number[]; status: "covered" | "partial" | "gap" }[];
}

/** entry_id and bullet_index are null for the summary; bullet_index is null for a whole entry. */
export type ResumeFlag =
  | { entry_id: number | null; bullet_index: number | null; kind: "number" | "technology"; value: string }
  | { entry_id: number | null; bullet_index: number | null; kind: "stale_fact"; value: number }
  | { kind: "skill"; value: string }
  | { kind: "build"; message: string; log?: string };

/** entry_id and bullet_index are null for the summary's verdict. */
export interface ResumeVerdict {
  entry_id: number | null;
  bullet_index: number | null;
  verdict: "supported" | "overstated" | "unsupported";
  reason: string;
}

export interface Resume {
  id: number;
  prospect_id: number;
  kind: ProspectKind | null;
  title: string;
  organization: string | null;
  version: number;
  language: ResumeLanguage;
  status: ResumeStatus;
  snapshot: { method: string; fetched_at: string; needs_confirmation: boolean } | null;
  requirements: { kind: string; text: string }[];
  selection: { entry_ids: number[]; statement_ids: number[] };
  content: ResumeContent | null;
  flags: ResumeFlag[];
  review: { content_version: number; verdicts: ResumeVerdict[] } | null;
  writer_run_id: number | null;
  reviewer_run_id: number | null;
  /** Files of the last build: the .tex is kept when a build fails; the PDF only while prepared. */
  outputs: { tex: boolean; pdf: boolean };
  pdf_pages: number | null;
  prepared_at: string | null;
  is_demo: boolean;
}

export interface ResumeUpdate {
  language?: ResumeLanguage;
  selection?: { entry_ids: number[]; statement_ids: number[] };
  content?: ResumeContent;
  confirm_open?: boolean;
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
  runs: (query: RunQuery = {}) =>
    request<ResearchRun[]>(`/api/research/runs${queryString(query)}`),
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
  prospects: (query: ProspectQuery = {}) =>
    request<{ items: ProspectRow[]; total: number }>(`/api/prospects${queryString(query)}`),
  prospectFilters: () => request<ProspectFilterOptions>("/api/prospects/filters"),
  prospect: (id: number) => request<ProspectDetail>(`/api/prospects/${id}`),
  updateProspect: (id: number, data: { status?: ProspectStatus; notes?: string }) =>
    request<ProspectDetail>(`/api/prospects/${id}`, json("PATCH", data)),
  bulkStatus: (ids: number[], status: ProspectStatus) =>
    request<{ updated: number }>("/api/prospects/bulk-status", json("POST", { ids, status })),
  exportProspects: (format: "csv" | "json", query: ProspectQuery = {}) => {
    const { limit: _limit, offset: _offset, ...filters } = query;
    return download(`/api/exports/prospects.${format}${queryString(filters)}`);
  },

  scoringCriteria: () => request<ScoringCriterion[]>("/api/campaigns/scoring"),
  campaigns: () => request<Campaign[]>("/api/campaigns"),
  campaign: (id: number) => request<Campaign>(`/api/campaigns/${id}`),
  createCampaign: (data: CampaignInput) =>
    request<Campaign>("/api/campaigns", json("POST", data)),
  updateCampaign: (id: number, data: CampaignInput) =>
    request<Campaign>(`/api/campaigns/${id}`, json("PATCH", data)),
  deleteCampaign: (id: number) => request<void>(`/api/campaigns/${id}`, { method: "DELETE" }),
  rescoreCampaign: (id: number) =>
    request<{ scored: number }>(`/api/campaigns/${id}/rescore`, { method: "POST" }),

  evidence: (query: EvidenceQuery = {}) =>
    request<{ items: EvidenceRow[]; total: number }>(`/api/evidence${queryString(query)}`),

  eligibility: (prospectId: number) =>
    request<Eligibility>(`/api/outreach/prospects/${prospectId}/eligibility`),
  outreachRules: () => request<OutreachRules>("/api/outreach/rules"),
  setRule: (country: string, rule: CountryRule) =>
    request<OutreachRules>(`/api/outreach/rules/${encodeURIComponent(country)}`, json("PUT", rule)),
  resetRule: (country: string) =>
    request<OutreachRules>(`/api/outreach/rules/${encodeURIComponent(country)}`, {
      method: "DELETE",
    }),
  setCooldowns: (data: { client_cooldown_days: number; direct_cooldown_days: number }) =>
    request<OutreachRules>("/api/outreach/settings", json("PUT", data)),
  suppression: () => request<SuppressionEntry[]>("/api/outreach/suppression"),
  addSuppression: (data: {
    kind: SuppressionKind;
    value: string;
    reason?: string | null;
    expires_at?: string | null;
  }) => request<SuppressionEntry>("/api/outreach/suppression", json("POST", data)),
  removeSuppression: (id: number) =>
    request<void>(`/api/outreach/suppression/${id}`, { method: "DELETE" }),

  drafts: (query: DraftQuery = {}) => request<Draft[]>(`/api/drafts${queryString(query)}`),
  draft: (id: number) => request<Draft>(`/api/drafts/${id}`),
  createDraft: (prospectId: number, channelId: number) =>
    request<Draft>("/api/drafts", json("POST", { prospect_id: prospectId, channel_id: channelId })),
  createClaudeDraft: (prospectId: number, channelId: number, mode: ClaudeMode) =>
    request<{ run_id: number }>(
      "/api/drafts/claude",
      json("POST", { prospect_id: prospectId, channel_id: channelId, mode }),
    ),
  /**
   * `updated_at` is the version that the user saw: saving and approving are refused (409) when the
   * draft was changed since. Without `resume_id` the résumé stays as it is; null means no résumé.
   */
  updateDraft: (
    id: number,
    data: { updated_at: string; subject?: string; body?: string; resume_id?: number | null },
  ) => request<Draft>(`/api/drafts/${id}`, json("PATCH", data)),
  approveDraft: (id: number, updatedAt: string, confirmWarnings = false) =>
    request<Draft>(
      `/api/drafts/${id}/approve`,
      json("POST", { updated_at: updatedAt, ...(confirmWarnings && { confirm_warnings: true }) }),
    ),
  exportDraft: (id: number) => request<DraftExport>(`/api/drafts/${id}/export`, { method: "POST" }),
  downloadEml: (id: number) => download(`/api/drafts/${id}/export.eml`, "POST"),
  markSent: (id: number, sentAt?: string) =>
    request<Draft>(`/api/drafts/${id}/sent`, json("POST", sentAt ? { sent_at: sentAt } : {})),
  discardDraft: (id: number) => request<Draft>(`/api/drafts/${id}/discard`, { method: "POST" }),

  tracker: (query: { campaign_id?: number | ""; status?: ProspectStatus[]; include_demo?: boolean } = {}) =>
    request<TrackerRow[]>(`/api/tracker${queryString(query)}`),
  addActivity: (
    prospectId: number,
    data: {
      kind: ActivityKind;
      description?: string | null;
      occurred_at?: string | null;
      resume_id?: number | null;
    },
  ) => request<Activity>(`/api/prospects/${prospectId}/activities`, json("POST", data)),
  setFollowUp: (prospectId: number, followUpAt: string | null) =>
    request<void>(`/api/prospects/${prospectId}/follow-up`, json("PUT", { follow_up_at: followUpAt })),
  analytics: (includeDemo = false) =>
    request<Analytics>(`/api/analytics${queryString({ include_demo: includeDemo || "" })}`),

  facts: () => request<FactEntry[]>("/api/facts"),
  addEntry: (data: EntryInput & { kind: FactKind; title: string }) =>
    request<FactEntry>("/api/facts/entries", json("POST", data)),
  updateEntry: (id: number, data: EntryInput) =>
    request<FactEntry>(`/api/facts/entries/${id}`, json("PATCH", data)),
  deleteEntry: (id: number) => request<void>(`/api/facts/entries/${id}`, { method: "DELETE" }),
  addStatement: (entryId: number, text: string) =>
    request<FactStatement>(`/api/facts/entries/${entryId}/statements`, json("POST", { text })),
  updateStatement: (id: number, text: string, technologies?: string[]) =>
    request<FactStatement>(
      `/api/facts/statements/${id}`,
      json("PATCH", technologies ? { text, technologies } : { text }),
    ),
  deleteStatement: (id: number) =>
    request<void>(`/api/facts/statements/${id}`, { method: "DELETE" }),
  setFactStatus: (kind: "entries" | "statements", id: number, status: "approved" | "rejected") =>
    request<FactEntry | FactStatement>(
      `/api/facts/${kind}/${id}/${status === "approved" ? "approve" : "reject"}`,
      { method: "POST" },
    ),
  importCvFacts: () => request<FactImportResult>("/api/facts/import/cv", { method: "POST" }),
  listGithubRepos: (username: string) =>
    request<{ repos: GithubRepo[]; allowance: { remaining: number | null; reset_at: string | null } }>(
      "/api/facts/import/github/list",
      json("POST", { username }),
    ),
  importGithub: (username: string, repos: string[]) =>
    request<FactImportResult>("/api/facts/import/github", json("POST", { username, repos })),
  importPortfolio: (url: string, text: string) =>
    request<FactImportResult>("/api/facts/import/portfolio", json("POST", { url, text })),

  resumeTemplate: () => request<ResumeTemplateInfo | null>("/api/resume/template"),
  uploadResumeTemplate: (files: File[]) => {
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    return request<{ template: ResumeTemplateInfo; check: ResumeTemplateCheck }>(
      "/api/resume/template",
      { method: "PUT", body: form },
    );
  },
  deleteResumeTemplate: () => request<void>("/api/resume/template", { method: "DELETE" }),
  checkResumeTemplate: () => request<ResumeTemplateCheck>("/api/resume/template/check"),
  resumeSnippet: () => request<{ snippet: string }>("/api/resume/template/snippet"),
  resumeSettings: () => request<ResumeSettings>("/api/resume/settings"),
  saveResumeSettings: (data: ResumeSettingsInput) =>
    request<ResumeSettings>("/api/resume/settings", json("PUT", data)),

  startResume: (prospectId: number) =>
    request<Resume>(`/api/prospects/${prospectId}/resumes`, { method: "POST" }),
  resumes: (query: { prospect_id?: number; status?: ResumeStatus | "" } = {}) =>
    request<Resume[]>(`/api/resumes${queryString(query)}`),
  resume: (id: number) => request<Resume>(`/api/resumes/${id}`),
  updateResume: (id: number, data: ResumeUpdate) =>
    request<Resume>(`/api/resumes/${id}`, json("PATCH", data)),
  writeResume: (id: number, mode: ClaudeMode) =>
    request<{ run_id: number }>(`/api/resumes/${id}/write`, json("POST", { mode })),
  reviewResume: (id: number, mode: ClaudeMode) =>
    request<{ run_id: number }>(`/api/resumes/${id}/review`, json("POST", { mode })),
  approveResume: (id: number) => request<Resume>(`/api/resumes/${id}/approve`, { method: "POST" }),
  buildResume: (id: number) => request<Resume>(`/api/resumes/${id}/build`, { method: "POST" }),
  discardResume: (id: number) => request<Resume>(`/api/resumes/${id}/discard`, { method: "POST" }),
};
