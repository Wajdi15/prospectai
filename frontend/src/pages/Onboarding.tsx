import { CheckCircle2, Upload } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { TagInput } from "@/components/TagInput";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Badge, Input, Label, Select } from "@/components/ui/form";
import {
  api,
  type ClaudeCliStatus,
  type ClaudeMode,
  type CvInfo,
  type Options,
  type Profile,
  type ProfileUpdate,
  type ProviderStatus,
  type QualificationKind,
  type Suggestion,
  type WorkAuthorization,
} from "@/lib/api";

export const STEPS = [
  { id: "cv", title: "Upload your CV", description: "Optional. The file stays on this computer." },
  { id: "skills", title: "Professional skills", description: "Pick from your CV or add your own." },
  { id: "qualifications", title: "Review qualifications", description: "Only what you tick is saved." },
  { id: "country", title: "Your current country", description: "Where you actually live today." },
  { id: "targets", title: "Target countries", description: "Where you want to work, and your status there." },
  { id: "roles", title: "Roles and industries", description: "What you are looking for." },
  { id: "services", title: "Services for clients", description: "What you can offer as a freelancer." },
  { id: "daily", title: "Daily targets", description: "A goal, not a promise. Results depend on what exists." },
  { id: "claude", title: "Claude execution mode", description: "No API key is ever needed." },
  { id: "providers", title: "Optional free APIs", description: "Skip this unless you already have keys." },
] as const;

type StepId = (typeof STEPS)[number]["id"];

const STEP_FIELDS: Record<StepId, (keyof ProfileUpdate)[]> = {
  cv: [],
  skills: ["skills"],
  qualifications: ["qualifications"],
  country: ["current_country"],
  targets: ["target_countries", "work_authorization"],
  roles: ["target_roles", "target_industries"],
  services: ["services_offered"],
  daily: ["daily_targets"],
  claude: ["claude_mode"],
  providers: [],
};

export const AUTH_LABELS: Record<WorkAuthorization, string> = {
  unknown: "Not specified",
  citizen: "Citizen",
  permanent_resident: "Permanent resident",
  work_permit: "Have a work permit",
  requires_sponsorship: "Need visa sponsorship",
  not_authorized: "Not authorized",
};

export const MODE_INFO: Record<ClaudeMode, { title: string; text: string }> = {
  cowork: {
    title: "Claude Cowork",
    text: "ProspectAI writes task files to a shared folder; Cowork researches and writes JSON results back. Semi-automatic.",
  },
  claude_code: {
    title: "Claude Code CLI",
    text: "ProspectAI runs the official `claude` CLI with your subscription login, restricted tools and time limits.",
  },
  manual: {
    title: "Manual chat",
    text: "Copy a prompt into Claude, then paste the JSON answer back. Always works, no setup.",
  },
};

const emptyDraft = (profile: Profile | null): ProfileUpdate => ({
  skills: profile?.skills ?? [],
  qualifications: profile?.qualifications ?? [],
  current_country: profile?.current_country ?? null,
  target_countries: profile?.target_countries ?? [],
  work_authorization: profile?.work_authorization ?? {},
  target_roles: profile?.target_roles ?? [],
  target_industries: profile?.target_industries ?? [],
  services_offered: profile?.services_offered ?? [],
  daily_targets: profile?.daily_targets ?? { job: 15, client: 10, research: 5 },
  claude_mode: profile?.claude_mode ?? "manual",
});

interface OnboardingProps {
  profile: Profile | null;
  onComplete: (profile: Profile) => void;
}

