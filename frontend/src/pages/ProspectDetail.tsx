import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import {
  CHANNEL_LABELS,
  DemoBadge,
  ExternalLink,
  formatDate,
  formatDateTime,
  isDirect,
  KIND_LABELS,
  labelOf,
} from "@/components/research";
import { ScoreBadge, ScoreExplanation, STATUS_LABELS, STATUSES } from "@/components/prospects";
import { DirectSignal } from "@/components/DirectSignal";
import { OrganizationTools } from "@/components/OrganizationTools";
import { activityText, EligibilityBadge, OutreachPanel, TrackingForm } from "@/components/outreach";
import { WhoToWriteTo } from "@/components/WhoToWriteTo";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Badge, Label, LiveText, Select } from "@/components/ui/form";
import {
  api,
  type Channel,
  type Evidence,
  type Profile,
  type ProspectDetail as Detail,
  type ProspectStatus,
  type Resume,
  type VerificationStatus,
} from "@/lib/api";

function EvidenceList({ items }: { items: Evidence[] }) {
  if (items.length === 0) return <p className="text-sm text-muted-foreground">No evidence.</p>;
  return (
    <ul className="space-y-3">
      {items.map((e) => (
        <li key={e.id} className="rounded-md border p-3 text-sm">
          <ExternalLink href={e.source_url}>{e.source_title ?? e.source_url}</ExternalLink>
          <p className="text-xs text-muted-foreground">
            {e.source_type.replaceAll("_", " ")} · read {formatDate(e.retrieved_at)}
          </p>
          {e.excerpt && (
            <blockquote className="mt-2 border-l-2 pl-3 text-muted-foreground">
              {e.excerpt}
            </blockquote>
          )}
        </li>
      ))}
    </ul>
  );
}

const VERIFICATION_TEXT: Record<VerificationStatus, string> = {
  not_checked: "Not checked",
  deliverable: "Mailbox accepts mail",
  risky: "Risky (cannot be confirmed)",
  undeliverable: "Undeliverable",
  unknown: "Check inconclusive",
};

const EMAIL_TYPES = new Set<Channel["type"]>([
  "published_professional_email",
  "published_organizational_email",
  "verified_email",
  "unverified_email",
]);

