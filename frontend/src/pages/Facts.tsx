import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { DemoBadge, ExternalLink, formatDateTime } from "@/components/research";
import { TagInput } from "@/components/TagInput";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Badge, Input, Label, Select } from "@/components/ui/form";
import {
  api,
  type FactEntry,
  type FactKind,
  type FactStatement,
  type GithubRepo,
  type FactImportResult,
} from "@/lib/api";
import { cn } from "@/lib/utils";

type Tab = "cv" | "github" | "portfolio" | "manual";
type Note = { kind: "info" | "error"; text: string };

const TABS: { id: Tab; label: string }[] = [
  { id: "cv", label: "CV" },
  { id: "github", label: "GitHub" },
  { id: "portfolio", label: "Portfolio" },
  { id: "manual", label: "By hand" },
];

const KINDS: FactKind[] = ["job", "project", "education", "certification", "other"];

const textArea =
  "min-h-24 w-full rounded-md border border-input bg-card px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

export function importSummary(result: FactImportResult): string {
  let text = `Added ${result.entries_added} facts and ${result.statements_added} statements; skipped ${result.skipped}.`;
  if (result.stopped_at_limit) {
    text = `GitHub's hourly allowance ran out; imported what was fetched. ${text}`;
    if (result.reset_at) text += ` Try again after ${formatDateTime(result.reset_at)}.`;
  }
  return text;
}

const entryLine = (entry: FactEntry) =>
  [entry.title, entry.organization, entry.dates_text].filter(Boolean).join(" · ");

