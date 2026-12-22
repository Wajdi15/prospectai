import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Badge } from "@/components/ui/form";
import { api, type ClaudeCliStatus, type DataLocations } from "@/lib/api";
import { OutreachSettingsCard } from "@/components/OutreachSettingsCard";
import { ResumeSettingsCard } from "@/components/ResumeSettingsCard";
import { ResearchSettingsCard } from "@/components/ResearchSettingsCard";
import { CordisPanel, SourcesPanel } from "@/components/SourcesPanel";

export function SettingsPage() {
  const [locations, setLocations] = useState<DataLocations | null>(null);
  const [cli, setCli] = useState<ClaudeCliStatus | null>(null);
  const [backup, setBackup] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.dataLocations().then(setLocations).catch((e: Error) => setError(e.message));
    api.claudeCli().then(setCli).catch(() => setCli(null));
    // Links such as /settings#outreach open the right section.
    const target = window.location.hash.slice(1);
    if (target) document.getElementById(target)?.scrollIntoView();
  }, []);

  const runBackup = async () => {
    try {
      const result = await api.backup();
      setBackup(`Backup saved: ${result.file}`);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Settings</h1>
      {error && <Alert variant="error">{error}</Alert>}

      <Card>
        <CardHeader>
          <CardTitle>Local data</CardTitle>
          <CardDescription>ProspectAI keeps everything in these folders, outside the source code.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          {locations && (
            <dl className="grid gap-2 sm:grid-cols-[12rem_1fr]">
              <dt className="font-medium">Private data</dt>
              <dd className="break-all font-mono text-xs">{locations.data_root}</dd>
              <dt className="font-medium">Claude exchange folder</dt>
              <dd className="break-all font-mono text-xs">{locations.exchange_root}</dd>
              <dt className="font-medium">Database</dt>
              <dd className="break-all font-mono text-xs">{locations.database_file}</dd>
              <dt className="font-medium">Backups</dt>
              <dd className="break-all font-mono text-xs">{locations.backups_dir}</dd>
            </dl>
          )}
          {locations && <Alert variant="warning">{locations.remote_processing_note}</Alert>}
          <Button variant="outline" onClick={runBackup}>
            Back up database now
          </Button>
          {backup && <Alert>{backup}</Alert>}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Claude Code CLI</CardTitle>
          <CardDescription>Optional. Used only for research runs in Claude Code mode.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          {cli ? (
            <>
              <p>
                <Badge variant={cli.installed ? "default" : "warning"}>
                  {cli.installed ? `Installed ${cli.version ?? ""}` : "Not installed"}
                </Badge>{" "}
                {cli.subscription_type && <Badge variant="outline">{cli.subscription_type} plan</Badge>}
              </p>
              <p className="text-muted-foreground">{cli.note}</p>
              {cli.api_key_in_environment && (
                <Alert variant="warning">
                  ANTHROPIC_API_KEY is set in your environment. ProspectAI removes it before starting
                  the CLI so that API billing is never used.
                </Alert>
              )}
            </>
          ) : (
            <p className="text-muted-foreground">Checking…</p>
          )}
        </CardContent>
      </Card>

      <ResearchSettingsCard />

      <OutreachSettingsCard />

      <ResumeSettingsCard />

      <Card>
        <CardHeader>
          <CardTitle>Public sources</CardTitle>
          <CardDescription>
            Free sources ProspectAI can read itself. Each one is used only when you start it.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <SourcesPanel kind="public_source" />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>CORDIS data file</CardTitle>
          <CardDescription>EU-funded research projects, read from a file on this computer.</CardDescription>
        </CardHeader>
        <CardContent>
          <CordisPanel />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Optional providers</CardTitle>
          <CardDescription>
            Free tiers only. ProspectAI stops when a free allowance is used up and never spends paid
            credits.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <SourcesPanel kind="provider" />
        </CardContent>
      </Card>
    </div>
  );
}
