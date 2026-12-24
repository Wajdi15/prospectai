import { useCallback, useEffect, useLayoutEffect, useState } from "react";
import { Link, useNavigate } from "react-router";
import { ExternalLink, formatDate, formatDateTime } from "@/components/research";
import { Button } from "@/components/ui/button";
import { Alert, Badge, Input, Label, LiveText, Select } from "@/components/ui/form";
import {
  api,
  type ActivityKind,
  type ChannelEligibility,
  type ClaudeMode,
  type DraftStatus,
  type Eligibility,
  type EligibilityStatus,
  type ProspectDetail,
  type Requirement,
  type Resume,
} from "@/lib/api";

export const ELIGIBILITY_TEXT: Record<EligibilityStatus, string> = {
  eligible: "Can be contacted",
  ineligible: "Do not contact",
  unknown: "Not checked or unclear",
};

export const CHANNEL_STATUS_TEXT: Record<EligibilityStatus, string> = {
  eligible: "Draft allowed",
  ineligible: "No draft",
  unknown: "Unclear: no draft",
};

export const REQUIREMENT_TEXT: Record<Requirement, string> = {
  identify_sender: "Your name",
  opt_out: "A way to refuse further messages",
  postal_address: "Your postal address",
  address_source: "Where you found the address",
  ad_notice: "Notice that it is a commercial message",
};

export const DRAFT_STATUS_TEXT: Record<DraftStatus, string> = {
  draft: "Needs review",
  approved: "Approved",
  exported: "Copied or downloaded",
  discarded: "Discarded",
};

export const LOGGABLE: { kind: ActivityKind; label: string }[] = [
  { kind: "application_submitted", label: "I sent an application" },
  { kind: "message_sent_manually", label: "I sent a message" },
  { kind: "reply_received", label: "I got a reply" },
  { kind: "interview", label: "Interview or call" },
  { kind: "note", label: "Note" },
];

const ENTRY_LABELS: Partial<Record<ActivityKind, string>> = {
  application_submitted: "Application sent",
  message_sent_manually: "Message sent",
  reply_received: "Reply received",
  interview: "Interview or call",
  note: "Note",
  follow_up_due: "Reminder",
  resume_prepared: "Résumé prepared",
};

/** A timeline line: what kind of entry it is, then its details. */
export function activityText(activity: {
  kind: string;
  description: string | null;
  resume_version?: number | null;
}): string {
  const label = ENTRY_LABELS[activity.kind as ActivityKind];
  const resume =
    activity.kind === "application_submitted" && activity.resume_version
      ? `Résumé version ${activity.resume_version}`
      : null;
  const text = resume
    ? activity.description
      ? `${activity.description} (${resume})`
      : resume
    : activity.description;
  if (!label) return text ?? activity.kind.replaceAll("_", " ");
  if (!text) return label;
  // Entries ProspectAI wrote itself already say what happened.
  return text.startsWith("Sent by you") || text.startsWith("Reminder set") ? text : `${label}: ${text}`;
}

export function EligibilityBadge({ status }: { status: EligibilityStatus }) {
  return (
    <Badge variant={status === "eligible" ? "default" : status === "ineligible" ? "warning" : "outline"}>
      {ELIGIBILITY_TEXT[status]}
    </Badge>
  );
}

/** A calendar date typed by the user, as a moment in their time zone (noon, to stay on that day). */
export function dateToIso(value: string): string {
  return new Date(`${value}T12:00:00`).toISOString();
}

export function todayInput(): string {
  const now = new Date();
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 10);
}

export function isoToInput(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 10);
}

interface OutreachProps {
  prospectId: number;
  organizationId: number | null;
  claudeMode: ClaudeMode;
  onChanged: () => void;
  /** Before Claude's task is made, the pages of the organization may be read. */
  readsPages?: boolean;
}

/** The contact check of one prospect, and what the user can do with each channel. */
export function useOutreach({
  prospectId,
  claudeMode,
  onChanged,
  readsPages = false,
}: Omit<OutreachProps, "organizationId">) {
  const navigate = useNavigate();
  const [result, setResult] = useState<Eligibility | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  /** The channel whose task for Claude is being made. */
  const [asked, setAsked] = useState<number | null>(null);

  const load = useCallback(
    () =>
      api
        .eligibility(prospectId)
        .then((data) => {
          setResult(data);
          setError(null);
        })
        .catch((e: Error) => setError(e.message)),
    [prospectId],
  );

  useEffect(() => {
    load();
  }, [load]);

  // The open message may be finished or discarded in another tab. The page listens from the moment
  // the message is shown.
  const waiting = Boolean(result?.open_message);
  useLayoutEffect(() => {
    if (!waiting) return;
    window.addEventListener("focus", load);
    return () => window.removeEventListener("focus", load);
  }, [waiting, load]);

  const act = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      setAsked(null);
    }
  };

  return {
    result,
    error,
    busy,
    readingFor: readsPages ? asked : null,
    load,
    write: (channelId: number) =>
      act(async () => {
        const draft = await api.createDraft(prospectId, channelId);
        navigate(`/drafts/${draft.id}`);
      }),
    askClaude: (channelId: number) =>
      act(async () => {
        setAsked(channelId);
        const { run_id } = await api.createClaudeDraft(prospectId, channelId, claudeMode);
        navigate(`/research/${run_id}`);
      }),
    block: (kind: "email" | "organization", value: string, label: string) =>
      act(async () => {
        if (!window.confirm(`Add ${label} to your do-not-contact list? No draft will be made for it.`))
          return;
        await api.addSuppression({ kind, value });
        await load();
        onChanged();
      }),
  };
}