function Source({ source, ref_, excerpt }: { source: string; ref_: string | null; excerpt?: string | null }) {
  return (
    <div className="space-y-1 text-xs text-muted-foreground">
      <p>
        <Badge variant="outline">{source}</Badge>{" "}
        {ref_ && (/^https?:\/\//.test(ref_) ? <ExternalLink href={ref_}>{ref_}</ExternalLink> : ref_)}
      </p>
      {excerpt && <blockquote className="border-l-2 pl-2">{excerpt}</blockquote>}
    </div>
  );
}

function Suggestion({
  title,
  context,
  source,
  sourceRef,
  excerpt,
  demo,
  editor,
  onApprove,
  onReject,
}: {
  title: string;
  demo?: boolean;
  context?: string;
  source: string;
  sourceRef: string | null;
  excerpt?: string | null;
  editor: (done: () => void) => React.ReactNode;
  onApprove: () => void;
  onReject: () => void;
}) {
  const [editing, setEditing] = useState(false);
  return (
    <li className="space-y-2 rounded-md border p-3">
      {editing ? (
        editor(() => setEditing(false))
      ) : (
        <>
          {context && <p className="text-xs text-muted-foreground">Under: {context}</p>}
          <p className="text-sm font-medium">
            {title} {demo && <DemoBadge />}
          </p>
          <Source source={source} ref_={sourceRef} excerpt={excerpt} />
          <div className="flex gap-2">
            <Button size="sm" onClick={onApprove}>
              Approve
            </Button>
            <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
              Edit
            </Button>
            <Button size="sm" variant="ghost" onClick={onReject}>
              Reject
            </Button>
          </div>
        </>
      )}
    </li>
  );
}

function StatementEditor({
  statement,
  onSaved,
  onError,
  done,
}: {
  statement: FactStatement;
  onSaved: () => void;
  onError: (text: string) => void;
  done: () => void;
}) {
  const [text, setText] = useState(statement.text);
  const [technologies, setTechnologies] = useState(statement.technologies);
  const save = async () => {
    try {
      await api.updateStatement(statement.id, text, technologies);
      done();
      onSaved();
    } catch (e) {
      onError((e as Error).message);
    }
  };
  return (
    <div className="space-y-2">
      <Label htmlFor={`statement-${statement.id}`}>Statement</Label>
      <textarea
        id={`statement-${statement.id}`}
        className={textArea}
        maxLength={500}
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <TagInput label="Technologies" values={technologies} onChange={setTechnologies} maxLength={60} />
      <div className="flex gap-2">
        <Button size="sm" disabled={!text.trim()} onClick={save}>
          Save
        </Button>
        <Button size="sm" variant="ghost" onClick={done}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

function EntryEditor({
  entry,
  onSaved,
  onError,
  done,
}: {
  entry: FactEntry;
  onSaved: () => void;
  onError: (text: string) => void;
  done: () => void;
}) {
  const [kind, setKind] = useState<FactKind>(entry.kind);
  const [technologies, setTechnologies] = useState(entry.technologies);
  const [draft, setDraft] = useState({
    title: entry.title,
    organization: entry.organization ?? "",
    dates_text: entry.dates_text ?? "",
    location: entry.location ?? "",
    url: entry.url ?? "",
  });
  const set = (key: keyof typeof draft) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setDraft((d) => ({ ...d, [key]: e.target.value }));
  const save = async () => {
    try {
      await api.updateEntry(entry.id, {
        kind,
        technologies,
        title: draft.title,
        organization: draft.organization || null,
        dates_text: draft.dates_text || null,
        location: draft.location || null,
        url: draft.url || null,
      });
      done();
      onSaved();
    } catch (e) {
      onError((e as Error).message);
    }
  };
  const fields: [keyof typeof draft, string][] = [
    ["title", "Title"],
    ["organization", "Organization"],
    ["dates_text", "Dates"],
    ["location", "Location"],
    ["url", "URL"],
  ];
  return (
    <div className="space-y-2">
      <div className="grid gap-2 sm:grid-cols-2">
        <div className="space-y-1">
          <Label htmlFor={`entry-${entry.id}-kind`}>Kind</Label>
          <Select
            id={`entry-${entry.id}-kind`}
            value={kind}
            onChange={(e) => setKind(e.target.value as FactKind)}
          >
            {KINDS.map((k) => (
              <option key={k} value={k}>
                {k}
              </option>
            ))}
          </Select>
        </div>
        {fields.map(([key, label]) => (
          <div key={key} className="space-y-1">
            <Label htmlFor={`entry-${entry.id}-${key}`}>{label}</Label>
            <Input id={`entry-${entry.id}-${key}`} value={draft[key]} onChange={set(key)} />
          </div>
        ))}
      </div>
      <TagInput label="Technologies" values={technologies} onChange={setTechnologies} maxLength={60} />
      <div className="flex gap-2">
        <Button size="sm" disabled={!draft.title.trim()} onClick={save}>
          Save
        </Button>
        <Button size="sm" variant="ghost" onClick={done}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

function CvTab({ run }: { run: (task: () => Promise<FactImportResult>) => void }) {
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">
        Splits the CV you uploaded on your profile into suggested jobs, education and projects.
        Nothing is used until you approve it.
      </p>
      <Button onClick={() => run(() => api.importCvFacts())}>Import from my CV</Button>
    </div>
  );
}

function GithubTab({
  run,
  onError,
}: {
  run: (task: () => Promise<FactImportResult>) => void;
  onError: (text: string) => void;
}) {
  const [username, setUsername] = useState("");
  const [repos, setRepos] = useState<GithubRepo[] | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());

  const list = async () => {
    try {
      const found = await api.listGithubRepos(username.trim());
      setRepos(found.repos);
      setPicked(new Set(found.repos.filter((r) => !r.fork && !r.archived).map((r) => r.name)));
    } catch (e) {
      setRepos(null);
      onError((e as Error).message);
    }
  };
  const toggle = (name: string) =>
    setPicked((p) => {
      const next = new Set(p);
      if (!next.delete(name)) next.add(name);
      return next;
    });

  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">
        Reads public repositories without a token. GitHub limits how many requests are allowed per
        hour.
      </p>
      <div className="flex items-end gap-2">
        <div className="space-y-1">
          <Label htmlFor="github-username">GitHub username</Label>
          <Input
            id="github-username"
            value={username}
            maxLength={100}
            onChange={(e) => setUsername(e.target.value)}
          />
        </div>
        <Button disabled={!username.trim()} onClick={list}>
          List repositories
        </Button>
      </div>
      {repos && (
        <div className="space-y-2">
          {repos.length === 0 && <p className="text-sm">No public repositories found.</p>}
          <ul className="space-y-1">
            {repos.map((repo) => (
              <li key={repo.name} className="flex items-center gap-2 text-sm">
                <input
                  id={`repo-${repo.name}`}
                  type="checkbox"
                  checked={picked.has(repo.name)}
                  onChange={() => toggle(repo.name)}
                />
                <label htmlFor={`repo-${repo.name}`}>
                  {repo.name}
                  {repo.description ? ` – ${repo.description}` : ""}
                </label>
                {repo.fork && <Badge variant="outline">fork</Badge>}
                {repo.archived && <Badge variant="outline">archived</Badge>}
              </li>
            ))}
          </ul>
          <Button
            disabled={picked.size === 0}
            onClick={() =>
              run(() =>
                api.importGithub(
                  username.trim(),
                  repos.filter((r) => picked.has(r.name)).map((r) => r.name),
                ),
              )
            }
          >
            Import selected
          </Button>
        </div>
      )}
    </div>
  );
}

function PortfolioTab({ run }: { run: (task: () => Promise<FactImportResult>) => void }) {
  const [url, setUrl] = useState("");
  const [text, setText] = useState("");
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">
        Open your portfolio page yourself, copy its text and paste it here. ProspectAI does not
        fetch the page.
      </p>
      <div className="space-y-1">
        <Label htmlFor="portfolio-url">Page URL</Label>
        <Input
          id="portfolio-url"
          value={url}
          placeholder="https://example.com/portfolio"
          onChange={(e) => setUrl(e.target.value)}
        />
      </div>
      <div className="space-y-1">
        <Label htmlFor="portfolio-text">Page text</Label>
        <textarea
          id="portfolio-text"
          className={cn(textArea, "min-h-64")}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </div>
      <Button
        disabled={!url.trim() || !text.trim()}
        onClick={() => run(() => api.importPortfolio(url.trim(), text))}
      >
        Import pasted text
      </Button>
    </div>
  );
}

function ManualTab({
  entries,
  onChanged,
  onError,
}: {
  entries: FactEntry[];
  onChanged: () => void;
  onError: (text: string) => void;
}) {
  const empty = { kind: "job" as FactKind, title: "", organization: "", dates_text: "", location: "", url: "" };
  const [form, setForm] = useState(empty);
  const [entryId, setEntryId] = useState("");
  const [text, setText] = useState("");
  const set = (key: keyof typeof empty) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));
  const usable = entries.filter((e) => e.status !== "rejected");

  const addEntry = async () => {
    try {
      await api.addEntry({
        kind: form.kind,
        title: form.title,
        organization: form.organization || null,
        dates_text: form.dates_text || null,
        location: form.location || null,
        url: form.url || null,
      });
      setForm(empty);
      onChanged();
    } catch (e) {
      onError((e as Error).message);
    }
  };
  const addStatement = async () => {
    try {
      await api.addStatement(Number(entryId), text);
      setText("");
      onChanged();
    } catch (e) {
      onError((e as Error).message);
    }
  };

  const fields: [keyof typeof empty, string][] = [
    ["title", "Title"],
    ["organization", "Organization"],
    ["dates_text", "Dates"],
    ["location", "Location"],
    ["url", "URL"],
  ];
  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <h3 className="text-sm font-semibold">Add an entry</h3>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <Label htmlFor="manual-kind">Kind</Label>
            <Select
              id="manual-kind"
              value={form.kind}
              onChange={(e) => setForm((f) => ({ ...f, kind: e.target.value as FactKind }))}
            >
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {k}
                </option>
              ))}
            </Select>
          </div>
          {fields.map(([key, label]) => (
            <div key={key} className="space-y-1">
              <Label htmlFor={`manual-${key}`}>{label}</Label>
              <Input id={`manual-${key}`} value={form[key]} onChange={set(key)} />
            </div>
          ))}
        </div>
        <Button disabled={!form.title.trim()} onClick={addEntry}>
          Add entry
        </Button>
      </div>
      <div className="space-y-3">
        <h3 className="text-sm font-semibold">Add a statement to an entry</h3>
        <div className="space-y-1">
          <Label htmlFor="manual-entry">Entry</Label>
          <Select id="manual-entry" value={entryId} onChange={(e) => setEntryId(e.target.value)}>
            <option value="">Choose an entry</option>
            {usable.map((e) => (
              <option key={e.id} value={e.id}>
                {entryLine(e)}
              </option>
            ))}
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="manual-statement">Statement</Label>
          <textarea
            id="manual-statement"
            className={textArea}
            maxLength={500}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </div>
        <Button disabled={!entryId || !text.trim()} onClick={addStatement}>
          Add statement
        </Button>
      </div>
    </div>
  );
}

