import { useEffect, useState } from "react";
import { ExternalLink, formatDate } from "@/components/research";
import { Button } from "@/components/ui/button";
import { Alert, Badge, Input, Label } from "@/components/ui/form";
import { api, type CordisStatus, type SourceStatus } from "@/lib/api";

type Message = { kind: "info" | "error"; text: string } | null;

const PERIOD_LABEL = { day: "today", month: "this month", total: "in total" } as const;

function SourceRow({ source, onChange }: { source: SourceStatus; onChange: (m: Message) => void }) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [cap, setCap] = useState(source.max_requests_per_period?.toString() ?? "");
  const [balance, setBalance] = useState<string | null>(null);
  const credentialsSet = source.credentials.every((c) => c.is_set);
  const needsCredentials = source.credentials.length > 0 && !source.credentials_optional;
  const capValue = cap.trim() === "" ? null : Number(cap);
  const capValid = capValue === null || (Number.isInteger(capValue) && capValue >= 0);

  const run = async (action: () => Promise<unknown>, done: string) => {
    try {
      await action();
      onChange({ kind: "info", text: done });
    } catch (e) {
      onChange({ kind: "error", text: (e as Error).message });
    }
  };

  const toggle = () =>
    run(
      () => api.updateSource(source.id, { enabled: !source.enabled, max_requests_per_period: capValue }),
      `${source.name} turned ${source.enabled ? "off" : "on"}.`,
    );
  const saveCap = () =>
    run(
      () => api.updateSource(source.id, { enabled: source.enabled, max_requests_per_period: capValue }),
      `Limit for ${source.name} saved.`,
    );
  const saveCredentials = () =>
    run(async () => {
      await api.setCredentials(source.id, values);
      setValues({});
    }, "Saved to your operating system keychain.");
  const removeCredentials = () =>
    run(() => api.deleteCredentials(source.id), `${source.name} credentials removed.`);
  const checkBalance = async () => {
    try {
      const result = await api.sourceBalance(source.id);
      setBalance(result.detail);
    } catch (e) {
      setBalance((e as Error).message);
    }
  };

  const filled = source.credentials.every((c) => (values[c.name] ?? "").trim().length > 0);

  return (
    <div className="space-y-2 rounded-md border p-3" data-testid={`source-${source.id}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-medium">{source.name}</span>
        <span className="flex flex-wrap items-center gap-2">
          {source.credentials.length > 0 && (
            <Badge variant={credentialsSet ? "default" : "outline"}>
              {credentialsSet ? "Key stored" : source.credentials_optional ? "No key (optional)" : "No key"}
            </Badge>
          )}
          {source.available ? (
            <Button
              type="button"
              size="sm"
              variant={source.enabled ? "default" : "outline"}
              aria-pressed={source.enabled}
              aria-label={`${source.enabled ? "Turn off" : "Turn on"} ${source.name}`}
              disabled={!source.enabled && needsCredentials && !credentialsSet}
              onClick={toggle}
            >
              {source.enabled ? "On" : "Off"}
            </Button>
          ) : (
            <Badge variant="warning">Not supported</Badge>
          )}
        </span>
      </div>
      <p className="text-sm text-muted-foreground">{source.purpose}</p>
      {!source.available && source.unavailable_reason && (
        <Alert variant="warning">{source.unavailable_reason}</Alert>
      )}
      {source.available && (
        <>
          <p className="text-xs text-muted-foreground">
            <span className="font-medium">What it receives:</span> {source.sends}
          </p>
          <p className="text-xs text-muted-foreground">
            <span className="font-medium">Limits:</span> {source.limits}{" "}
            <ExternalLink href={source.docs_url}>Official documentation</ExternalLink>
          </p>
          <p className="text-xs">
            Used {source.usage.request_count} {source.usage.request_count === 1 ? "time" : "times"}{" "}
            {PERIOD_LABEL[source.usage.period]}
            {source.usage.period !== "total" && ` (since ${formatDate(source.usage.period_start)})`}.
          </p>
          {source.usage.blocked_reason && <Alert variant="warning">{source.usage.blocked_reason}</Alert>}
          {source.keychain_error && <Alert variant="error">{source.keychain_error}</Alert>}
          <div className="flex flex-wrap items-end gap-2">
            <div className="space-y-1">
              <Label htmlFor={`cap-${source.id}`}>Your own limit {PERIOD_LABEL[source.usage.period]}</Label>
              <Input
                id={`cap-${source.id}`}
                inputMode="numeric"
                className="w-32"
                placeholder="No limit"
                value={cap}
                onChange={(e) => setCap(e.target.value)}
              />
            </div>
            <Button type="button" variant="outline" size="sm" onClick={saveCap} disabled={!capValid}>
              Save limit
            </Button>
            {(source.id === "hunter" || source.id === "verifalia") && credentialsSet && (
              <Button type="button" variant="ghost" size="sm" onClick={checkBalance}>
                Check free allowance
              </Button>
            )}
          </div>
          {balance && <p className="text-xs">{balance}</p>}
          {source.credentials.length > 0 && (
            <div className="flex flex-wrap items-end gap-2">
              {source.credentials.map((field) => (
                <div key={field.name} className="space-y-1">
                  <Label htmlFor={`${source.id}-${field.name}`}>{field.label}</Label>
                  <Input
                    id={`${source.id}-${field.name}`}
                    type={field.name === "username" ? "text" : "password"}
                    autoComplete="off"
                    value={values[field.name] ?? ""}
                    onChange={(e) => setValues({ ...values, [field.name]: e.target.value })}
                  />
                </div>
              ))}
              <Button type="button" variant="outline" size="sm" onClick={saveCredentials} disabled={!filled}>
                Save
              </Button>
              {source.credentials.some((c) => c.is_set) && (
                <Button type="button" variant="ghost" size="sm" onClick={removeCredentials}>
                  Remove
                </Button>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}

export function SourcesPanel({ kind }: { kind?: SourceStatus["kind"] }) {
  const [sources, setSources] = useState<SourceStatus[]>([]);
  const [message, setMessage] = useState<Message>(null);

  const load = () =>
    api
      .sources()
      .then(setSources)
      .catch((e: Error) => setMessage({ kind: "error", text: e.message }));
  useEffect(() => {
    load();
  }, []);

  const onChange = (m: Message) => {
    setMessage(m);
    load();
  };

  return (
    <div className="space-y-3">
      <Alert variant="warning">
        Every source is off until you turn it on. ProspectAI asks each provider how much of its free
        allowance is left before it spends any, and stops when it is used up. Keys go to your
        operating system keychain, never into files.
      </Alert>
      {message && <Alert variant={message.kind}>{message.text}</Alert>}
      {sources
        .filter((s) => !kind || s.kind === kind)
        .map((s) => (
          <SourceRow key={s.id} source={s} onChange={onChange} />
        ))}
    </div>
  );
}

export function CordisPanel() {
  const [status, setStatus] = useState<CordisStatus | null>(null);
  const [message, setMessage] = useState<Message>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.cordis().then(setStatus).catch((e: Error) => setMessage({ kind: "error", text: e.message }));
  }, []);

  const index = async () => {
    setBusy(true);
    try {
      const result = await api.indexCordis();
      setStatus(result);
      setMessage({ kind: "info", text: `Read ${result.projects} projects.` });
    } catch (e) {
      setMessage({ kind: "error", text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };

  if (!status) return null;
  return (
    <div className="space-y-2 text-sm">
      <p>
        The CORDIS website asks automated tools not to download its data files, so ProspectAI never
        does. Download the Horizon Europe projects file (CSV, zip) yourself from{" "}
        <ExternalLink href="https://data.europa.eu/data/datasets/cordis-eu-research-projects-under-horizon-europe-2021-2027">
          data.europa.eu
        </ExternalLink>{" "}
        and put it in this folder:
      </p>
      <p className="break-all font-mono text-xs">{status.imports_folder}</p>
      <p>
        Files found: {status.files.length ? status.files.join(", ") : "none"}.{" "}
        {status.indexed_file
          ? `Loaded ${status.indexed_file}: ${status.projects} projects, ${status.organizations} organizations.`
          : "Nothing loaded yet."}
      </p>
      {message && <Alert variant={message.kind}>{message.text}</Alert>}
      <Button type="button" variant="outline" onClick={index} disabled={busy || status.files.length === 0}>
        {busy ? "Reading…" : "Load newest file"}
      </Button>
    </div>
  );
}
