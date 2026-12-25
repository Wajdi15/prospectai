import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { DemoBadge, formatDate, isDirect } from "@/components/research";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Badge, Label, Select } from "@/components/ui/form";
import {
  api,
  download,
  type ClaudeMode,
  type FactEntry,
  type Profile,
  type Resume,
  type ResumeBullet,
  type ResumeContent,
  type ResumeFlag,
  type ResumeLanguage,
  type ResumeStatus,
  type ResumeUpdate,
} from "@/lib/api";

const STATUS_LABELS: Record<ResumeStatus, string> = {
  draft: "Draft",
  approved: "Approved",
  prepared: "Prepared",
  discarded: "Discarded",
};

const LANGUAGE_LABELS: Record<ResumeLanguage, string> = {
  en: "English",
  fr: "French",
  de: "German",
};

export function ResumeStatusBadge({ status }: { status: ResumeStatus }) {
  return <Badge variant={status === "prepared" ? "default" : "outline"}>{STATUS_LABELS[status]}</Badge>;
}

export function ResumesPage() {
  const [items, setItems] = useState<Resume[] | null>(null);
  const [status, setStatus] = useState<ResumeStatus | "">("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .resumes({ status })
      .then(setItems)
      .catch((e: Error) => setError(e.message));
  }, [status]);

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold">Résumés</h1>
        <p className="text-sm text-muted-foreground">
          One tailored résumé per job, startup or professor, built only from your approved facts.
          Start one from a prospect page.
        </p>
      </div>
      {error && <Alert variant="error">{error}</Alert>}
      <div className="flex items-center gap-2">
        <Label htmlFor="resume-status">Status</Label>
        <Select
          id="resume-status"
          className="w-48"
          value={status}
          onChange={(e) => setStatus(e.target.value as ResumeStatus | "")}
        >
          <option value="">All</option>
          {Object.entries(STATUS_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </Select>
      </div>
      {items === null ? (
        <p className="text-sm">Loading…</p>
      ) : items.length === 0 ? (
        <p className="text-sm text-muted-foreground">No résumés yet.</p>
      ) : (
        <ul className="divide-y rounded-md border text-sm">
          {items.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-2 p-3">
              <Link className="font-medium text-primary hover:underline" to={`/resumes/${r.id}`}>
                {r.title}
              </Link>
              {r.organization && <span className="text-muted-foreground">{r.organization}</span>}
              <Badge variant="outline">Version {r.version}</Badge>
              <Badge variant="outline">{LANGUAGE_LABELS[r.language]}</Badge>
              <ResumeStatusBadge status={r.status} />
              {r.pdf_pages !== null && <span>{r.pdf_pages} page(s)</span>}
              {r.is_demo && <DemoBadge />}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const STALE_FACT_TEXT = "This fact was removed or rejected. Remove the bullet or cite another fact.";

type PlacedFlag = Extract<ResumeFlag, { entry_id: number | null }>;

const VERDICT_TEXT = {
  supported: "Supported",
  overstated: "Overstated",
  unsupported: "Unsupported",
} as const;

function SelectionPanel({
  resume,
  entries,
  onSave,
  disabled,
}: {
  resume: Resume;
  entries: FactEntry[];
  onSave: (selection: { entry_ids: number[]; statement_ids: number[] }) => void;
  disabled: boolean;
}) {
  const chosen = new Set(resume.selection.statement_ids);
  // Education and certification entries are shown even without a ticked fact.
  const shown = new Set(resume.selection.entry_ids);
  const isSchool = (e: FactEntry) => e.kind === "education" || e.kind === "certification";
  const save = (statements: Set<number>, schools: Set<number>) =>
    onSave({
      entry_ids: entries
        .filter((e) => e.statements.some((s) => statements.has(s.id)) || (isSchool(e) && schools.has(e.id)))
        .map((e) => e.id),
      statement_ids: [...statements],
    });
  const toggle = (statementId: number) => {
    const next = new Set(chosen);
    if (next.has(statementId)) next.delete(statementId);
    else next.add(statementId);
    save(next, shown);
  };
  const toggleSchool = (entryId: number) => {
    const next = new Set(shown);
    if (next.has(entryId)) next.delete(entryId);
    else next.add(entryId);
    save(chosen, next);
  };
  return (
    <Card>
      <CardHeader>
        <CardTitle>Facts to use</CardTitle>
        <CardDescription>
          Tick the approved facts the writer may use. The best matches are ticked already.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {entries.length === 0 && (
          <p className="text-sm text-muted-foreground">
            No approved facts yet. <Link className="text-primary hover:underline" to="/profile/facts">Add facts</Link>.
          </p>
        )}
        {entries.map((entry) => (
          <fieldset key={entry.id} className="space-y-1">
            <legend className="text-sm font-medium">{entry.title}</legend>
            {isSchool(entry) && (
              <div className="flex items-start gap-2 text-sm">
                <input
                  id={`entry-${entry.id}`}
                  type="checkbox"
                  className="mt-1"
                  checked={shown.has(entry.id)}
                  disabled={disabled}
                  onChange={() => toggleSchool(entry.id)}
                />
                <label htmlFor={`entry-${entry.id}`}>Show {entry.title}</label>
              </div>
            )}
            {entry.statements.map((s) => (
              <div key={s.id} className="flex items-start gap-2 text-sm">
                <input
                  id={`fact-${s.id}`}
                  type="checkbox"
                  className="mt-1"
                  checked={chosen.has(s.id)}
                  disabled={disabled}
                  onChange={() => toggle(s.id)}
                />
                <label htmlFor={`fact-${s.id}`}>{s.text}</label>
              </div>
            ))}
          </fieldset>
        ))}
      </CardContent>
    </Card>
  );
}

function BulletRow({
  bullet,
  index,
  count,
  facts,
  flags,
  verdict,
  disabled,
  onChange,
  onRemove,
  onMove,
  onAddFact,
}: {
  bullet: ResumeBullet;
  index: number;
  count: number;
  facts: string[];
  flags: PlacedFlag[];
  verdict: { verdict: keyof typeof VERDICT_TEXT; reason: string } | undefined;
  disabled: boolean;
  onChange: (text: string) => void;
  onRemove: () => void;
  onMove: (delta: -1 | 1) => void;
  onAddFact: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(bullet.text);
  return (
    <li className="space-y-2 rounded-md border p-3 text-sm">
      {editing ? (
        <div className="space-y-2">
          <textarea
            aria-label={`Bullet ${index + 1} text`}
            className="w-full rounded-md border border-input bg-card p-2 text-sm"
            rows={3}
            maxLength={220}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <div className="flex gap-2">
            <Button
              size="sm"
              disabled={disabled || !text.trim()}
              onClick={() => {
                onChange(text.trim());
                setEditing(false);
              }}
            >
              Save bullet
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setText(bullet.text);
                setEditing(false);
              }}
            >
              Cancel
            </Button>
          </div>
        </div>
      ) : (
        <p>
          {bullet.text} {bullet.origin === "user" && <Badge variant="outline">Edited by you</Badge>}
        </p>
      )}
      {facts.length > 0 ? (
        <ul className="list-disc pl-5 text-xs text-muted-foreground">
          {facts.map((f) => (
            <li key={f}>Fact: {f}</li>
          ))}
        </ul>
      ) : (
        <p className="text-xs text-muted-foreground">No fact is cited for this bullet.</p>
      )}
      {flags.map((f) =>
        f.kind === "stale_fact" ? (
          <Alert key={`${f.kind}-${f.value}`} variant="warning">
            {STALE_FACT_TEXT}
          </Alert>
        ) : (
          <Alert key={`${f.kind}-${f.value}`} variant="warning" className="flex flex-wrap items-center gap-2">
            <span>
              The {f.kind} “{f.value}” is not in this bullet's facts. Check it is true.
            </span>
            <Button size="sm" variant="outline" disabled={disabled} onClick={onAddFact}>
              Add as a fact
            </Button>
          </Alert>
        ),
      )}
      {verdict && (
        <p className="text-xs">
          <Badge variant={verdict.verdict === "supported" ? "default" : "warning"}>
            Review: {VERDICT_TEXT[verdict.verdict]}
          </Badge>{" "}
          {verdict.reason}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" disabled={disabled || editing} onClick={() => setEditing(true)}>
          Edit
        </Button>
        <Button size="sm" variant="outline" disabled={disabled} onClick={onRemove}>
          Remove
        </Button>
        <Button size="sm" variant="ghost" disabled={disabled || index === 0} onClick={() => onMove(-1)}>
          Up
        </Button>
        <Button
          size="sm"
          variant="ghost"
          disabled={disabled || index === count - 1}
          onClick={() => onMove(1)}
        >
          Down
        </Button>
      </div>
    </li>
  );
}

type ResumeSummary = NonNullable<ResumeContent["summary"]>;

function SummaryCard({
  summary,
  facts,
  flags,
  verdict,
  disabled,
  onChange,
  onRemove,
}: {
  summary: ResumeSummary;
  facts: string[];
  flags: PlacedFlag[];
  verdict: { verdict: keyof typeof VERDICT_TEXT; reason: string } | undefined;
  disabled: boolean;
  onChange: (text: string) => void;
  onRemove: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(summary.text);
  return (
    <section aria-label="Summary">
      <Card>
        <CardHeader>
          <CardTitle>Summary</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          {editing ? (
            <div className="space-y-2">
              <textarea
                aria-label="Summary text"
                className="w-full rounded-md border border-input bg-card p-2 text-sm"
                rows={4}
                maxLength={400}
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
              <div className="flex gap-2">
                <Button
                  size="sm"
                  disabled={disabled || !text.trim()}
                  onClick={() => {
                    onChange(text.trim());
                    setEditing(false);
                  }}
                >
                  Save summary
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setText(summary.text);
                    setEditing(false);
                  }}
                >
                  Cancel
                </Button>
              </div>
            </div>
          ) : (
            <p>
              {summary.text} {summary.origin === "user" && <Badge variant="outline">Edited by you</Badge>}
            </p>
          )}
          {facts.length > 0 ? (
            <ul className="list-disc pl-5 text-xs text-muted-foreground">
              {facts.map((f) => (
                <li key={f}>Fact: {f}</li>
              ))}
            </ul>
          ) : (
            <p className="text-xs text-muted-foreground">No approved fact is cited for the summary.</p>
          )}
          {flags.map((f) => (
            <Alert key={`${f.kind}-${f.value}`} variant="warning">
              {f.kind === "stale_fact"
                ? "A fact of the summary was removed or rejected. Edit the summary or remove it."
                : `The ${f.kind} “${f.value}” is not in the summary's facts. Check it is true.`}
            </Alert>
          ))}
          {verdict && (
            <p className="text-xs">
              <Badge variant={verdict.verdict === "supported" ? "default" : "warning"}>
                Review: {VERDICT_TEXT[verdict.verdict]}
              </Badge>{" "}
              {verdict.reason}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              variant="outline"
              disabled={disabled || editing}
              onClick={() => setEditing(true)}
            >
              Edit summary
            </Button>
            <Button size="sm" variant="outline" disabled={disabled} onClick={onRemove}>
              Remove summary
            </Button>
          </div>
        </CardContent>
      </Card>
    </section>
  );
}

const FEW_TOPICS = 3;

/** What the résumé is tailored to: a posting's requirements, or the work of a startup or group. */
function Requirements({ resume }: { resume: Resume }) {
  const direct = isDirect(resume.kind);
  const rows = resume.content?.coverage ?? [];
  const statusOf = (i: number) => rows.find((r) => Number(r.requirement_id) === i)?.status;
  const gaps = resume.requirements.filter((_, i) => statusOf(i) === "gap");
  return (
    <Card>
      <CardHeader>
        <CardTitle>{direct ? "What they work on" : "Requirements"}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {direct && resume.requirements.length < FEW_TOPICS && (
          <p className="text-muted-foreground">
            This résumé is less specific, because the site says little about their work.
          </p>
        )}
        <ul className="space-y-2">
          {resume.requirements.map((r, i) => {
            const status = statusOf(i);
            return (
              <li key={i} className="flex flex-wrap items-start gap-2">
                {status && (
                  <Badge variant={status === "covered" ? "default" : "warning"}>{status}</Badge>
                )}
                <span className="min-w-0 flex-1">{r.text}</span>
              </li>
            );
          })}
        </ul>
        {gaps.length > 0 && (
          <div>
            <p className="font-medium">Gaps</p>
            <p className="text-muted-foreground">
              Your facts do not cover these. ProspectAI never invents experience.
            </p>
            <ul className="list-disc pl-5">
              {gaps.map((g) => (
                <li key={g.text}>{g.text}</li>
              ))}
            </ul>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function ResumePage({ profile }: { profile?: Profile }) {
  const id = Number(useParams().id);
  const navigate = useNavigate();
  const [resume, setResume] = useState<Resume | null>(null);
  const [facts, setFacts] = useState<FactEntry[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [picked, setPicked] = useState<Record<number, string>>({});
  const mode: ClaudeMode = profile?.claude_mode ?? "manual";

  const loadFacts = useCallback(
    () =>
      api
        .facts()
        .then(setFacts)
        .catch((e: Error) => setError(e.message)),
    [],
  );

  useEffect(() => {
    api
      .resume(id)
      .then(setResume)
      .catch((e: Error) => setError(e.message));
    loadFacts();
  }, [id, loadFacts]);

  // A demo résumé uses only demo facts and a real one only real facts.
  const demo = resume?.is_demo ?? false;
  const approvedEntries = useMemo(
    () =>
      facts
        .filter((e) => e.status === "approved" && e.is_demo === demo)
        .map((e) => ({ ...e, statements: e.statements.filter((s) => s.status === "approved") })),
    [facts, demo],
  );
  const statementText = useMemo(() => {
    const map = new Map<number, string>();
    facts.forEach((e) => e.statements.forEach((s) => map.set(s.id, s.text)));
    return map;
  }, [facts]);
  const entryTitle = (entryId: number) => facts.find((e) => e.id === entryId)?.title ?? `Entry ${entryId}`;

  const act = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const save = (data: ResumeUpdate) =>
    act(async () => {
      setResume(await api.updateResume(id, data));
    });

  if (!resume) {
    return error ? <Alert variant="error">{error}</Alert> : <p className="text-sm">Loading…</p>;
  }

  const content = resume.content;
  const locked = resume.status === "discarded";
  const verdicts = resume.review?.verdicts ?? [];
  const unsupported = verdicts.some((v) => v.verdict === "unsupported");
  const placed = resume.flags.filter((f): f is PlacedFlag => "entry_id" in f);
  const flagsFor = (entryId: number | null, index: number | null) =>
    placed.filter((f) => f.entry_id === entryId && f.bullet_index === index);
  const otherFlags = resume.flags.filter((f) => !("entry_id" in f));

  const saveContent = (next: ResumeContent) => save({ content: next });
  const setBullets = (entryId: number, fn: (bullets: ResumeBullet[]) => ResumeBullet[]) => {
    if (!content) return;
    saveContent({
      ...content,
      entries: content.entries.map((e) =>
        e.entry_id === entryId ? { ...e, bullets: fn(e.bullets) } : e,
      ),
    });
  };

  const removeEntry = (entryId: number) => {
    if (!content) return;
    saveContent({ ...content, entries: content.entries.filter((e) => e.entry_id !== entryId) });
  };

  const addAsFact = (entryId: number, index: number) => {
    if (!content) return;
    const bullet = content.entries.find((e) => e.entry_id === entryId)?.bullets[index];
    if (!bullet) return;
    return act(async () => {
      const statement = await api.addStatement(entryId, bullet.text);
      await api.setFactStatus("statements", statement.id, "approved");
      const next = {
        ...content,
        entries: content.entries.map((e) =>
          e.entry_id === entryId
            ? {
                ...e,
                bullets: e.bullets.map((b, i) =>
                  i === index ? { ...b, statement_ids: [...b.statement_ids, statement.id] } : b,
                ),
              }
            : e,
        ),
      };
      setResume(await api.updateResume(id, { content: next }));
      await loadFacts();
    });
  };

  const addFromFacts = (entryId: number) => {
    const statementId = Number(picked[entryId]);
    const text = statementText.get(statementId);
    if (!content || !text) return;
    setBullets(entryId, (bullets) => [
      ...bullets,
      { text, statement_ids: [statementId], origin: "user" },
    ]);
    setPicked({ ...picked, [entryId]: "" });
  };

  const downloadFile = (name: string) =>
    act(async () => {
      await download(`/api/resumes/${id}/${name}`);
    });

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <Link to="/resumes" className="text-sm text-primary hover:underline">
          ← All résumés
        </Link>
        <h1 className="text-2xl font-semibold">{resume.title}</h1>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          {resume.organization && <span>{resume.organization}</span>}
          <Badge variant="outline">Version {resume.version}</Badge>
          <ResumeStatusBadge status={resume.status} />
          {resume.is_demo && <DemoBadge />}
          <Link className="text-primary hover:underline" to={`/prospects/${resume.prospect_id}`}>
            Prospect
          </Link>
          {resume.writer_run_id && (
            <Link className="text-primary hover:underline" to={`/research/${resume.writer_run_id}`}>
              Writer run
            </Link>
          )}
          {resume.reviewer_run_id && (
            <Link className="text-primary hover:underline" to={`/research/${resume.reviewer_run_id}`}>
              Reviewer run
            </Link>
          )}
        </div>
      </div>
      {error && <Alert variant="error">{error}</Alert>}
      {message && <Alert>{message}</Alert>}
      {(resume.status === "approved" || resume.status === "prepared") && (
        <p className="text-sm text-muted-foreground">
          Editing returns this résumé to draft; build it again afterwards.
        </p>
      )}

      {resume.snapshot?.needs_confirmation && !isDirect(resume.kind) && (
        <Alert variant="warning" className="space-y-2">
          <p>
            The posting could not be re-read, so a copy stored on {formatDate(resume.snapshot.fetched_at)}{" "}
            is used. Check the official page to see that the job is still open before you apply.
          </p>
          <div className="flex items-center gap-2">
            <input
              id="confirm-open"
              type="checkbox"
              disabled={busy}
              onChange={(e) => e.target.checked && save({ confirm_open: true })}
            />
            <Label htmlFor="confirm-open">I checked that the posting is still open</Label>
          </div>
        </Alert>
      )}

      <div className="flex flex-wrap items-end gap-3">
        <div className="space-y-1">
          <Label htmlFor="resume-language">Language</Label>
          <Select
            id="resume-language"
            className="w-40"
            value={resume.language}
            disabled={busy || locked}
            onChange={(e) => save({ language: e.target.value as ResumeLanguage })}
          >
            {Object.entries(LANGUAGE_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Select>
        </div>
        {!locked && (
          <Button
            disabled={busy}
            onClick={() =>
              act(async () => {
                const { run_id } = await api.writeResume(id, mode);
                navigate(`/research/${run_id}`);
              })
            }
          >
            {content ? "Write again with Claude" : "Write with Claude"}
          </Button>
        )}
        {content && !locked && (
          <Button
            variant="outline"
            disabled={busy}
            onClick={() =>
              act(async () => {
                const { run_id } = await api.reviewResume(id, mode);
                navigate(`/research/${run_id}`);
              })
            }
          >
            Review with Claude
          </Button>
        )}
      </div>

      {!content && !locked && (
        <SelectionPanel
          resume={resume}
          entries={approvedEntries}
          disabled={busy}
          onSave={(selection) => save({ selection })}
        />
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_2fr]">
        <Requirements resume={resume} />
        <div className="space-y-4">
          {!content && (
            <p className="text-sm text-muted-foreground">
              Nothing is written yet. Choose the facts, then ask Claude to write the résumé.
            </p>
          )}
          {content?.summary && (
            <SummaryCard
              key={content.summary.text}
              summary={content.summary}
              facts={content.summary.statement_ids
                .map((sid) => statementText.get(sid))
                .filter((t): t is string => Boolean(t))}
              flags={flagsFor(null, null)}
              verdict={verdicts.find((v) => v.entry_id === null && v.bullet_index === null)}
              disabled={busy || locked}
              onChange={(text) =>
                saveContent({ ...content, summary: { ...content.summary!, text, origin: "user" } })
              }
              onRemove={() => saveContent({ ...content, summary: null })}
            />
          )}
          {content?.entries.map((entry) => {
            const options =
              approvedEntries.find((e) => e.id === entry.entry_id)?.statements ?? [];
            return (
              <Card key={entry.entry_id}>
                <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
                  <CardTitle>{entryTitle(entry.entry_id)}</CardTitle>
                  {!locked && (
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={`Remove entry ${entryTitle(entry.entry_id)}`}
                      disabled={busy}
                      onClick={() => removeEntry(entry.entry_id)}
                    >
                      Remove entry
                    </Button>
                  )}
                </CardHeader>
                <CardContent className="space-y-3">
                  {flagsFor(entry.entry_id, null).some((f) => f.kind === "stale_fact") && (
                    <Alert variant="warning">
                      This entry was removed or rejected in your facts. Remove it from the résumé.
                    </Alert>
                  )}
                  <ul className="space-y-2">
                    {entry.bullets.map((bullet, i) => (
                      <BulletRow
                        key={`${i}-${bullet.text}`}
                        bullet={bullet}
                        index={i}
                        count={entry.bullets.length}
                        facts={bullet.statement_ids
                          .map((sid) => statementText.get(sid))
                          .filter((t): t is string => Boolean(t))}
                        flags={flagsFor(entry.entry_id, i)}
                        verdict={verdicts.find(
                          (v) => v.entry_id === entry.entry_id && v.bullet_index === i,
                        )}
                        disabled={busy || locked}
                        onChange={(text) =>
                          setBullets(entry.entry_id, (bs) =>
                            bs.map((b, j) => (j === i ? { ...b, text, origin: "user" } : b)),
                          )
                        }
                        onRemove={() =>
                          setBullets(entry.entry_id, (bs) => bs.filter((_, j) => j !== i))
                        }
                        onMove={(delta) =>
                          setBullets(entry.entry_id, (bs) => {
                            const next = [...bs];
                            [next[i], next[i + delta]] = [next[i + delta], next[i]];
                            return next;
                          })
                        }
                        onAddFact={() => addAsFact(entry.entry_id, i)}
                      />
                    ))}
                  </ul>
                  {!locked && options.length > 0 && (
                    <div className="flex flex-wrap items-center gap-2">
                      <Select
                        aria-label={`Fact to add to ${entryTitle(entry.entry_id)}`}
                        className="min-w-0 flex-1"
                        value={picked[entry.entry_id] ?? ""}
                        onChange={(e) => setPicked({ ...picked, [entry.entry_id]: e.target.value })}
                      >
                        <option value="">Choose a fact…</option>
                        {options.map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.text}
                          </option>
                        ))}
                      </Select>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={busy || !picked[entry.entry_id]}
                        onClick={() => addFromFacts(entry.entry_id)}
                      >
                        Add from facts
                      </Button>
                    </div>
                  )}
                </CardContent>
              </Card>
            );
          })}
          {content && content.skills.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>Skills</CardTitle>
              </CardHeader>
              <CardContent className="flex flex-wrap gap-2 text-sm">
                {content.skills.map((s) => (
                  <Badge key={s} variant="outline">
                    {s}
                  </Badge>
                ))}
              </CardContent>
            </Card>
          )}
          {otherFlags.map((f, i) => (
            <Alert key={i} variant="warning" className="space-y-2">
              <p>
                {f.kind === "skill"
                  ? `The skill “${f.value}” is not in your approved skills.`
                  : "message" in f
                    ? f.message
                    : ""}
              </p>
              {f.kind === "build" && f.log && (
                <details>
                  <summary className="cursor-pointer text-xs">Build log</summary>
                  <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap rounded bg-muted p-2 text-xs">
                    {f.log}
                  </pre>
                </details>
              )}
            </Alert>
          ))}
        </div>
      </div>

      {content && (
        <Card>
          <CardHeader>
            <CardTitle>Approve and build</CardTitle>
            <CardDescription>
              Approving says you checked every bullet. Building makes the .tex and, when an engine
              is installed, the PDF.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {unsupported && (
              <Alert variant="warning">
                The review found a bullet the facts do not support. Fix or remove it before you
                approve.
              </Alert>
            )}
            {resume.pdf_pages !== null && (
              <p className="text-sm">
                Built: {resume.pdf_pages} page{resume.pdf_pages === 1 ? "" : "s"}.
              </p>
            )}
            <div className="flex flex-wrap gap-2">
              {resume.status === "draft" && (
                <Button
                  disabled={busy || unsupported}
                  onClick={() => act(async () => setResume(await api.approveResume(id)))}
                >
                  Approve
                </Button>
              )}
              {(resume.status === "approved" || resume.status === "prepared") && (
                <Button
                  disabled={busy}
                  onClick={() => act(async () => setResume(await api.buildResume(id)))}
                >
                  Build
                </Button>
              )}
              {[".tex", ".pdf", ".zip"]
                .filter((ext) => (ext === ".pdf" ? resume.outputs.pdf : resume.outputs.tex))
                .map((ext) => (
                  <Button
                    key={ext}
                    variant="outline"
                    disabled={busy}
                    onClick={() => downloadFile(`resume${ext}`)}
                  >
                    Download {ext}
                  </Button>
                ))}
              {resume.status !== "discarded" && (
                <Button
                  variant="ghost"
                  disabled={busy}
                  onClick={() => act(async () => setResume(await api.discardResume(id)))}
                >
                  Discard
                </Button>
              )}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