const CITED_WARNING =
  "Résumés that cite it will need fixing before you approve or build them again.";

function FactActions({
  label,
  onEdit,
  onReject,
  onDelete,
}: {
  label: string;
  onEdit: () => void;
  onReject: () => void;
  onDelete: () => void;
}) {
  return (
    <span className="ml-2 inline-flex gap-1">
      <Button size="sm" variant="ghost" aria-label={`Edit ${label}`} onClick={onEdit}>
        Edit
      </Button>
      <Button size="sm" variant="ghost" aria-label={`Reject ${label}`} onClick={onReject}>
        Reject
      </Button>
      <Button size="sm" variant="ghost" aria-label={`Delete ${label}`} onClick={onDelete}>
        Delete
      </Button>
    </span>
  );
}

export function FactsPage() {
  const [tab, setTab] = useState<Tab>("cv");
  const [editing, setEditing] = useState<string | null>(null);
  const [showRejected, setShowRejected] = useState(false);
  const [entries, setEntries] = useState<FactEntry[] | null>(null);
  const [note, setNote] = useState<Note | null>(null);

  const load = useCallback(
    () =>
      api
        .facts()
        .then(setEntries)
        .catch((e: Error) => setNote({ kind: "error", text: e.message })),
    [],
  );
  useEffect(() => {
    load();
  }, [load]);

  const fail = (text: string) => setNote({ kind: "error", text });
  const guard = async (task: () => Promise<unknown>) => {
    try {
      await task();
      setNote(null);
      await load();
    } catch (e) {
      fail((e as Error).message);
    }
  };
  const run = (task: () => Promise<FactImportResult>) => {
    setNote(null);
    task().then(
      async (result) => {
        await load();
        setNote({ kind: "info", text: importSummary(result) });
      },
      (e: Error) => fail(e.message),
    );
  };

  const live = (entries ?? []).filter((e) => e.status !== "rejected");
  const suggestedEntries = live.filter((e) => e.status === "suggested");
  const suggestedStatements = live.flatMap((e) =>
    e.statements.filter((s) => s.status === "suggested").map((s) => ({ entry: e, statement: s })),
  );
  const approved = live.filter((e) => e.status === "approved");
  const nothing = suggestedEntries.length === 0 && suggestedStatements.length === 0;
  const rejectedEntries = (entries ?? []).filter((e) => e.status === "rejected");
  const rejectedStatements = (entries ?? []).flatMap((e) =>
    e.statements.filter((s) => s.status === "rejected").map((s) => ({ entry: e, statement: s })),
  );
  const remove = (kind: "entry" | "statement", id: number, question: string) => {
    if (!window.confirm(`${question} ${CITED_WARNING}`)) return;
    void guard(() => (kind === "entry" ? api.deleteEntry(id) : api.deleteStatement(id)));
  };

  return (
    <div className="space-y-6">
      <div>
        <p className="text-sm">
          <Link to="/profile" className="underline">
            Profile
          </Link>
        </p>
        <h1 className="text-2xl font-semibold">Facts for résumés</h1>
        <p className="text-sm text-muted-foreground">
          Import facts about your work, then approve, edit or reject each suggestion. Only approved
          facts are used in tailored résumés.
        </p>
      </div>
      {note && <Alert variant={note.kind}>{note.text}</Alert>}

      <Card>
        <CardHeader>
          <CardTitle>Import</CardTitle>
          <CardDescription>Imported facts start as suggestions.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div role="tablist" aria-label="Import from" className="flex flex-wrap gap-1">
            {TABS.map((t) => (
              <button
                key={t.id}
                role="tab"
                type="button"
                aria-selected={tab === t.id}
                className={cn(
                  "rounded-md px-3 py-2 text-sm hover:bg-accent",
                  tab === t.id && "bg-accent font-medium",
                )}
                onClick={() => setTab(t.id)}
              >
                {t.label}
              </button>
            ))}
          </div>
          <div role="tabpanel">
            {tab === "cv" && <CvTab run={run} />}
            {tab === "github" && <GithubTab run={run} onError={fail} />}
            {tab === "portfolio" && <PortfolioTab run={run} />}
            {tab === "manual" && (
              <ManualTab entries={entries ?? []} onChanged={load} onError={fail} />
            )}
          </div>
        </CardContent>
      </Card>

      <section aria-labelledby="suggestions-title">
        <Card>
          <CardHeader>
            <CardTitle id="suggestions-title">Suggestions</CardTitle>
            <CardDescription>Check each one against its source before approving.</CardDescription>
          </CardHeader>
          <CardContent>
            {entries && nothing && <p className="text-sm text-muted-foreground">No suggestions.</p>}
            <ul className="space-y-3">
              {suggestedEntries.map((entry) => (
                <Suggestion
                  key={`e${entry.id}`}
                  title={`${entry.kind}: ${entryLine(entry)}`}
                  source={entry.source}
                  sourceRef={entry.source_ref}
                  demo={entry.is_demo}
                  editor={(done) => (
                    <EntryEditor entry={entry} onSaved={load} onError={fail} done={done} />
                  )}
                  onApprove={() => guard(() => api.setFactStatus("entries", entry.id, "approved"))}
                  onReject={() => guard(() => api.setFactStatus("entries", entry.id, "rejected"))}
                />
              ))}
              {suggestedStatements.map(({ entry, statement }) => (
                <Suggestion
                  key={`s${statement.id}`}
                  title={statement.text}
                  context={entryLine(entry)}
                  source={statement.source}
                  sourceRef={statement.source_ref}
                  excerpt={statement.source_excerpt}
                  demo={statement.is_demo}
                  editor={(done) => (
                    <StatementEditor
                      statement={statement}
                      onSaved={load}
                      onError={fail}
                      done={done}
                    />
                  )}
                  onApprove={() =>
                    guard(() => api.setFactStatus("statements", statement.id, "approved"))
                  }
                  onReject={() =>
                    guard(() => api.setFactStatus("statements", statement.id, "rejected"))
                  }
                />
              ))}
            </ul>
          </CardContent>
        </Card>
      </section>

      <section aria-labelledby="facts-title">
        <Card>
          <CardHeader>
            <CardTitle id="facts-title">Your facts</CardTitle>
            <CardDescription>Approved entries with their approved statements.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {entries && approved.length === 0 && (
              <p className="text-sm text-muted-foreground">No approved facts yet.</p>
            )}
            {approved.map((entry) => (
              <div key={entry.id} className="space-y-1">
                {editing === `e${entry.id}` ? (
                  <EntryEditor entry={entry} onSaved={load} onError={fail} done={() => setEditing(null)} />
                ) : (
                  <p className="text-sm font-medium">
                    {entryLine(entry)} <Badge variant="outline">{entry.kind}</Badge>{" "}
                    {entry.is_demo && <DemoBadge />}
                    <FactActions
                      label={`entry ${entry.title}`}
                      onEdit={() => setEditing(`e${entry.id}`)}
                      onReject={() => guard(() => api.setFactStatus("entries", entry.id, "rejected"))}
                      onDelete={() =>
                        remove("entry", entry.id, `Delete “${entry.title}” and all its statements?`)
                      }
                    />
                  </p>
                )}
                <ul className="list-disc space-y-1 pl-5 text-sm">
                  {entry.statements
                    .filter((s) => s.status === "approved")
                    .map((s) => (
                      <li key={s.id}>
                        {editing === `s${s.id}` ? (
                          <StatementEditor
                            statement={s}
                            onSaved={load}
                            onError={fail}
                            done={() => setEditing(null)}
                          />
                        ) : (
                          <>
                            {s.text}
                            <FactActions
                              label={`statement ${s.text}`}
                              onEdit={() => setEditing(`s${s.id}`)}
                              onReject={() => guard(() => api.setFactStatus("statements", s.id, "rejected"))}
                              onDelete={() => remove("statement", s.id, "Delete this fact?")}
                            />
                          </>
                        )}
                      </li>
                    ))}
                </ul>
              </div>
            ))}
            <Button size="sm" variant="outline" onClick={() => setShowRejected((v) => !v)}>
              {showRejected ? "Hide rejected" : "Show rejected"}
            </Button>
          </CardContent>
        </Card>
      </section>

      {showRejected && (
        <section aria-labelledby="rejected-title">
          <Card>
            <CardHeader>
              <CardTitle id="rejected-title">Rejected facts</CardTitle>
              <CardDescription>
                Rejected facts are never used and are not suggested again. Restore one to use it.
              </CardDescription>
            </CardHeader>
            <CardContent>
              {rejectedEntries.length === 0 && rejectedStatements.length === 0 && (
                <p className="text-sm text-muted-foreground">No rejected facts.</p>
              )}
              <ul className="space-y-2 text-sm">
                {rejectedEntries.map((entry) => (
                  <li key={`e${entry.id}`}>
                    {entryLine(entry)} <Badge variant="outline">{entry.kind}</Badge>{" "}
                    <Button
                      size="sm"
                      variant="outline"
                      aria-label={`Restore ${entry.title}`}
                      onClick={() => guard(() => api.setFactStatus("entries", entry.id, "approved"))}
                    >
                      Restore
                    </Button>
                  </li>
                ))}
                {rejectedStatements.map(({ entry, statement }) => (
                  <li key={`s${statement.id}`}>
                    {statement.text}{" "}
                    <span className="text-muted-foreground">({entryLine(entry)})</span>{" "}
                    <Button
                      size="sm"
                      variant="outline"
                      aria-label={`Restore ${statement.text}`}
                      onClick={() =>
                        guard(() => api.setFactStatus("statements", statement.id, "approved"))
                      }
                    >
                      Restore
                    </Button>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </section>
      )}
    </div>
  );
}
