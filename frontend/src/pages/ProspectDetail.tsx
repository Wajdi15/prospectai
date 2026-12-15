import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import {
  CHANNEL_LABELS,
  DemoBadge,
  ExternalLink,
  formatDate,
  KIND_LABELS,
} from "@/components/research";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Badge } from "@/components/ui/form";
import { api, type Channel, type Evidence, type ProspectDetail as Detail } from "@/lib/api";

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

function ChannelList({ channels }: { channels: Channel[] }) {
  if (channels.length === 0) return null;
  return (
    <ul className="space-y-2">
      {channels.map((c) => (
        <li key={c.id} className="text-sm">
          <p>
            <span className="font-medium">{CHANNEL_LABELS[c.type]}: </span>
            {c.type === "application_url" ? (
              <ExternalLink href={c.value} />
            ) : (
              <span className="break-all">{c.value}</span>
            )}
          </p>
          <p className="text-xs text-muted-foreground">
            {c.verified_at
              ? `Verified ${formatDate(c.verified_at)} (${c.verification_method})`
              : "Found on a public page, not independently verified."}{" "}
            Source: <ExternalLink href={c.source_url} />
          </p>
          {c.evidence[0]?.excerpt && (
            <blockquote className="mt-1 border-l-2 pl-3 text-xs text-muted-foreground">
              {c.evidence[0].excerpt}
            </blockquote>
          )}
        </li>
      ))}
    </ul>
  );
}

export function ProspectDetailPage() {
  const id = Number(useParams().id);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .prospect(id)
      .then(setDetail)
      .catch((e: Error) => setError(e.message));
  }, [id]);

  if (error) return <Alert variant="error">{error}</Alert>;
  if (!detail) return <p className="text-sm">Loading…</p>;
  const org = detail.organization;

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <Link to="/prospects" className="text-sm text-primary hover:underline">
          ← All prospects
        </Link>
        <h1 className="text-2xl font-semibold">{detail.title ?? `Prospect #${detail.id}`}</h1>
        <div className="flex flex-wrap gap-2">
          <Badge variant="outline">{KIND_LABELS[detail.kind]}</Badge>
          <Badge variant="outline">Status: {detail.status}</Badge>
          <Badge variant="outline">Eligibility: {detail.eligibility_status}</Badge>
          {detail.is_demo && <DemoBadge />}
        </div>
        {detail.is_demo && (
          <Alert variant="warning">
            This is fictional demo data. The organizations, people and pages do not exist.
          </Alert>
        )}
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Opportunity</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          {detail.url && (
            <p>
              <ExternalLink href={detail.url}>Open the original page</ExternalLink>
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
            <dt className="font-medium">Posted</dt>
            <dd>{formatDate(detail.posted_at)}</dd>
            <dt className="font-medium">Deadline</dt>
            <dd>{formatDate(detail.deadline_at)}</dd>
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
          <CardDescription>The pages this opportunity was found on.</CardDescription>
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
              {org.country && ` · ${org.country}`}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            {org.website_url && <ExternalLink href={org.website_url} />}
            {org.description && <p>{org.description}</p>}
            <ChannelList channels={detail.channels} />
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
                <ChannelList channels={contact.channels} />
                <EvidenceList items={contact.evidence} />
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
