import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { PdfToAdd, ResumeSelect } from "@/components/DraftResume";
import { DraftWarnings } from "@/components/DraftWarnings";
import {
  UnsavedDraft,
  unsavedChanges,
  type DraftFields,
  type UnsavedChanges,
} from "@/components/UnsavedDraft";
import {
  DRAFT_STATUS_TEXT,
  REQUIREMENT_TEXT,
  dateToIso,
  todayInput,
} from "@/components/outreach";
import {
  CopyButton,
  DemoBadge,
  ExternalLink,
  formatDate,
  formatDateTime,
  isWebPage,
} from "@/components/research";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Badge, Input, Label } from "@/components/ui/form";
import { api, type Draft, type DraftExport, type DraftQuery } from "@/lib/api";
import { cn } from "@/lib/utils";

type Tab = "open" | "sent" | "discarded";

const TABS: { id: Tab; label: string; query: DraftQuery }[] = [
  { id: "open", label: "To send", query: { status: ["draft", "approved", "exported"], sent: false } },
  { id: "sent", label: "Sent", query: { sent: true } },
  { id: "discarded", label: "Discarded", query: { status: ["discarded"] } },
];

export function DraftsPage() {
  const [tab, setTab] = useState<Tab>("open");
  const [includeDemo, setIncludeDemo] = useState(false);
  const [drafts, setDrafts] = useState<Draft[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const query = TABS.find((t) => t.id === tab)!.query;
    setDrafts(null);
    api
      .drafts({ ...query, include_demo: includeDemo || undefined })
      .then(setDrafts)
      .catch((e: Error) => setError(e.message));
  }, [tab, includeDemo]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Email drafts</h1>
        <p className="text-sm text-muted-foreground">
          One message for one contact at a time. ProspectAI never sends anything: review a draft,
          copy it or download it as an email file, send it yourself, then mark it as sent.
          Start a draft from a prospect page.
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label="Drafts">
        {TABS.map((t) => (
          <Button
            key={t.id}
            role="tab"
            aria-selected={tab === t.id}
            variant={tab === t.id ? "default" : "outline"}
            size="sm"
            onClick={() => setTab(t.id)}
          >
            {t.label}
          </Button>
        ))}
        <label className="ml-auto flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={includeDemo}
            onChange={(e) => setIncludeDemo(e.target.checked)}
          />
          Show demo drafts
        </label>
      </div>
      {error && <Alert variant="error">{error}</Alert>}
      {drafts === null ? (
        <p className="text-sm">Loading…</p>
      ) : drafts.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          {tab === "open" ? (
            <>
              No drafts to send. Open a <Link className="text-primary hover:underline" to="/prospects">prospect</Link>{" "}
              and use “Write a draft” next to a contact.
            </>
          ) : (
            "Nothing here yet."
          )}
        </p>
      ) : (
        <div className="overflow-x-auto rounded-md border">
          <table className="w-full text-sm">
            <thead className="bg-muted/50 text-left">
              <tr>
                <th className="px-3 py-2 font-medium">Subject</th>
                <th className="px-3 py-2 font-medium">Prospect</th>
                <th className="px-3 py-2 font-medium">To</th>
                <th className="px-3 py-2 font-medium">Status</th>
                <th className="px-3 py-2 font-medium">{tab === "sent" ? "Sent" : "Updated"}</th>
              </tr>
            </thead>
            <tbody>
              {drafts.map((d) => (
                <tr key={d.id} className="border-t align-top">
                  <td className="px-3 py-2">
                    <Link className="font-medium text-primary hover:underline" to={`/drafts/${d.id}`}>
                      {d.subject || "(no subject)"}
                    </Link>{" "}
                    {d.origin === "claude" && <Badge variant="outline">Claude</Badge>}{" "}
                    {d.is_demo && <DemoBadge />}
                  </td>
                  <td className="px-3 py-2">
                    <Link className="hover:underline" to={`/prospects/${d.prospect_id}`}>
                      {d.prospect_title}
                    </Link>
                    {d.organization_name && (
                      <span className="block text-xs text-muted-foreground">{d.organization_name}</span>
                    )}
                  </td>
                  <td className="break-all px-3 py-2">{d.recipient_name ?? d.recipient}</td>
                  <td className="px-3 py-2">
                    {d.sent_at ? <Badge>Sent</Badge> : <Badge variant="outline">{DRAFT_STATUS_TEXT[d.status]}</Badge>}
                  </td>
                  <td className="px-3 py-2 text-muted-foreground">
                    {formatDate(d.sent_at ?? d.updated_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function Step({
  number,
  title,
  done,
  children,
}: {
  number: number;
  title: string;
  done: boolean;
  children: React.ReactNode;
}) {
  return (
    <li className="space-y-2">
      <p className="flex items-center gap-2 font-medium">
        <span
          className={cn(
            "inline-flex size-6 items-center justify-center rounded-full border text-xs",
            done && "border-primary bg-primary text-primary-foreground",
          )}
          aria-hidden
        >
          {number}
        </span>
        {title}
        {done && <span className="sr-only">(done)</span>}
      </p>
      <div className="space-y-2 pl-8">{children}</div>
    </li>
  );
}

export function DraftPage() {
  const id = Number(useParams().id);
  // A new editor for each draft: no text or confirmation carries over to the next one.
  return <DraftEditor key={id} id={id} />;
}

function isEdited(typed: DraftFields, draft: Draft): boolean {
  return (
    typed.subject !== draft.subject || typed.body !== draft.body || typed.resume_id !== draft.resume_id
  );
}

function DraftEditor({ id }: { id: number }) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [resumeId, setResumeId] = useState<number | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [exported, setExported] = useState<DraftExport | null>(null);
  const [sentDay, setSentDay] = useState(todayInput());
  const [message, setMessage] = useState<{ kind: "info" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [unsaved, setUnsaved] = useState<UnsavedChanges | null>(null);
  // For answers that arrive later: what the page shows by then, and how often an action began or ended.
  const typed: DraftFields = { subject, body, resume_id: resumeId };
  const latest = useRef({ draft, typed });
  const actions = useRef(0);
  // Together with the page, not a moment later: an answer can arrive in between.
  useLayoutEffect(() => {
    latest.current = { draft, typed };
  });

  /** Shows a version of the draft. What was typed after `sent` left the page stays. */
  const show = useCallback((data: Draft, sent?: DraftFields) => {
    setDraft(data);
    setSubject((now) => (sent && now !== sent.subject ? now : data.subject));
    setBody((now) => (sent && now !== sent.body ? now : data.body));
    setResumeId((now) => (sent && now !== sent.resume_id ? now : data.resume_id));
    setConfirmed(false);
  }, []);

  useEffect(() => {
    api
      .draft(id)
      .then(show)
      .catch((e: Error) => setMessage({ kind: "error", text: e.message }));
  }, [id, show]);

  // The résumé is built on another page, and the draft may be open in a second tab.
  useEffect(() => {
    const reload = async () => {
      const before = actions.current;
      const fresh = await api.draft(id).catch(() => null);
      const { draft: shown, typed: fields } = latest.current;
      // An action that began or ended meanwhile brings its own version.
      if (!fresh || !shown || actions.current !== before) return;
      if (fresh.updated_at === shown.updated_at) {
        setDraft(fresh);
      } else if (isEdited(fields, shown)) {
        // The typed text belongs to the version that was shown. Saving it tells what happened.
        setDraft({ ...shown, resume_choices: fresh.resume_choices, pdf_to_add: fresh.pdf_to_add });
      } else {
        show(fresh);
        setExported(null);
        setMessage({
          kind: "info",
          text: "This draft was changed somewhere else. This is the current version.",
        });
      }
    };
    window.addEventListener("focus", reload);
    return () => window.removeEventListener("focus", reload);
  }, [id, show]);

  /** An action can be refused because the draft was changed in another tab, or its résumé since. */
  const showChanges = async () => {
    const current = await api.draft(id).catch(() => null);
    const { draft: shown, typed: fields } = latest.current;
    if (!current || !shown) return;
    if (current.updated_at === shown.updated_at) {
      // The same text, so what is typed stays. The résumé can have a problem now.
      setDraft(current);
      return;
    }
    const lost = unsavedChanges(fields, shown, current);
    if (lost) setUnsaved(lost);
    show(current);
    setExported(null);
  };

  const run = async <T,>(action: () => Promise<T>, done?: (result: T) => string | null) => {
    actions.current += 1;
    setBusy(true);
    setMessage(null);
    try {
      const result = await action();
      const text = done?.(result);
      if (text) setMessage({ kind: "info", text });
      return result;
    } catch (e) {
      setMessage({ kind: "error", text: (e as Error).message });
      await showChanges();
      return undefined;
    } finally {
      actions.current += 1;
      setBusy(false);
    }
  };

  if (!draft) {
    return message ? <Alert variant="error">{message.text}</Alert> : <p className="text-sm">Loading…</p>;
  }

  const sent = draft.sent_at !== null;
  const editable = !sent && draft.status !== "discarded";
  const otherResume = resumeId !== draft.resume_id;
  const changed = isEdited(typed, draft);
  // The approval was for the résumé too. When that cannot go out any more, a new one is needed.
  const approved =
    (draft.status === "approved" || draft.status === "exported") && !draft.resume_problem;
  const shownStatus = draft.status === "approved" && !approved ? "draft" : draft.status;
  const isEmail = !isWebPage(draft.recipient);
  const unconfirmed = draft.warnings.length > 0 && !confirmed;

  const save = () =>
    run(
      () =>
        api.updateDraft(draft.id, {
          updated_at: draft.updated_at,
          subject,
          body,
          ...(otherResume && { resume_id: resumeId }),
        }),
      (updated) => {
        show(updated, typed);
        setExported(null);
        setUnsaved(null);
        return "Saved. Review it again before you send it.";
      },
    );

  const prepare = () =>
    run(
      async () => {
        const result = await api.exportDraft(draft.id);
        setExported(result);
        show(await api.draft(draft.id), draft);
        return result;
      },
      () => null,
    );

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <Link to="/drafts" className="text-sm text-primary hover:underline">
          ← All drafts
        </Link>
        <h1 className="text-2xl font-semibold">{draft.subject || "Draft"}</h1>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          {sent ? <Badge>Sent {formatDate(draft.sent_at)}</Badge> : <Badge variant="outline">{DRAFT_STATUS_TEXT[shownStatus]}</Badge>}
          <Badge variant="outline">{draft.purpose === "application" ? "Application" : "Client message"}</Badge>
          {draft.origin === "claude" ? (
            <Badge variant="warning">Written by Claude: check every sentence</Badge>
          ) : (
            <Badge variant="outline">From a template</Badge>
          )}
          {draft.is_demo && <DemoBadge />}
          <Link className="text-primary hover:underline" to={`/prospects/${draft.prospect_id}`}>
            {draft.prospect_title}
          </Link>
          {draft.research_run_id && (
            <Link className="text-primary hover:underline" to={`/research/${draft.research_run_id}`}>
              run #{draft.research_run_id}
            </Link>
          )}
        </div>
      </div>
      {message && <Alert variant={message.kind}>{message.text}</Alert>}
      {unsaved && (
        <UnsavedDraft
          unsaved={unsaved}
          onUse={
            editable
              ? (text) => {
                  setSubject(text.subject);
                  setBody(text.body);
                  setConfirmed(false);
                  setUnsaved(null);
                }
              : undefined
          }
        />
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
        <Card>
          <CardHeader>
            <CardTitle>Message</CardTitle>
            <CardDescription>
              To: <span className="break-all font-medium">{draft.recipient_name ? `${draft.recipient_name} <${draft.recipient}>` : draft.recipient}</span>
              {!isEmail && (
                <>
                  {" "}· paste it into <ExternalLink href={draft.recipient}>the page</ExternalLink>
                </>
              )}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4 text-sm">
            {editable && (
              <DraftWarnings
                warnings={draft.warnings}
                confirmed={confirmed}
                approved={approved && !changed}
                disabled={changed || busy}
                onConfirm={setConfirmed}
              />
            )}
            <div className="space-y-1">
              <Label htmlFor="draft-subject">Subject</Label>
              <Input
                id="draft-subject"
                value={subject}
                maxLength={200}
                readOnly={!editable}
                onChange={(e) => {
                  setSubject(e.target.value);
                  setConfirmed(false);
                }}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="draft-body">Text</Label>
              <textarea
                id="draft-body"
                className="min-h-72 w-full rounded-md border border-input bg-card px-3 py-2 font-sans text-sm leading-relaxed"
                maxLength={8000}
                readOnly={!editable}
                value={body}
                onChange={(e) => {
                  setBody(e.target.value);
                  setConfirmed(false);
                }}
              />
            </div>
            <div className="space-y-1">
              <p className="font-medium">Added at the end by ProspectAI</p>
              <pre className="whitespace-pre-wrap rounded-md border bg-muted/40 p-3 font-sans text-sm text-muted-foreground">
                {draft.closing || "(nothing: add your name in Profile)"}
              </pre>
              <p className="text-xs text-muted-foreground">
                Built from your Profile → Outreach and the rules that apply
                {draft.requirements.length > 0 &&
                  `: ${draft.requirements.map((r) => REQUIREMENT_TEXT[r].toLowerCase()).join(", ")}`}
                .
              </p>
            </div>
            <ResumeSelect
              draft={draft}
              isEmail={isEmail}
              value={resumeId}
              editable={editable}
              onChange={setResumeId}
            />
            {editable && (
              <div className="flex flex-wrap gap-2">
                <Button disabled={!changed || busy} onClick={save}>
                  Save changes
                </Button>
                <Button
                  variant="ghost"
                  disabled={!changed || busy}
                  onClick={() => {
                    setSubject(draft.subject);
                    setBody(draft.body);
                    setResumeId(draft.resume_id);
                  }}
                >
                  Undo
                </Button>
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Send it yourself</CardTitle>
            <CardDescription>The contact check runs again at every step.</CardDescription>
          </CardHeader>
          <CardContent className="text-sm">
            {draft.status === "discarded" ? (
              <p className="text-muted-foreground">This draft was discarded.</p>
            ) : sent ? (
              <p className="text-muted-foreground">
                You marked this as sent on {formatDateTime(draft.sent_at)}. It stays as a record.
              </p>
            ) : (
              <ol className="space-y-5">
                <Step number={1} title="Review" done={approved}>
                  <p className="text-muted-foreground">
                    Read it as the recipient would. Is every fact true and specific?
                  </p>
                  <Button
                    size="sm"
                    disabled={busy || changed || approved || unconfirmed}
                    onClick={() =>
                      run(
                        () => api.approveDraft(draft.id, draft.updated_at, confirmed),
                        (d) => (show(d, draft), "Approved."),
                      )
                    }
                  >
                    {approved ? "Approved" : "I checked it: approve"}
                  </Button>
                  {draft.resume_problem && (
                    <p className="text-xs text-muted-foreground">
                      There is a problem with the attached résumé. See the note below the text.
                    </p>
                  )}
                  {changed ? (
                    <p className="text-xs text-muted-foreground">Save your changes first.</p>
                  ) : (
                    unconfirmed &&
                    !approved && (
                      <p className="text-xs text-muted-foreground">
                        First confirm the sentences marked above the text.
                      </p>
                    )
                  )}
                </Step>
                <Step number={2} title="Copy or download" done={draft.status === "exported"}>
                  <Button size="sm" variant="outline" disabled={busy || !approved || changed} onClick={prepare}>
                    Show the final text
                  </Button>
                  {exported && (
                    <div className="space-y-2">
                      <textarea
                        aria-label="Final text"
                        readOnly
                        className="min-h-40 w-full rounded-md border bg-muted/40 p-2 text-xs"
                        value={exported.text}
                      />
                      <div className="flex flex-wrap gap-2">
                        <CopyButton text={exported.subject} label="Copy subject" />
                        <CopyButton text={exported.text} label="Copy text" />
                      </div>
                      <PdfToAdd draft={draft} isEmail={isEmail} />
                    </div>
                  )}
                  {isEmail && (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy || !approved || changed}
                      onClick={() =>
                        run(
                          async () => {
                            const name = await api.downloadEml(draft.id);
                            show(await api.draft(draft.id), draft);
                            return name;
                          },
                          (name) => `Saved ${name}. Open it with your mail program, check it and send it.`,
                        )
                      }
                    >
                      Download email file (.eml)
                    </Button>
                  )}
                </Step>
                <Step number={3} title="Mark as sent" done={false}>
                  <p className="text-muted-foreground">After you sent it from your own mailbox or form.</p>
                  <Input
                    type="date"
                    aria-label="Sent on"
                    value={sentDay}
                    max={todayInput()}
                    onChange={(e) => setSentDay(e.target.value)}
                  />
                  <Button
                    size="sm"
                    disabled={busy || changed || draft.status !== "exported"}
                    onClick={() =>
                      run(
                        () => api.markSent(draft.id, sentDay === todayInput() ? undefined : dateToIso(sentDay)),
                        (d) => (show(d), "Recorded on the prospect's timeline."),
                      )
                    }
                  >
                    I sent it
                  </Button>
                  {changed && draft.status === "exported" && (
                    <p className="text-xs text-muted-foreground">Save or undo your changes first.</p>
                  )}
                </Step>
              </ol>
            )}
            {editable && (
              <Button
                className="mt-6"
                size="sm"
                variant="ghost"
                disabled={busy}
                onClick={() => {
                  if (window.confirm("Discard this draft? You can write a new one later."))
                    run(() => api.discardDraft(draft.id), (d) => (show(d), "Discarded."));
                }}
              >
                Discard draft
              </Button>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