export function Onboarding({ profile, onComplete }: OnboardingProps) {
  const [stepIndex, setStepIndex] = useState(0);
  const [draft, setDraft] = useState<ProfileUpdate>(() => emptyDraft(profile));
  const [options, setOptions] = useState<Options | null>(null);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [cv, setCv] = useState<CvInfo | null>(profile?.cv ?? null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api.options().then(setOptions).catch((e: Error) => setError(e.message));
    api.cvSuggestions().then(setSuggestions).catch(() => setSuggestions([]));
  }, []);

  const step = STEPS[stepIndex];
  const update = (patch: ProfileUpdate) => setDraft((current) => ({ ...current, ...patch }));
  const canContinue =
    (step.id !== "country" || Boolean(draft.current_country)) &&
    (step.id !== "targets" || (draft.target_countries?.length ?? 0) > 0);

  const next = async () => {
    setError(null);
    setSaving(true);
    try {
      const fields = STEP_FIELDS[step.id];
      if (fields.length > 0) {
        const patch = Object.fromEntries(fields.map((field) => [field, draft[field]]));
        await api.updateProfile(patch as ProfileUpdate);
      }
      if (stepIndex === STEPS.length - 1) {
        onComplete(await api.completeOnboarding());
      } else {
        setStepIndex(stepIndex + 1);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <main className="mx-auto max-w-2xl px-4 py-10">
      <header className="mb-6 space-y-2">
        <p className="text-sm text-muted-foreground">Welcome to ProspectAI</p>
        <h1 className="text-2xl font-semibold">Set up your profile</h1>
        <p className="text-sm text-muted-foreground">
          Everything you enter is stored on this computer only. Nothing is guessed for you.
        </p>
      </header>

      <div className="mb-4 space-y-1">
        <p className="text-sm font-medium" aria-live="polite">
          Step {stepIndex + 1} of {STEPS.length}: {step.title}
        </p>
        <div
          className="h-2 w-full overflow-hidden rounded-full bg-secondary"
          role="progressbar"
          aria-label="Onboarding progress"
          aria-valuemin={1}
          aria-valuemax={STEPS.length}
          aria-valuenow={stepIndex + 1}
        >
          <div
            className="h-full bg-primary transition-all"
            style={{ width: `${((stepIndex + 1) / STEPS.length) * 100}%` }}
          />
        </div>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>{step.title}</CardTitle>
          <CardDescription>{step.description}</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {error && <Alert variant="error">{error}</Alert>}
          {step.id === "cv" && (
            <CvStep cv={cv} onUploaded={(info, found) => { setCv(info); setSuggestions(found); }} onError={setError} />
          )}
          {step.id === "skills" && (
            <SkillsStep
              skills={draft.skills ?? []}
              suggestions={suggestions.filter((s) => s.kind === "skill")}
              onChange={(skills) => update({ skills })}
            />
          )}
          {step.id === "qualifications" && (
            <QualificationsStep
              draft={draft}
              suggestions={suggestions.filter((s) => s.kind !== "skill")}
              kinds={options?.qualification_kinds ?? []}
              onChange={(qualifications) => update({ qualifications })}
            />
          )}
          {step.id === "country" && (
            <CountryStep
              value={draft.current_country ?? ""}
              options={options}
              onChange={(current_country) => update({ current_country: current_country || null })}
            />
          )}
          {step.id === "targets" && <TargetsStep draft={draft} options={options} onChange={update} />}
          {step.id === "roles" && (
            <div className="space-y-6">
              <TagInput
                label="Target job roles"
                placeholder="e.g. Backend Engineer"
                values={draft.target_roles ?? []}
                onChange={(target_roles) => update({ target_roles })}
              />
              <TagInput
                label="Target industries"
                placeholder="e.g. Health tech"
                values={draft.target_industries ?? []}
                onChange={(target_industries) => update({ target_industries })}
              />
            </div>
          )}
          {step.id === "services" && (
            <TagInput
              label="Services you offer"
              placeholder="e.g. API development"
              values={draft.services_offered ?? []}
              onChange={(services_offered) => update({ services_offered })}
            />
          )}
          {step.id === "daily" && <DailyStep draft={draft} onChange={update} />}
          {step.id === "claude" && (
            <ClaudeStep value={draft.claude_mode ?? "manual"} onChange={(claude_mode) => update({ claude_mode })} />
          )}
          {step.id === "providers" && <ProvidersPanel />}
        </CardContent>
        <CardFooter className="justify-between">
          <Button
            variant="ghost"
            onClick={() => setStepIndex(Math.max(0, stepIndex - 1))}
            disabled={stepIndex === 0 || saving}
          >
            Back
          </Button>
          <Button onClick={next} disabled={!canContinue || saving}>
            {stepIndex === STEPS.length - 1 ? "Finish setup" : "Next"}
          </Button>
        </CardFooter>
      </Card>
    </main>
  );
}

function CvStep({
  cv,
  onUploaded,
  onError,
}: {
  cv: CvInfo | null;
  onUploaded: (cv: CvInfo, suggestions: Suggestion[]) => void;
  onError: (message: string) => void;
}) {
  const id = useId();
  const [busy, setBusy] = useState(false);

  const upload = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true);
    try {
      const result = await api.uploadCv(file);
      onUploaded(result.cv, result.suggestions);
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-3">
      <Label htmlFor={id} className="flex cursor-pointer flex-col items-center gap-2 rounded-md border border-dashed p-6 text-center hover:bg-accent">
        <Upload aria-hidden className="size-6" />
        <span>{busy ? "Reading your CV…" : "Choose a PDF or .txt file (max 5 MB)"}</span>
      </Label>
      <input
        id={id}
        type="file"
        accept=".pdf,.txt,application/pdf,text/plain"
        className="sr-only"
        disabled={busy}
        onChange={(event) => upload(event.target.files?.[0])}
      />
      {cv && (
        <Alert>
          <CheckCircle2 aria-hidden className="mr-1 inline size-4" />
          {cv.original_name} uploaded ({Math.round(cv.size_bytes / 1024)} KB). Suggestions are
          ready for the next two steps.
        </Alert>
      )}
      <p className="text-xs text-muted-foreground">
        Skills are matched locally against a fixed list. Your location, nationality and contact
        details are never extracted.
      </p>
    </div>
  );
}

