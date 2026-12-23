import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router";
import { TagInput } from "@/components/TagInput";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Input, Label } from "@/components/ui/form";
import {
  api,
  type CvInfo,
  type Options,
  type Profile,
  type ProfileUpdate,
  type Suggestion,
} from "@/lib/api";
import {
  ClaudeStep,
  CountryStep,
  CvStep,
  DailyStep,
  emptyDraft,
  QualificationsStep,
  SkillsStep,
  TargetsStep,
} from "@/pages/Onboarding";

// Fields that scores depend on: changing one recalculates every score.
const SCORED: (keyof ProfileUpdate)[] = [
  "skills",
  "target_roles",
  "target_industries",
  "services_offered",
  "target_countries",
  "work_authorization",
];

function fullDraft(profile: Profile): ProfileUpdate {
  return {
    ...emptyDraft(profile),
    display_name: profile.display_name,
    headline: profile.headline,
    summary: profile.summary,
    signature: profile.signature,
    postal_address: profile.postal_address,
  };
}

function changedFields(draft: ProfileUpdate, saved: ProfileUpdate): (keyof ProfileUpdate)[] {
  return (Object.keys(draft) as (keyof ProfileUpdate)[]).filter(
    (key) => JSON.stringify(draft[key] ?? null) !== JSON.stringify(saved[key] ?? null),
  );
}

function Section({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: React.ReactNode;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        {description && <CardDescription>{description}</CardDescription>}
      </CardHeader>
      <CardContent className="space-y-4">{children}</CardContent>
    </Card>
  );
}

