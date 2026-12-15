import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Input, Label } from "@/components/ui/form";
import { api, type ResearchSettings } from "@/lib/api";

const LIMITS: { key: keyof ResearchSettings; label: string; min: number; max: number }[] = [
  { key: "watch_interval_seconds", label: "Check the results folder every (seconds)", min: 2, max: 3600 },
  { key: "claude_timeout_minutes", label: "Claude Code time limit per run (minutes)", min: 1, max: 120 },
  { key: "claude_max_turns", label: "Claude Code turn limit per run", min: 1, max: 200 },
  { key: "claude_max_runs_per_day", label: "Claude Code runs per day", min: 0, max: 50 },
];

export function ResearchSettingsCard() {
  const [settings, setSettings] = useState<ResearchSettings | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.researchSettings().then(setSettings).catch((e: Error) => setError(e.message));
  }, []);

  if (!settings) return null;

  const save = async () => {
    setError(null);
    try {
      setSettings(await api.updateResearchSettings(settings));
      setMessage("Saved.");
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Research</CardTitle>
        <CardDescription>
          The watcher imports new files from the exchange folder's results/ automatically. Claude
          Code runs only start when you click "Run".
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4 text-sm">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={settings.watch_results}
            onChange={(e) => setSettings({ ...settings, watch_results: e.target.checked })}
          />
          Import new result files automatically
        </label>
        <div className="grid gap-4 sm:grid-cols-2">
          {LIMITS.map(({ key, label, min, max }) => (
            <div key={key} className="space-y-2">
              <Label htmlFor={key}>{label}</Label>
              <Input
                id={key}
                type="number"
                min={min}
                max={max}
                value={Number(settings[key])}
                onChange={(e) => setSettings({ ...settings, [key]: Number(e.target.value) })}
              />
            </div>
          ))}
        </div>
        <Button variant="outline" onClick={save}>
          Save research settings
        </Button>
        {message && <Alert>{message}</Alert>}
        {error && <Alert variant="error">{error}</Alert>}
      </CardContent>
    </Card>
  );
}
