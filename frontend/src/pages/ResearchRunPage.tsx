import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import {
  CopyButton,
  DemoBadge,
  formatDateTime,
  MODE_LABELS,
  RunStatusBadge,
} from "@/components/research";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Badge, Label } from "@/components/ui/form";
import { api, type ClaudeCliStatus, type ResearchRun, type RunPrompt } from "@/lib/api";

const MAX_RESULT_BYTES = 2 * 1024 * 1024;
const POLL_MS = 3000;

function ImportReport({ run }: { run: ResearchRun }) {
  if (!run.import_report?.length) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Import report</CardTitle>
        <CardDescription>
          {run.imported_count} imported, {run.duplicate_count} duplicates, {run.rejected_count}{" "}
          rejected. Rejected items were not saved.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="divide-y text-sm">
          {run.import_report.map((item) => (
            <li key={item.index} className="flex flex-wrap items-start gap-2 py-2">
              <Badge variant={item.outcome === "rejected" ? "warning" : "outline"}>
                {item.outcome}
              </Badge>
              <div className="min-w-0 flex-1">
                <p className="font-medium">
                  {item.prospect_id ? (
                    <Link className="text-primary hover:underline" to={`/prospects/${item.prospect_id}`}>
                      {item.title ?? `Item ${item.index + 1}`}
                    </Link>
                  ) : (
                    (item.title ?? `Item ${item.index + 1}`)
                  )}
                </p>
                {item.reason && <p className="text-muted-foreground">{item.reason}</p>}
                {item.warnings.map((w) => (
                  <p key={w} className="text-muted-foreground">
                    Note: {w}
                  </p>
                ))}
              </div>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

export function ResearchRunPage() {
  const id = Number(useParams().id);
  const [run, setRun] = useState<ResearchRun | null>(null);
  const [prompt, setPrompt] = useState<RunPrompt | null>(null);
  const [cli, setCli] = useState<ClaudeCliStatus | null>(null);
  const [pasted, setPasted] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => api.run(id).then(setRun), [id]);

  useEffect(() => {
    load().catch((e: Error) => setError(e.message));
    api.runPrompt(id).then(setPrompt).catch(() => setPrompt(null));
    api.claudeCli().then(setCli).catch(() => setCli(null));
  }, [id, load]);

  useEffect(() => {
    if (run?.status !== "running") return;
    const timer = setInterval(() => load().catch(() => undefined), POLL_MS);
    return () => clearInterval(timer);
  }, [run?.status, load]);

  const act = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const readFile = async (file: File | undefined) => {
    if (!file) return;
    if (file.size > MAX_RESULT_BYTES) {
      setError("The file is larger than 2 MB.");
      return;
    }
    setPasted(await file.text());
  };

  if (!run) {
    return error ? <Alert variant="error">{error}</Alert> : <p className="text-sm">Loading…</p>;
  }

  const open = run.status === "exported" || run.status === "failed";
  const writer = run.agent === "email_writer";
  const forResume = Boolean(run.resume_id);
  const cliReady = Boolean(cli?.installed && cli.logged_in && cli.auth_method === "claude.ai");

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <Link to="/research" className="text-sm text-primary hover:underline">
          ← All research runs
        </Link>
        <h1 className="flex flex-wrap items-center gap-2 text-2xl font-semibold">
          {writer ? "Draft run" : forResume ? "Résumé run" : "Research run"} #{run.id} <RunStatusBadge status={run.status} />
          {run.is_demo && <DemoBadge />}
        </h1>
        <p className="text-sm text-muted-foreground">
          {MODE_LABELS[run.mode] ?? run.mode} ·{" "}
          {writer ? "Email Writer: one draft" : forResume ? "Résumé Writer: one résumé" : `up to ${run.requested_count} items`} ·{" "}
          {run.position && `position: ${run.position} · `}
          {run.fields.length > 0 && `fields: ${run.fields.join(", ")} · `}created{" "}
          {formatDateTime(run.created_at)}
        </p>
      </div>
      {run.error_message && <Alert variant="error">{run.error_message}</Alert>}
      {error && <Alert variant="error">{error}</Alert>}
      {message && <Alert>{message}</Alert>}

      {open && prompt && run.mode === "cowork" && (
        <Card>
          <CardHeader>
            <CardTitle>1. Run the task in Cowork</CardTitle>
            <CardDescription>
              Give Cowork access to the exchange folder only, never to your private ProspectAI
              data folder.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <p>
              Exchange folder: <code className="break-all text-xs">{prompt.exchange_root}</code>
            </p>
            <p>In Cowork, send:</p>
            <blockquote className="rounded-md border bg-muted px-3 py-2 font-mono text-xs">
              {prompt.cowork_instruction}
            </blockquote>
            <CopyButton text={prompt.cowork_instruction} label="Copy instruction" />
            <p>
              Claude writes <code>{prompt.result_file}</code>. Then click "Check results folder"
              below, or turn on the results watcher in Settings.
            </p>
          </CardContent>
        </Card>
      )}

      {(open || run.status === "running") && run.mode === "claude_code" && (
        <Card>
          <CardHeader>
            <CardTitle>1. Run with Claude Code</CardTitle>
            <CardDescription>
              {writer
                ? "Runs the official claude CLI with your subscription and no tools at all: it only writes text, with a time limit."
                : "Runs the official claude CLI with your subscription: web search and web fetch only, no file or shell access, with a time limit."}{" "}
              This uses your Claude plan's usage.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <p>{cli ? cli.note : "Checking Claude Code…"}</p>
            {run.status === "running" ? (
              <div className="flex items-center gap-3">
                <span role="status">Running… this page updates automatically.</span>
                <Button
                  variant="outline"
                  disabled={busy}
                  onClick={() => act(async () => setRun(await api.cancelRun(run.id)))}
                >
                  Cancel
                </Button>
              </div>
            ) : (
              <Button
                disabled={busy || !cliReady}
                onClick={() => act(async () => setRun(await api.startClaude(run.id)))}
              >
                Run with Claude Code
              </Button>
            )}
          </CardContent>
        </Card>
      )}

      {open && prompt && (
        <Card>
          <CardHeader>
            <CardTitle>{run.mode === "manual" ? "1. Copy the prompt" : "Prompt"}</CardTitle>
            <CardDescription>
              {writer
                ? "Paste it into a Claude chat. No web search is needed. Claude replies with JSON."
                : "Paste it into a Claude chat with web search turned on. Claude replies with JSON."}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <textarea
              aria-label="Research prompt"
              readOnly
              value={prompt.prompt}
              className="h-48 w-full rounded-md border bg-muted p-3 font-mono text-xs"
            />
            <CopyButton text={prompt.prompt} label="Copy prompt" />
          </CardContent>
        </Card>
      )}

      {open && (
        <Card>
          <CardHeader>
            <CardTitle>2. Import the result</CardTitle>
            <CardDescription>
              Paste Claude's reply or choose the JSON file. Everything is validated first.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <Label htmlFor="result">Result JSON</Label>
            <textarea
              id="result"
              value={pasted}
              onChange={(e) => setPasted(e.target.value)}
              placeholder={`{"format": "prospectai.${writer ? "draft" : "research"}_result.v1", ...}`}
              className="h-40 w-full rounded-md border bg-card p-3 font-mono text-xs"
            />
            <div className="flex flex-wrap items-center gap-2">
              <input
                type="file"
                accept="application/json,.json"
                aria-label="Result file"
                className="text-sm"
                onChange={(e) => readFile(e.target.files?.[0])}
              />
              <Button
                disabled={busy || pasted.trim().length < 2}
                onClick={() =>
                  act(async () => {
                    const result = await api.importResult(run.id, pasted);
                    setRun(result.run);
                    setPasted("");
                    setMessage(result.notes ? `Notes from Claude: ${result.notes}` : "Imported.");
                  })
                }
              >
                Import
              </Button>
              {run.mode !== "manual" && (
                <Button
                  variant="outline"
                  disabled={busy}
                  onClick={() =>
                    act(async () => {
                      const outcomes = await api.importFolder();
                      const mine = outcomes.find((o) => o.run_id === run.id);
                      setMessage(mine ? mine.message : "No result file for this run yet.");
                      await load();
                    })
                  }
                >
                  Check results folder
                </Button>
              )}
            </div>
          </CardContent>
        </Card>
      )}

      {open && (
        <Button
          variant="ghost"
          disabled={busy}
          onClick={() => act(async () => setRun(await api.cancelRun(run.id)))}
        >
          Cancel this run
        </Button>
      )}

      {run.draft_id ? (
        <Alert>
          The draft is saved.{" "}
          <Link to={`/drafts/${run.draft_id}`} className="font-medium text-primary hover:underline">
            Review the draft →
          </Link>
        </Alert>
      ) : null}
      {run.resume_id ? (
        <Alert>
          This run belongs to a résumé.{" "}
          <Link to={`/resumes/${run.resume_id}`} className="font-medium text-primary hover:underline">
            Open the résumé →
          </Link>
        </Alert>
      ) : null}
      {!writer && !forResume && <ImportReport run={run} />}
      {run.status === "imported" && !writer && (
        <Link to="/prospects" className="text-sm text-primary hover:underline">
          View prospects →
        </Link>
      )}
    </div>
  );
}