export function ProfilePage({ profile, onChange }: { profile: Profile; onChange: () => void }) {
  const saved = useMemo(() => fullDraft(profile), [profile]);
  const [draft, setDraft] = useState<ProfileUpdate>(saved);
  const [options, setOptions] = useState<Options | null>(null);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [cv, setCv] = useState<CvInfo | null>(profile.cv);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  useEffect(() => {
    api.options().then(setOptions).catch((e: Error) => setMessage({ kind: "error", text: e.message }));
    api.cvSuggestions().then(setSuggestions).catch(() => setSuggestions([]));
  }, []);
  useEffect(() => setDraft(saved), [saved]);

  const update = (patch: ProfileUpdate) => setDraft((d) => ({ ...d, ...patch }));
  const changed = changedFields(draft, saved);

  const save = async () => {
    setBusy(true);
    try {
      const data = Object.fromEntries(changed.map((key) => [key, draft[key]])) as ProfileUpdate;
      for (const key of ["display_name", "headline", "summary", "postal_address"] as const) {
        if (key in data) data[key] = (data[key] as string | null)?.trim() || null;
      }
      if ("signature" in data) data.signature = data.signature?.trim() ? data.signature : null;
      await api.updateProfile(data);
      const rescored = changed.some((key) => SCORED.includes(key));
      setMessage({
        kind: "info",
        text: rescored ? "Saved. Every score was recalculated." : "Saved.",
      });
      onChange();
    } catch (e) {
      setMessage({ kind: "error", text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };

  const removeCv = async () => {
    if (!window.confirm("Delete your CV file and the text read from it? Your profile stays.")) return;
    try {
      await api.deleteCv();
      setCv(null);
      setSuggestions([]);
      setMessage({ kind: "info", text: "CV deleted." });
      onChange();
    } catch (e) {
      setMessage({ kind: "error", text: (e as Error).message });
    }
  };

  const deleteEverything = async () => {
    const question =
      "Delete your profile, CV and research history from this computer? This cannot be undone. " +
      "Backups you made earlier are not changed: delete them from the backups folder in Settings.";
    if (!window.confirm(question)) return;
    await api.deleteProfile();
    window.location.assign("/onboarding");
  };

  return (
    <div className="space-y-6 pb-20">
      <div>
        <h1 className="text-2xl font-semibold">Profile</h1>
        <p className="text-sm text-muted-foreground">
          Everything here was entered or approved by you. Research tasks share only your skills,
          roles, industries, services and qualifications.
        </p>
      </div>
      {message && <Alert variant={message.kind}>{message.text}</Alert>}

      <Section title="Basics" description="Your display name signs your outreach drafts.">
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="display-name">Display name</Label>
            <Input
              id="display-name"
              value={draft.display_name ?? ""}
              maxLength={120}
              onChange={(e) => update({ display_name: e.target.value })}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="headline">Headline</Label>
            <Input
              id="headline"
              value={draft.headline ?? ""}
              maxLength={200}
              onChange={(e) => update({ headline: e.target.value })}
            />
          </div>
        </div>
        <div className="space-y-2">
          <Label htmlFor="summary">Summary</Label>
          <textarea
            id="summary"
            className="min-h-24 w-full rounded-md border border-input bg-card px-3 py-2 text-sm"
            maxLength={4000}
            value={draft.summary ?? ""}
            onChange={(e) => update({ summary: e.target.value })}
          />
        </div>
        <CountryStep
          value={draft.current_country ?? ""}
          options={options}
          onChange={(current_country) => update({ current_country: current_country || null })}
        />
      </Section>

      <Section
        title="Outreach"
        description="Added by ProspectAI at the end of every draft, exactly as written here. Never sent to Claude."
      >
        <div className="space-y-2">
          <Label htmlFor="signature">Signature</Label>
          <textarea
            id="signature"
            className="min-h-20 w-full rounded-md border border-input bg-card px-3 py-2 text-sm"
            maxLength={1000}
            placeholder={"Alex Example\nBackend engineer · example.com"}
            value={draft.signature ?? ""}
            onChange={(e) => update({ signature: e.target.value })}
          />
          <p className="text-xs text-muted-foreground">
            Leave it empty to sign with your display name.
          </p>
        </div>
        <div className="space-y-2">
          <Label htmlFor="postal-address">Postal address for client messages</Label>
          <Input
            id="postal-address"
            value={draft.postal_address ?? ""}
            maxLength={300}
            onChange={(e) => update({ postal_address: e.target.value })}
          />
          <p className="text-xs text-muted-foreground">
            Some countries' rules require a valid postal address in commercial email (for
            example the United States). A business address or PO box is fine. ProspectAI adds it
            only where a rule requires it.
          </p>
        </div>
      </Section>

      <Section title="CV" description="Stored only on this computer. Never sent to Claude.">
        <CvStep
          cv={cv}
          onUploaded={(info, found) => {
            setCv(info);
            setSuggestions(found);
            onChange();
          }}
          onError={(text) => setMessage({ kind: "error", text })}
        />
        {cv && (
          <Button variant="outline" size="sm" onClick={removeCv}>
            Delete CV
          </Button>
        )}
      </Section>

      <Section
        title="Facts for résumés"
        description="Approved facts about your work are the only source for tailored résumés."
      >
        <Link to="/profile/facts" className="text-sm font-medium underline">
          Facts for résumés
        </Link>
      </Section>

      <Section title="Skills">
        <SkillsStep
          skills={draft.skills ?? []}
          suggestions={suggestions.filter((s) => s.kind === "skill")}
          onChange={(skills) => update({ skills })}
        />
      </Section>

      <Section title="Qualifications">
        <QualificationsStep
          draft={draft}
          suggestions={suggestions.filter((s) => s.kind !== "skill")}
          kinds={options?.qualification_kinds ?? []}
          onChange={(qualifications) => update({ qualifications })}
        />
      </Section>

      <Section
        title="Target countries and work authorization"
        description="Used for the location part of each score. Never guessed and never sent to Claude."
      >
        <TargetsStep draft={draft} options={options} onChange={update} />
      </Section>

      <Section title="What you are looking for">
        <TagInput
          label="Target job roles"
          placeholder="e.g. Backend Engineer"
          values={draft.target_roles ?? []}
          onChange={(target_roles) => update({ target_roles })}
        />
        <TagInput
          label="Industries"
          placeholder="e.g. Health tech"
          values={draft.target_industries ?? []}
          onChange={(target_industries) => update({ target_industries })}
        />
        <TagInput
          label="Services you offer to clients"
          placeholder="e.g. API development"
          values={draft.services_offered ?? []}
          onChange={(services_offered) => update({ services_offered })}
        />
      </Section>

      <Section title="Daily targets">
        <DailyStep draft={draft} onChange={update} />
      </Section>

      <Section title="How you use Claude">
        <ClaudeStep
          value={draft.claude_mode ?? "manual"}
          onChange={(claude_mode) => update({ claude_mode })}
        />
      </Section>

      <Section title="Delete everything" description="Removes your profile, CV, prospects and research history.">
        <Button variant="destructive" onClick={deleteEverything}>
          Delete profile and CV
        </Button>
      </Section>

      <div className="fixed inset-x-0 bottom-0 border-t bg-background/95 px-4 py-3 backdrop-blur">
        <div className="mx-auto flex max-w-5xl items-center justify-end gap-3">
          <span className="text-sm text-muted-foreground" role="status">
            {changed.length ? `${changed.length} unsaved change${changed.length === 1 ? "" : "s"}` : "All changes saved"}
          </span>
          <Button variant="ghost" disabled={!changed.length || busy} onClick={() => setDraft(saved)}>
            Undo
          </Button>
          <Button disabled={!changed.length || busy} onClick={save}>
            Save changes
          </Button>
        </div>
      </div>
    </div>
  );
}
