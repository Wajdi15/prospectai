import { useEffect, useState } from "react";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Badge } from "@/components/ui/form";
import { api, type Profile, type ResearchSummary } from "@/lib/api";
import { MODE_INFO } from "@/pages/Onboarding";

const ROADMAP = [
  { phase: "Phase 3", text: "Public sources (Greenhouse, Lever, OpenAlex, CORDIS, registries) and optional providers" },
  { phase: "Phase 4", text: "Campaigns, scoring with explanations, eligibility checks, filters and exports" },
  { phase: "Phase 5", text: "Individual outreach drafts, application tracking and suppression lists" },
];

export function Dashboard({ profile }: { profile: Profile }) {
  const t = profile.daily_targets;
  const [summary, setSummary] = useState<ResearchSummary | null>(null);

  useEffect(() => {
    api.summary().then(setSummary).catch(() => setSummary(null));
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">
          {profile.display_name ? `Hello, ${profile.display_name}` : "Dashboard"}
        </h1>
        <p className="text-sm text-muted-foreground">
          Targets are goals, not guarantees: results depend on what is published.
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-3">
        {(
          [
            ["Job prospects", "job", t.job],
            ["Potential clients", "client", t.client],
            ["Research prospects", "research", t.research],
          ] as const
        ).map(([label, kind, target]) => (
          <Card key={kind}>
            <CardHeader>
              <CardDescription>{label} found today</CardDescription>
              <CardTitle className="text-3xl tabular-nums">
                {summary ? summary.today[kind] : "–"}
                <span className="text-base font-normal text-muted-foreground"> / {target}</span>
              </CardTitle>
            </CardHeader>
            <CardContent className="text-xs text-muted-foreground">
              {summary ? `${summary.total[kind]} in total` : "Loading…"}
            </CardContent>
          </Card>
        ))}
      </div>

      {summary && summary.demo_prospects > 0 && (
        <Alert variant="warning">
          {summary.demo_prospects} prospects are fictional demo data. Remove them on the Research
          page when you are done exploring.
        </Alert>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Research</CardTitle>
          <CardDescription>How ProspectAI uses Claude</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          <p>
            Default mode: <Badge>{MODE_INFO[profile.claude_mode].title}</Badge>
          </p>
          <p>
            Target countries: {profile.target_countries.join(", ") || "none"} · Skills:{" "}
            {profile.skills.length} · Roles: {profile.target_roles.length}
          </p>
          {summary && summary.runs_waiting > 0 && (
            <p>{summary.runs_waiting} research run(s) are waiting for results.</p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button asChild>
              <Link to="/research">New research run</Link>
            </Button>
            <Button asChild variant="outline">
              <Link to="/prospects">View prospects</Link>
            </Button>
          </div>
        </CardContent>
      </Card>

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