function ChannelList({ channels, onChanged }: { channels: Channel[]; onChanged: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  if (channels.length === 0) return null;

  const verify = async (channel: Channel, provider: "hunter" | "verifalia") => {
    setBusy(channel.id);
    setError(null);
    try {
      await api.verifyChannel(channel.id, provider);
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <ul className="space-y-3">
      {error && <Alert variant="error">{error}</Alert>}
      {channels.map((c) => (
        <li key={c.id} className="text-sm">
          <p>
            <span className="font-medium">{CHANNEL_LABELS[c.type]}: </span>
            {c.type === "application_url" || c.type === "contact_form" ? (
              <ExternalLink href={c.value} />
            ) : (
              <span className="break-all">{c.value}</span>
            )}{" "}
            {c.verification_status !== "not_checked" && (
              <Badge variant={c.verification_status === "deliverable" ? "default" : "warning"}>
                {VERIFICATION_TEXT[c.verification_status]}
              </Badge>
            )}
          </p>
          <p className="text-xs text-muted-foreground">
            {c.type === "unverified_email"
              ? "Reported by a provider. Not seen on a public page by ProspectAI."
              : c.type === "verified_email"
                ? `Mailbox checked ${formatDate(c.verified_at)} (${c.verification_method}).`
                : "Published on a public page."}{" "}
            Source: <ExternalLink href={c.source_url} />
          </p>
          {c.verification_detail && (
            <p className="text-xs text-muted-foreground">{c.verification_detail}</p>
          )}
          {c.evidence[0]?.excerpt && (
            <blockquote className="mt-1 border-l-2 pl-3 text-xs text-muted-foreground">
              {c.evidence[0].excerpt}
            </blockquote>
          )}
          {EMAIL_TYPES.has(c.type) && !c.is_demo && (
            <p className="mt-1 flex flex-wrap gap-2">
              <Button
                size="sm"
                variant="ghost"
                disabled={busy !== null}
                onClick={() => verify(c, "hunter")}
              >
                Check with Hunter
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={busy !== null}
                onClick={() => verify(c, "verifalia")}
              >
                Check with Verifalia
              </Button>
            </p>
          )}
        </li>
      ))}
    </ul>
  );
}

function Workflow({
  detail,
  onSaved,
  onReload,
}: {
  detail: Detail;
  onSaved: (detail: Detail) => void;
  onReload: () => void;
}) {
  const [notes, setNotes] = useState(detail.notes ?? "");
  const [message, setMessage] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  const save = async (data: { status?: ProspectStatus; notes?: string }, done: string) => {
    try {
      const updated = await api.updateProspect(detail.id, data);
      onSaved(updated);
      setMessage({ kind: "info", text: done });
    } catch (e) {
      setMessage({ kind: "error", text: (e as Error).message });
    }
  };

  return (
    <div className="space-y-4 text-sm">
      <div className="space-y-1">
        <Label htmlFor="prospect-status">Status</Label>
        <Select
          id="prospect-status"
          value={detail.status}
          onChange={(e) => {
            const status = e.target.value as ProspectStatus;
            save({ status }, `Status set to ${STATUS_LABELS[status]}.`);
          }}
        >
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {STATUS_LABELS[s]}
            </option>
          ))}
        </Select>
      </div>
      <div className="space-y-1">
        <Label htmlFor="prospect-notes">Notes</Label>
        <textarea
          id="prospect-notes"
          className="min-h-24 w-full rounded-md border border-input bg-card px-3 py-2 text-sm"
          maxLength={4000}
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
        />
        <Button
          size="sm"
          variant="outline"
          disabled={notes === (detail.notes ?? "")}
          onClick={() => save({ notes }, "Notes saved.")}
        >
          Save notes
        </Button>
      </div>
      {message && <Alert variant={message.kind}>{message.text}</Alert>}
      <TrackingForm detail={detail} onSaved={onReload} />
      <div className="space-y-1">
        <p className="font-medium">Timeline</p>
        <ol className="space-y-1 text-muted-foreground">
          {detail.activities.map((a) => (
            <li key={a.id}>
              {formatDateTime(a.occurred_at)} · {activityText(a)}
            </li>
          ))}
          <li>{formatDateTime(detail.created_at)} · Added to {detail.campaign_name}</li>
        </ol>
      </div>
    </div>
  );
}

function TailorResumeCard({
  prospectId,
  direct,
  demo,
}: {
  prospectId: number;
  direct: boolean;
  demo: boolean;
}) {
  const navigate = useNavigate();
  const [items, setItems] = useState<Resume[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .resumes({ prospect_id: prospectId })
      .then(setItems)
      .catch(() => setItems([]));
  }, [prospectId]);

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      const resume = await api.startResume(prospectId);
      navigate(`/resumes/${resume.id}`);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Résumé</CardTitle>
        <CardDescription>
          {direct
            ? "A résumé built from your approved facts and what they publish about their work."
            : "A résumé built from your approved facts and the requirements of this posting."}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {error && <Alert variant="error">{error}</Alert>}
        {items.length > 0 && (
          <ul className="space-y-1">
            {items.map((r) => (
              <li key={r.id}>
                <Link className="text-primary hover:underline" to={`/resumes/${r.id}`}>
                  Version {r.version}
                </Link>{" "}
                <Badge variant="outline">{r.status}</Badge>
              </li>
            ))}
          </ul>
        )}
        <Button disabled={busy} onClick={start}>
          Tailor résumé
        </Button>
        {/* Nothing is fetched for demo data. */}
        <LiveText>
          {busy &&
            !demo &&
            (direct
              ? "Reading their pages. This can take a minute."
              : "Reading the page of the posting. This can take a moment.")}
        </LiveText>
      </CardContent>
    </Card>
  );
}