function SkillsStep({
  skills,
  suggestions,
  onChange,
}: {
  skills: string[];
  suggestions: Suggestion[];
  onChange: (skills: string[]) => void;
}) {
  const has = (text: string) => skills.some((s) => s.toLowerCase() === text.toLowerCase());
  return (
    <div className="space-y-4">
      {suggestions.length > 0 && (
        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">Found in your CV (click to add or remove)</legend>
          <div className="flex flex-wrap gap-2">
            {suggestions.map((s) => (
              <Button
                key={s.text}
                type="button"
                size="sm"
                variant={has(s.text) ? "default" : "outline"}
                aria-pressed={has(s.text)}
                title={s.source_line}
                onClick={() =>
                  onChange(has(s.text) ? skills.filter((k) => k.toLowerCase() !== s.text.toLowerCase()) : [...skills, s.text])
                }
              >
                {s.text}
              </Button>
            ))}
          </div>
        </fieldset>
      )}
      <TagInput label="Your skills" placeholder="e.g. Python" values={skills} onChange={onChange} />
    </div>
  );
}

function QualificationsStep({
  draft,
  suggestions,
  kinds,
  onChange,
}: {
  draft: ProfileUpdate;
  suggestions: Suggestion[];
  kinds: QualificationKind[];
  onChange: (qualifications: NonNullable<ProfileUpdate["qualifications"]>) => void;
}) {
  const current = draft.qualifications ?? [];
  const [kind, setKind] = useState<QualificationKind>("education");
  const [text, setText] = useState("");
  const textId = useId();
  const isChosen = (value: string) => current.some((q) => q.text === value);

  const toggle = (s: Suggestion) =>
    onChange(
      isChosen(s.text)
        ? current.filter((q) => q.text !== s.text)
        : [...current, { kind: s.kind as QualificationKind, text: s.text, source: "cv" }],
    );

  return (
    <div className="space-y-5">
      {suggestions.length > 0 ? (
        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">Suggestions from your CV</legend>
          {suggestions.map((s) => (
            <label key={`${s.kind}-${s.text}`} className="flex items-start gap-3 rounded-md border p-3">
              <input type="checkbox" className="mt-1" checked={isChosen(s.text)} onChange={() => toggle(s)} />
              <span className="space-y-1">
                <span className="block text-sm">
                  <Badge variant="outline" className="mr-2">{s.kind}</Badge>
                  {s.text}
                </span>
                <span className="block text-xs text-muted-foreground">From your CV: “{s.source_line}”</span>
              </span>
            </label>
          ))}
        </fieldset>
      ) : (
        <p className="text-sm text-muted-foreground">No CV suggestions. Add qualifications manually below.</p>
      )}

      <div className="space-y-2">
        <Label htmlFor={textId}>Add a qualification</Label>
        <div className="flex flex-col gap-2 sm:flex-row">
          <Select aria-label="Qualification type" value={kind} onChange={(e) => setKind(e.target.value as QualificationKind)} className="sm:w-44">
            {kinds.map((k) => (
              <option key={k} value={k}>{k}</option>
            ))}
          </Select>
          <Input id={textId} value={text} maxLength={300} onChange={(e) => setText(e.target.value)} placeholder="e.g. MSc in Computer Science" />
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              if (text.trim() && !isChosen(text.trim())) onChange([...current, { kind, text: text.trim(), source: "manual" }]);
              setText("");
            }}
          >
            Add
          </Button>
        </div>
      </div>

      {current.filter((q) => q.source === "manual").length > 0 && (
        <ul className="space-y-1 text-sm">
          {current.filter((q) => q.source === "manual").map((q) => (
            <li key={q.text} className="flex items-center justify-between rounded-md border px-3 py-2">
              <span><Badge variant="outline" className="mr-2">{q.kind}</Badge>{q.text}</span>
              <Button variant="ghost" size="sm" onClick={() => onChange(current.filter((x) => x.text !== q.text))}>
                Remove
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function CountryStep({ value, options, onChange }: { value: string; options: Options | null; onChange: (code: string) => void }) {
  const id = useId();
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>Country you currently live in</Label>
      <Select id={id} value={value} required onChange={(e) => onChange(e.target.value)}>
        <option value="">Choose a country…</option>
        {options?.countries.map((c) => (
          <option key={c.code} value={c.code}>{c.name}</option>
        ))}
      </Select>
      <p className="text-xs text-muted-foreground">
        ProspectAI never infers this from your CV, IP address or language. It is used only for
        eligibility checks you can review.
      </p>
    </div>
  );
}

function TargetsStep({ draft, options, onChange }: { draft: ProfileUpdate; options: Options | null; onChange: (patch: ProfileUpdate) => void }) {
  const id = useId();
  const targets = draft.target_countries ?? [];
  const auth = draft.work_authorization ?? {};
  const name = (code: string) => options?.countries.find((c) => c.code === code)?.name ?? code;

  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <Label htmlFor={id}>Add a target country</Label>
        <Select
          id={id}
          value=""
          onChange={(e) => {
            const code = e.target.value;
            if (code && !targets.includes(code)) onChange({ target_countries: [...targets, code] });
          }}
        >
          <option value="">Choose a country…</option>
          {options?.countries.filter((c) => !targets.includes(c.code)).map((c) => (
            <option key={c.code} value={c.code}>{c.name}</option>
          ))}
        </Select>
      </div>
      {targets.length === 0 && <p className="text-sm text-muted-foreground">Add at least one country.</p>}
      <ul className="space-y-2">
        {targets.map((code) => (
          <li key={code} className="flex flex-col gap-2 rounded-md border p-3 sm:flex-row sm:items-center sm:justify-between">
            <span className="text-sm font-medium">{name(code)}</span>
            <div className="flex items-center gap-2">
              <Select
                aria-label={`Work authorization in ${name(code)}`}
                value={auth[code] ?? "unknown"}
                onChange={(e) => onChange({ work_authorization: { ...auth, [code]: e.target.value as WorkAuthorization } })}
                className="sm:w-56"
              >
                {(options?.work_authorization ?? ["unknown"]).map((a) => (
                  <option key={a} value={a}>{AUTH_LABELS[a]}</option>
                ))}
              </Select>
              <Button
                variant="ghost"
                size="sm"
                aria-label={`Remove ${name(code)}`}
                onClick={() => onChange({ target_countries: targets.filter((t) => t !== code) })}
              >
                Remove
              </Button>
            </div>
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted-foreground">
        Work authorization stays “Not specified” unless you choose it. Prospects where eligibility
        is unknown are never marked as ready to contact.
      </p>
    </div>
  );
}

function DailyStep({ draft, onChange }: { draft: ProfileUpdate; onChange: (patch: ProfileUpdate) => void }) {
  const targets = draft.daily_targets ?? { job: 15, client: 10, research: 5 };
  const fields = [
    ["job", "Job prospects"],
    ["client", "Potential clients"],
    ["research", "Research prospects"],
  ] as const;
  return (
    <div className="grid gap-4 sm:grid-cols-3">
      {fields.map(([key, label]) => (
        <div key={key} className="space-y-2">
          <Label htmlFor={`daily-${key}`}>{label}</Label>
          <Input
            id={`daily-${key}`}
            type="number"
            min={0}
            max={200}
            value={targets[key]}
            onChange={(e) =>
              onChange({ daily_targets: { ...targets, [key]: Math.max(0, Math.min(200, Number(e.target.value) || 0)) } })
            }
          />
        </div>
      ))}
      <p className="text-xs text-muted-foreground sm:col-span-3">
        Total: {targets.job + targets.client + targets.research} per day. Claude subscription usage
        limits and the real number of matching openings decide what is actually found.
      </p>
    </div>
  );
}

function ClaudeStep({ value, onChange }: { value: ClaudeMode; onChange: (mode: ClaudeMode) => void }) {
  const [cli, setCli] = useState<ClaudeCliStatus | null>(null);
  useEffect(() => {
    api.claudeCli().then(setCli).catch(() => setCli(null));
  }, []);
  return (
    <fieldset className="space-y-3">
      <legend className="sr-only">Claude execution mode</legend>
      {(Object.keys(MODE_INFO) as ClaudeMode[]).map((mode) => (
        <label key={mode} className={`flex cursor-pointer gap-3 rounded-md border p-4 ${value === mode ? "border-primary bg-accent" : ""}`}>
          <input type="radio" name="claude-mode" value={mode} checked={value === mode} onChange={() => onChange(mode)} className="mt-1" />
          <span className="space-y-1">
            <span className="block font-medium">{MODE_INFO[mode].title}</span>
            <span className="block text-sm text-muted-foreground">{MODE_INFO[mode].text}</span>
            {mode === "claude_code" && cli && (
              <span className="block text-xs">
                <Badge variant={cli.installed && cli.logged_in ? "default" : "warning"}>
                  {cli.installed ? `CLI ${cli.version ?? "found"}` : "CLI not found"}
                </Badge>{" "}
                {cli.note}
              </span>
            )}
          </span>
        </label>
      ))}
      <p className="text-xs text-muted-foreground">
        Research tasks run in Phase 2. Claude processes what you share with it remotely, under your
        own Claude account.
      </p>
    </fieldset>
  );
}

export function ProvidersPanel() {
  const [providers, setProviders] = useState<ProviderStatus[]>([]);
  const [keys, setKeys] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  const load = () => api.providers().then(setProviders).catch((e: Error) => setMessage({ kind: "error", text: e.message }));
  useEffect(() => {
    load();
  }, []);

  const save = async (id: string) => {
    try {
      await api.setProviderKey(id, keys[id] ?? "");
      setKeys({ ...keys, [id]: "" });
      setMessage({ kind: "info", text: "Key saved to your operating system keychain." });
      load();
    } catch (e) {
      setMessage({ kind: "error", text: (e as Error).message });
    }
  };

  const remove = async (id: string) => {
    await api.deleteProviderKey(id).catch(() => undefined);
    load();
  };

  return (
    <div className="space-y-3">
      <Alert variant="warning">
        All providers are disabled by default. Their adapters arrive in Phase 3, after each provider's
        current free quota has been checked. Keys are stored in your OS keychain, never in files.
      </Alert>
      {message && <Alert variant={message.kind}>{message.text}</Alert>}
      {providers.map((p) => (
        <div key={p.id} className="space-y-2 rounded-md border p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-medium">{p.name}</span>
            <span className="flex gap-2">
              <Badge variant={p.configured ? "default" : "outline"}>{p.configured ? "Key stored" : "No key"}</Badge>
              <Badge variant="outline">Disabled</Badge>
            </span>
          </div>
          <p className="text-xs text-muted-foreground">{p.purpose}</p>
          <div className="flex gap-2">
            <Input
              type="password"
              autoComplete="off"
              aria-label={`${p.name} API key`}
              placeholder="API key"
              value={keys[p.id] ?? ""}
              onChange={(e) => setKeys({ ...keys, [p.id]: e.target.value })}
            />
            <Button type="button" variant="outline" onClick={() => save(p.id)} disabled={(keys[p.id] ?? "").length < 8}>
              Save
            </Button>
            {p.configured && (
              <Button type="button" variant="ghost" onClick={() => remove(p.id)}>
                Remove
              </Button>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}
