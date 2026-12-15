import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Badge } from "@/components/ui/form";
import type { Profile } from "@/lib/api";
import { MODE_INFO } from "@/pages/Onboarding";

const ROADMAP = [
  { phase: "Phase 2", text: "Research tasks for Cowork, Claude Code and manual chat, JSON import with evidence" },
  { phase: "Phase 3", text: "Public sources (Greenhouse, Lever, OpenAlex, CORDIS, registries) and optional providers" },
  { phase: "Phase 4", text: "Campaigns, prospects, filters, scoring explanations and exports" },
  { phase: "Phase 5", text: "Individual outreach drafts, application tracking and suppression lists" },
];

export function Dashboard({ profile }: { profile: Profile }) {
  const t = profile.daily_targets;
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">
          {profile.display_name ? `Hello, ${profile.display_name}` : "Dashboard"}
        </h1>
        <p className="text-sm text-muted-foreground">Your profile is set up and stored locally.</p>
      </div>

      <div className="grid gap-4 sm:grid-cols-3">
        {(
          [
            ["Job prospects", t.job],
            ["Potential clients", t.client],
            ["Research prospects", t.research],
          ] as const
        ).map(([label, value]) => (
          <Card key={label}>
            <CardHeader>
              <CardDescription>{label} per day (target)</CardDescription>
              <CardTitle className="text-3xl">{value}</CardTitle>
            </CardHeader>
            <CardContent className="text-xs text-muted-foreground">0 found so far</CardContent>
          </Card>
        ))}
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Research setup</CardTitle>
          <CardDescription>How ProspectAI will use Claude</CardDescription>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          <p>
            Mode: <Badge>{MODE_INFO[profile.claude_mode].title}</Badge>
          </p>
          <p>
            Target countries: {profile.target_countries.join(", ") || "none"} · Skills:{" "}
            {profile.skills.length} · Roles: {profile.target_roles.length}
          </p>
        </CardContent>
      </Card>

      <Alert>
        Research runs are not available yet. This build covers Phase 1 (foundation and
        onboarding). Nothing is searched, scraped or sent.
      </Alert>

      <Card>
        <CardHeader>
          <CardTitle>Coming next</CardTitle>
        </CardHeader>
        <CardContent>
          <ul className="space-y-2 text-sm">
            {ROADMAP.map((item) => (
              <li key={item.phase} className="flex gap-3">
                <Badge variant="outline" className="shrink-0">
                  {item.phase}
                </Badge>
                <span>{item.text}</span>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
    </div>
  );
}