/** Without an advertised job there is no opportunity to show, but a reason to write now. */
const OPPORTUNITY_TITLES: Partial<Record<Detail["kind"], string>> = {
  startup: "Growth sign",
  professor: "Research",
};

const PAGE_TEXTS: Partial<Record<Detail["kind"], string>> = {
  startup: "Open their website",
  professor: "Open the official page",
};

export function ProspectDetailPage({ profile }: { profile?: Profile }) {
  const id = Number(useParams().id);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    () =>
      api
        .prospect(id)
        .then(setDetail)
        .catch((e: Error) => setError(e.message)),
    [id],
  );

  useEffect(() => {
    load();
  }, [load]);

  if (error) return <Alert variant="error">{error}</Alert>;
  if (!detail) return <p className="text-sm">Loading…</p>;
  const org = detail.organization;
  const direct = isDirect(detail.kind);
  const outreach = {
    organizationId: org && !org.is_demo ? org.id : null,
    claudeMode: profile?.claude_mode ?? "manual",
    onChanged: load,
  };

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <Link to="/prospects" className="text-sm text-primary hover:underline">
          ← All prospects
        </Link>
        <h1 className="text-2xl font-semibold">{detail.title ?? `Prospect #${detail.id}`}</h1>
        <div className="flex flex-wrap items-center gap-2">
          <ScoreBadge score={detail.score_total} />
          <Badge variant="outline">{labelOf(KIND_LABELS, detail.kind)}</Badge>
          <Badge variant="outline">
            Campaign:{" "}
            <Link className="hover:underline" to={`/prospects?campaign=${detail.campaign_id}`}>
              {detail.campaign_name}
            </Link>
          </Badge>
          <EligibilityBadge status={detail.eligibility_status} />
          {detail.is_demo && <DemoBadge />}
        </div>
        {detail.is_demo && (
          <Alert variant="warning">
            This is fictional demo data. The organizations, people and pages do not exist.
          </Alert>
        )}
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Your progress</CardTitle>
            <CardDescription>
              Private to you. Changing the status only records it: nothing is sent.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Workflow detail={detail} onSaved={setDetail} onReload={load} />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Score</CardTitle>
            <CardDescription>How the {detail.score?.total ?? "—"} points add up.</CardDescription>
          </CardHeader>
          <CardContent>
            {detail.score ? (
              <ScoreExplanation score={detail.score} />
            ) : (
              <p className="text-sm text-muted-foreground">
                Not scored yet. Use “Recalculate scores” on the Campaigns page.
              </p>
            )}
          </CardContent>
        </Card>
      </div>

      {direct || detail.kind === "client" ? (
        <Card>
          <CardHeader>
            <CardTitle>Who to write to</CardTitle>
            <CardDescription>
              Everybody found, best first. Drafts are never sent by ProspectAI: you review, copy or
              download them and send them yourself.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <WhoToWriteTo key={detail.id} detail={detail} {...outreach} />
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>Outreach</CardTitle>
            <CardDescription>
              Which published contacts may get a message, and why. Drafts are never sent by
              ProspectAI: you review, copy or download them and send them yourself.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <OutreachPanel key={detail.id} prospectId={detail.id} {...outreach} />
          </CardContent>
        </Card>
      )}

      {(direct || detail.kind === "job" || detail.kind === "research") && (
        <TailorResumeCard
          key={detail.id}
          prospectId={detail.id}
          direct={direct}
          demo={detail.is_demo}
        />
      )}

      <Card>
        <CardHeader>
          <CardTitle>{OPPORTUNITY_TITLES[detail.kind] ?? "Opportunity"}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          {direct && <DirectSignal detail={detail} />}
          {detail.url && (
            <p>
              <ExternalLink href={detail.url}>
                {PAGE_TEXTS[detail.kind] ?? "Open the original page"}
              </ExternalLink>
            </p>
          )}
          <dl className="grid gap-2 sm:grid-cols-[10rem_1fr]">
            <dt className="font-medium">Location</dt>
            <dd>
              {[
                detail.location_text,
                detail.country,
                detail.remote_policy !== "unknown" ? detail.remote_policy : null,
              ]
                .filter(Boolean)
                .join(" · ") || "—"}
            </dd>
            {!direct && (
              <>
                <dt className="font-medium">Posted</dt>
                <dd>{formatDate(detail.posted_at)}</dd>
                <dt className="font-medium">Deadline</dt>
                <dd>{formatDate(detail.deadline_at)}</dd>
              </>
            )}
            <dt className="font-medium">Source</dt>
            <dd>
              {detail.source_name?.replaceAll("_", " ") ?? "—"}
              {detail.research_run_id && (
                <>
                  {" · "}
                  <Link className="text-primary hover:underline" to={`/research/${detail.research_run_id}`}>
                    research run #{detail.research_run_id}
                  </Link>
                </>
              )}
            </dd>
            <dt className="font-medium">First seen</dt>
            <dd>{formatDate(detail.first_seen_at)}</dd>
          </dl>
          {detail.summary && <p>{detail.summary}</p>}
          {detail.requirements_text && (
            <div>
              <p className="font-medium">Published requirements</p>
              <blockquote className="border-l-2 pl-3 text-muted-foreground">
                {detail.requirements_text}
              </blockquote>
              <p className="text-xs text-muted-foreground">
                Compare these with your own situation. ProspectAI never guesses your work
                authorization.
              </p>
            </div>
          )}
          {detail.agent_notes && (
            <div>
              <p className="font-medium">Why the research agent suggested it (unverified)</p>
              <p className="text-muted-foreground">{detail.agent_notes}</p>
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Evidence</CardTitle>
          <CardDescription>
            The pages this opportunity was found on.{" "}
            <Link className="text-primary hover:underline" to={`/evidence?prospect=${detail.id}`}>
              All evidence for this prospect
            </Link>
          </CardDescription>
        </CardHeader>
        <CardContent>
          <EvidenceList items={detail.evidence} />
        </CardContent>
      </Card>

      {org && (
        <Card>
          <CardHeader>
            <CardTitle>{org.name}</CardTitle>
            <CardDescription>
              {org.org_type.replaceAll("_", " ")}
              {org.parent_name && ` at ${org.parent_name}`}
              {org.country && ` · ${org.country}`}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            {org.website_url && <ExternalLink href={org.website_url} />}
            {org.description && <p>{org.description}</p>}
            <ChannelList channels={detail.channels} onChanged={load} />
            {org.evidence.length > 0 && (
              <details>
                <summary className="cursor-pointer font-medium">
                  Where this organization's details come from ({org.evidence.length})
                </summary>
                <div className="mt-2">
                  <EvidenceList items={org.evidence} />
                </div>
              </details>
            )}
            {!org.is_demo && <OrganizationTools organization={org} onChanged={load} />}
          </CardContent>
        </Card>
      )}

      {detail.contacts.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>People</CardTitle>
            <CardDescription>
              Listed publicly in a professional role. Check each source before contacting anyone.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {detail.contacts.map((contact) => (
              <div key={contact.id} className="space-y-2 border-t pt-3 first:border-t-0 first:pt-0">
                <p className="font-medium">
                  {contact.full_name}
                  {contact.role_title && (
                    <span className="font-normal text-muted-foreground"> · {contact.role_title}</span>
                  )}{" "}
                  {contact.is_decision_maker && <Badge variant="outline">Decision-maker</Badge>}
                </p>
                <ChannelList channels={contact.channels} onChanged={load} />
                <EvidenceList items={contact.evidence} />
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