type Outreach = ReturnType<typeof useOutreach>;

export function ChannelStatusBadge({ status }: { status: EligibilityStatus }) {
  return (
    <Badge variant={status === "eligible" ? "default" : status === "ineligible" ? "warning" : "outline"}>
      {CHANNEL_STATUS_TEXT[status]}
    </Badge>
  );
}

/** Why a channel can or cannot be used, where it was published, and the buttons for it. */
export function ChannelDetails({
  channel: c,
  outreach,
  secondary = false,
}: {
  channel: ChannelEligibility;
  outreach: Outreach;
  /** Something else is the main action, so writing a draft steps back. */
  secondary?: boolean;
}) {
  const writable = c.status === "eligible" && !outreach.result?.open_message;
  return (
    <>
      {c.reasons.length > 0 && (
        <ul className="list-disc pl-5 text-muted-foreground">
          {c.reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      )}
      {writable && c.requirements.length > 0 && (
        <p className="text-xs text-muted-foreground">
          The draft will include: {c.requirements.map((r) => REQUIREMENT_TEXT[r]).join(", ")}.
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        Source: <ExternalLink href={c.source_url} />
      </p>
      <div className="flex flex-wrap gap-2 pt-1">
        {c.open_draft_id ? (
          <Button asChild size="sm" variant="outline">
            <Link to={`/drafts/${c.open_draft_id}`}>Open draft</Link>
          </Button>
        ) : (
          writable && (
            <>
              <Button
                size="sm"
                variant={secondary ? "outline" : "default"}
                disabled={outreach.busy}
                onClick={() => outreach.write(c.channel_id)}
              >
                Write a draft
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={outreach.busy}
                onClick={() => outreach.askClaude(c.channel_id)}
              >
                Ask Claude to write it
              </Button>
            </>
          )
        )}
        {c.form === "email" && !c.is_demo && (
          <Button
            size="sm"
            variant="ghost"
            disabled={outreach.busy}
            onClick={() => outreach.block("email", c.value, c.value)}
          >
            Do not contact this address
          </Button>
        )}
      </div>
      {writable && (
        <LiveText>
          {outreach.readingFor === c.channel_id &&
            "Preparing the task. Their pages are read first if needed. This can take a minute."}
        </LiveText>
      )}
    </>
  );
}

export function OutreachFooter({
  outreach,
  organizationId,
}: {
  outreach: Outreach;
  organizationId: number | null;
}) {
  return (
    <div className="flex flex-wrap gap-2">
      <Button size="sm" variant="outline" disabled={outreach.busy} onClick={() => outreach.load()}>
        Check again
      </Button>
      {organizationId !== null && (
        <Button
          size="sm"
          variant="ghost"
          disabled={outreach.busy}
          onClick={() => outreach.block("organization", String(organizationId), "this organization")}
        >
          Do not contact this organization
        </Button>
      )}
      <Button asChild size="sm" variant="ghost">
        <Link to="/settings#outreach">Outreach rules</Link>
      </Button>
    </div>
  );
}

/** Per-channel contact check and draft actions for an advertised job or research opening. */
export function OutreachPanel({ organizationId, ...props }: OutreachProps) {
  const outreach = useOutreach(props);
  const { result, error } = outreach;

  if (error && !result) return <Alert variant="error">{error}</Alert>;
  if (!result) return <p className="text-sm text-muted-foreground">Checking…</p>;

  return (
    <div className="space-y-4 text-sm">
      <p className="text-muted-foreground">
        An application or inquiry about a published opening. Checked{" "}
        {formatDateTime(result.checked_at)}. A high score never overrides this check.
      </p>
      {error && <Alert variant="error">{error}</Alert>}
      {result.channels.length === 0 && (
        <p className="text-muted-foreground">
          No published contact channel yet. Scan the organization's website below to look for one.
        </p>
      )}
      <ul className="space-y-3">
        {result.channels.map((c) => (
          <li key={c.channel_id} className="space-y-1 rounded-md border p-3">
            <p className="flex flex-wrap items-center gap-2">
              <ChannelStatusBadge status={c.status} />
              {c.form === "application_page" ? (
                <ExternalLink href={c.value}>Application page</ExternalLink>
              ) : (
                <span className="break-all font-medium">{c.value}</span>
              )}
              {c.contact_name && (
                <span className="text-muted-foreground">
                  {c.contact_name}
                  {c.contact_role && ` · ${c.contact_role}`}
                </span>
              )}
            </p>
            <ChannelDetails channel={c} outreach={outreach} />
          </li>
        ))}
      </ul>
      <OutreachFooter outreach={outreach} organizationId={organizationId} />
    </div>
  );
}

/** Record what happened, and set a reminder. Nothing is ever sent. */
export function TrackingForm({
  detail,
  onSaved,
}: {
  detail: ProspectDetail;
  onSaved: () => void;
}) {
  const [kind, setKind] = useState<ActivityKind>("application_submitted");
  const [text, setText] = useState("");
  const [day, setDay] = useState(todayInput());
  const [followUp, setFollowUp] = useState(isoToInput(detail.follow_up_at));
  const [resumes, setResumes] = useState<Resume[]>([]);
  const [resumeId, setResumeId] = useState("");
  const [message, setMessage] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  useEffect(() => setFollowUp(isoToInput(detail.follow_up_at)), [detail.follow_up_at]);
  useEffect(() => {
    let current = true;
    api
      .resumes({ prospect_id: detail.id })
      .then((rows) => current && setResumes(rows.filter((r) => r.status !== "discarded")))
      .catch(() => current && setResumes([]));
    return () => {
      current = false;
    };
  }, [detail.id]);

  const run = async (action: () => Promise<unknown>, done: string) => {
    try {
      await action();
      setMessage({ kind: "info", text: done });
      onSaved();
    } catch (e) {
      setMessage({ kind: "error", text: (e as Error).message });
    }
  };

  return (
    <div className="space-y-3 text-sm">
      <form
        className="space-y-2"
        onSubmit={(e) => {
          e.preventDefault();
          run(
            () =>
              api.addActivity(detail.id, {
                kind,
                description: text.trim() || null,
                occurred_at: day && day !== todayInput() ? dateToIso(day) : null,
                ...(kind === "application_submitted" && resumeId
                  ? { resume_id: Number(resumeId) }
                  : {}),
              }),
            "Added to the timeline.",
          ).then(() => {
            setText("");
            setResumeId("");
          });
        }}
      >
        <p className="font-medium">Record what happened</p>
        <div className="grid gap-2 sm:grid-cols-[1fr_10rem]">
          <Select aria-label="What happened" value={kind} onChange={(e) => setKind(e.target.value as ActivityKind)}>
            {LOGGABLE.map((item) => (
              <option key={item.kind} value={item.kind}>
                {item.label}
              </option>
            ))}
          </Select>
          <Input
            type="date"
            aria-label="When"
            value={day}
            max={todayInput()}
            onChange={(e) => setDay(e.target.value)}
          />
        </div>
        <Input
          aria-label="Details"
          placeholder={kind === "note" ? "Your note" : "Details (optional)"}
          maxLength={2000}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        {kind === "application_submitted" && resumes.length > 0 && (
          <Select
            aria-label="Résumé sent"
            value={resumeId}
            onChange={(e) => setResumeId(e.target.value)}
          >
            <option value="">Résumé sent (optional)</option>
            {resumes.map((r) => (
              <option key={r.id} value={r.id}>
                {`Version ${r.version} (${r.language}, ${r.status})`}
              </option>
            ))}
          </Select>
        )}
        <Button size="sm" variant="outline" type="submit">
          Add to timeline
        </Button>
      </form>
      <div className="space-y-2">
        <Label htmlFor="follow-up">Follow-up reminder</Label>
        <div className="flex flex-wrap gap-2">
          <Input
            id="follow-up"
            type="date"
            className="w-44"
            value={followUp}
            onChange={(e) => setFollowUp(e.target.value)}
          />
          <Button
            size="sm"
            variant="outline"
            disabled={!followUp || followUp === isoToInput(detail.follow_up_at)}
            onClick={() =>
              run(() => api.setFollowUp(detail.id, dateToIso(followUp)), `Reminder set for ${followUp}.`)
            }
          >
            Set reminder
          </Button>
          {detail.follow_up_at && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => run(() => api.setFollowUp(detail.id, null), "Reminder removed.")}
            >
              Remove
            </Button>
          )}
        </div>
        <p className="text-xs text-muted-foreground">
          {detail.follow_up_at
            ? `Due ${formatDate(detail.follow_up_at)}. `
            : ""}
          Reminders only appear in the Tracker. ProspectAI never sends a follow-up.
        </p>
      </div>
      {message && <Alert variant={message.kind}>{message.text}</Alert>}
    </div>
  );
}
