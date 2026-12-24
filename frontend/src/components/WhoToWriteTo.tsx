import {
  ChannelDetails,
  ChannelStatusBadge,
  OutreachFooter,
  useOutreach,
} from "@/components/outreach";
import { ExternalLink, formatDateTime, isWebPage } from "@/components/research";
import { Button } from "@/components/ui/button";
import { Alert, Badge } from "@/components/ui/form";
import type {
  ApplicationPolicy,
  ChannelEligibility,
  ClaudeMode,
  Eligibility,
  PersonWithoutAddress,
  ProspectDetail,
} from "@/lib/api";

const INTRO: Partial<Record<string, string>> = {
  client: "A client message offering your services: country rules apply.",
  startup: "No job is advertised here. Write to one person only.",
  professor: "No position is advertised here. Write to one person only.",
};

/** Policies that leave only the application page. */
const POLICY_TEXT: Partial<Record<ApplicationPolicy, string>> = {
  page_only: "They ask for applications through their page only",
  no_unsolicited: "They do not accept unsolicited messages",
};

type Entry =
  | { rank: number; channel: ChannelEligibility; person?: undefined }
  | { rank: number; person: PersonWithoutAddress; channel?: undefined };

/** One list, best first. With equal rank, somebody with an address comes first. */
function byRank({ channels, people }: Eligibility): Entry[] {
  const entries: Entry[] = [
    ...channels.map((channel) => ({ rank: channel.rank, channel })),
    ...people.map((person) => ({ rank: person.rank, person })),
  ];
  return entries.sort((a, b) => a.rank - b.rank);
}

function Name({ name, role }: { name: string; role: string | null }) {
  return (
    <>
      <span className="font-medium">{name}</span>
      {role && <span className="text-muted-foreground">{role}</span>}
    </>
  );
}

function PersonEntry({ person }: { person: PersonWithoutAddress }) {
  return (
    <>
      <p className="flex flex-wrap items-center gap-2">
        <Name name={person.name} role={person.role} />
        <Badge variant="outline">{person.rank_label}</Badge>
        {person.do_not_contact && <ChannelStatusBadge status="ineligible" />}
      </p>
      <p className="text-muted-foreground">No published address</p>
      {person.do_not_contact && (
        <p className="text-muted-foreground">On your do-not-contact list.</p>
      )}
      {person.source_url && (
        <p className="text-xs text-muted-foreground">
          Source: <ExternalLink href={person.source_url} />
        </p>
      )}
    </>
  );
}

function ChannelHeader({ channel: c, suggested }: { channel: ChannelEligibility; suggested: boolean }) {
  const isPage = c.channel_type === "application_url" || c.channel_type === "contact_form";
  const address = isPage ? (
    <ExternalLink href={c.value} />
  ) : (
    <span className={c.contact_name ? "break-all" : "break-all font-medium"}>{c.value}</span>
  );
  return (
    <>
      <p className="flex flex-wrap items-center gap-2">
        {suggested && <Badge className="bg-primary text-primary-foreground">Suggested</Badge>}
        {c.contact_name ? <Name name={c.contact_name} role={c.contact_role} /> : address}
        <Badge variant="outline">{c.rank_label}</Badge>
        <ChannelStatusBadge status={c.status} />
      </p>
      {c.contact_name && <p>{address}</p>}
    </>
  );
}

/** Everybody found at a startup, a research group or a possible client, best first. */
export function WhoToWriteTo({
  detail,
  organizationId,
  claudeMode,
  onChanged,
}: {
  detail: ProspectDetail;
  organizationId: number | null;
  claudeMode: ClaudeMode;
  onChanged: () => void;
}) {
  const outreach = useOutreach({ prospectId: detail.id, claudeMode, onChanged });
  const { result, error } = outreach;

  if (error && !result) return <Alert variant="error">{error}</Alert>;
  if (!result) return <p className="text-sm text-muted-foreground">Checking…</p>;

  const policy = detail.application_policy && POLICY_TEXT[detail.application_policy];
  const quote = detail.application_policy_quote?.trim();
  // A page that is blocked too, for example by the do-not-contact list, is no way out.
  const page = result.channels.find(
    (c) => c.channel_type === "application_url" && c.status !== "ineligible" && isWebPage(c.value),
  );

  const entries = byRank(result);

  return (
    <div className="space-y-4 text-sm">
      <p className="text-muted-foreground">
        {INTRO[detail.kind]} Checked {formatDateTime(result.checked_at)}. A high score never
        overrides this check.
      </p>
      {error && <Alert variant="error">{error}</Alert>}
      {policy && (
        <Alert variant="warning" className="space-y-3">
          <p>{quote ? `${policy}: “${quote}”` : `${policy}.`}</p>
          {page && (
            <Button asChild>
              <a href={page.value} target="_blank" rel="noopener noreferrer">
                Open application page
                <span className="sr-only"> (opens in a new tab)</span>
              </a>
            </Button>
          )}
        </Alert>
      )}
      {result.channels.length === 0 && (
        <p className="text-muted-foreground">
          No published contact channel yet.
          {detail.kind !== "professor" &&
            " Scan the organization's website below to look for one."}
        </p>
      )}
      {entries.length > 0 && (
        <ol className="space-y-3" aria-label="People and addresses, best first">
          {entries.map(({ channel, person }, index) => {
            if (person) {
              return (
                <li key={`person-${index}`} className="space-y-1 rounded-md border p-3">
                  <PersonEntry person={person} />
                </li>
              );
            }
            const suggested = channel.channel_id === result.suggested_channel_id;
            return (
              <li key={channel.channel_id} className="space-y-1 rounded-md border p-3">
                <ChannelHeader channel={channel} suggested={suggested} />
                {suggested && !channel.contact_name && result.greets && (
                  <p className="text-muted-foreground">
                    {`The message greets ${result.greets} by name.`}
                  </p>
                )}
                <ChannelDetails
                  channel={channel}
                  outreach={outreach}
                  secondary={!suggested || Boolean(policy && page)}
                />
              </li>
            );
          })}
        </ol>
      )}
      <OutreachFooter outreach={outreach} organizationId={organizationId} />
    </div>
  );
}
