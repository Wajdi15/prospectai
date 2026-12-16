import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Badge, Input, Label } from "@/components/ui/form";
import { api, type Profile } from "@/lib/api";
import { AUTH_LABELS, MODE_INFO } from "@/pages/Onboarding";

function List({ label, values }: { label: string; values: string[] }) {
  return (
    <div className="space-y-1">
      <dt className="text-sm font-medium">{label}</dt>
      <dd className="flex flex-wrap gap-1">
        {values.length ? values.map((v) => <Badge key={v}>{v}</Badge>) : <span className="text-sm text-muted-foreground">None</span>}
      </dd>
    </div>
  );
}

export function ProfilePage({ profile, onChange }: { profile: Profile; onChange: () => void }) {
  const [name, setName] = useState(profile.display_name ?? "");
  const [headline, setHeadline] = useState(profile.headline ?? "");
  const [message, setMessage] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  const save = async () => {
    try {
      await api.updateProfile({ display_name: name.trim() || null, headline: headline.trim() || null });
      setMessage({ kind: "info", text: "Saved." });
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
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Profile</h1>
      {message && <Alert variant={message.kind}>{message.text}</Alert>}

      <Card>
        <CardHeader>
          <CardTitle>Basics</CardTitle>
          <CardDescription>Used later in outreach drafts. A pseudonym is fine.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="display-name">Display name</Label>
            <Input id="display-name" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="space-y-2">
            <Label htmlFor="headline">Headline</Label>
            <Input id="headline" value={headline} maxLength={200} onChange={(e) => setHeadline(e.target.value)} />
          </div>
          <div>
            <Button onClick={save}>Save</Button>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>What ProspectAI knows about you</CardTitle>
          <CardDescription>Everything here was entered or approved by you.</CardDescription>
        </CardHeader>
        <CardContent>
          <dl className="grid gap-4 sm:grid-cols-2">
            <List label="Current country" values={profile.current_country ? [profile.current_country] : []} />
            <List
              label="Target countries and work authorization"
              values={profile.target_countries.map((c) => `${c}: ${AUTH_LABELS[profile.work_authorization[c] ?? "unknown"]}`)}
            />
            <List label="Skills" values={profile.skills} />
            <List label="Qualifications" values={profile.qualifications.map((q) => `${q.kind}: ${q.text}`)} />
            <List label="Target roles" values={profile.target_roles} />
            <List label="Industries" values={profile.target_industries} />
            <List label="Services offered" values={profile.services_offered} />
            <List label="Claude mode" values={[MODE_INFO[profile.claude_mode].title]} />
            <List
              label="CV"
              values={profile.cv ? [`${profile.cv.original_name} (${Math.round(profile.cv.size_bytes / 1024)} KB)`] : []}
            />
          </dl>
        </CardContent>
      </Card>

      <p className="text-sm text-muted-foreground">
        Editing the other fields on this page arrives in Phase 4. Until then, delete the profile
        and run onboarding again.
      </p>
      <div className="flex flex-wrap gap-2">
        <Button variant="destructive" onClick={deleteEverything}>
          Delete profile and CV
        </Button>
      </div>
    </div>
  );
}
