import { Link } from "react-router";
import {
  ChannelDetails,
  ChannelStatusBadge,
  OutreachFooter,
  useOutreach,
} from "@/components/outreach";
import { ExternalLink, formatDateTime, isDirect, isWebPage } from "@/components/research";
import { Button } from "@/components/ui/button";
import { Alert, Badge } from "@/components/ui/form";
import type {
  ApplicationPolicy,
  ChannelEligibility,
  ClaudeMode,
  Eligibility,
  OpenMessage,
  ProspectDetail,
} from "@/lib/api";

const INTRO: Partial<Record<string, string>> = {
  client: "A client message offering your services: country rules apply.",
  startup: "No job is advertised here. Write to one person only.",
  professor: "No position is advertised here. Write to one person only.",
};

const POLICY_TEXT: Record<ApplicationPolicy, string> = {
  email_ok: "They welcome applications by email",
  page_only: "They ask for applications through their page only",
  no_unsolicited: "They do not accept unsolicited messages",
};

interface Person {
  name: string;
  role: string | null;
  doNotContact: boolean;
  doNotContactReason: string | null;
}

/** A person with everything published for them, or a channel that belongs to nobody. */
interface Entry {
  key: string;
  rank: number;
  rankLabel: string;
  person: Person | null;
  channels: ChannelEligibility[];
  phones: ChannelEligibility[];
  /** Where somebody without any channel was found. */
  sourceUrl: string | null;
}

const isPhone = (c: ChannelEligibility) => c.channel_type === "business_phone";
const isPage = (c: ChannelEligibility) =>
  c.channel_type === "application_url" || c.channel_type === "contact_form";

/** With equal rank: who can be written to, then people without an address, then bare numbers. */
function place(entry: Entry): number {
  if (entry.channels.some((c) => !isPhone(c))) return 0;
  return entry.person ? 1 : 2;
}

/** One list, best first, with one entry per person. */
function toEntries({ channels, people }: Eligibility): Entry[] {
  const entries: Entry[] = [];
  const byContact = new Map<number, Entry>();
  for (const c of channels) {
    // A page keeps its own place, also when a person is named for it.
    const owner = isPage(c) ? null : c.contact_id;
    let entry = owner === null ? undefined : byContact.get(owner);
    if (!entry) {
      entry = {
        key: owner === null ? `channel-${c.channel_id}` : `contact-${owner}`,
        rank: c.rank,
        rankLabel: c.rank_label,
        person: c.contact_name
          ? {
              name: c.contact_name,
              role: c.contact_role,
              doNotContact: c.do_not_contact,
              doNotContactReason: c.do_not_contact_reason,
            }
          : null,
        channels: [],
        phones: [],
        sourceUrl: null,
      };
      entries.push(entry);
      if (owner !== null) byContact.set(owner, entry);
    }
    (owner !== null && isPhone(c) ? entry.phones : entry.channels).push(c);
  }
  people.forEach((person, index) =>
    entries.push({
      key: `person-${index}`,
      rank: person.rank,
      rankLabel: person.rank_label,
      person: {
        name: person.name,
        role: person.role,
        doNotContact: person.do_not_contact,
        doNotContactReason: person.do_not_contact_reason,
      },
      channels: [],
      phones: [],
      sourceUrl: person.source_url,
    }),
  );
  return entries.sort((a, b) => a.rank - b.rank || place(a) - place(b));
}

function Source({ url }: { url: string }) {
  return (
    <p className="text-xs text-muted-foreground">
      Source: <ExternalLink href={url} />
    </p>
  );
}

function EntryItem({
  entry,
  result,
  outreach,
  pageFirst,
}: {
  entry: Entry;
  result: Eligibility;
  outreach: ReturnType<typeof useOutreach>;
  /** The application page is the main action, not a draft. */
  pageFirst: boolean;
}) {
  const { person, channels, phones } = entry;
  const rank = <Badge variant="outline">{entry.rankLabel}</Badge>;
  const reachable = channels.length > 0;
  return (
    <li className="space-y-1 rounded-md border p-3">
      {person && (
        <p className="flex flex-wrap items-center gap-2">
          <span className="font-medium">{person.name}</span>
          {person.role && <span className="text-muted-foreground">{person.role}</span>}
          {rank}
          {person.doNotContact && !reachable && <ChannelStatusBadge status="ineligible" />}
        </p>
      )}
      {channels.map((c) => {
        const suggested = c.channel_id === result.suggested_channel_id;
        return (
          <div key={c.channel_id} className="space-y-1">
            <p className="flex flex-wrap items-center gap-2">
              {suggested && <Badge className="bg-primary text-primary-foreground">Suggested</Badge>}
              {isPage(c) ? (
                <ExternalLink href={c.value} />
              ) : (
                <span className={person ? "break-all" : "break-all font-medium"}>{c.value}</span>
              )}
              {!person && rank}
              {/* While a message is open, no draft is allowed anywhere: the notice says why. */}
              {!(result.open_message && c.status === "eligible") && (
                <ChannelStatusBadge status={c.status} />
              )}
            </p>
            {suggested && !person && result.greets && (
              <p className="text-muted-foreground">
                {`The message greets ${result.greets} by name.`}
              </p>
            )}
            <ChannelDetails channel={c} outreach={outreach} secondary={!suggested || pageFirst} />
          </div>
        );
      })}
      {!reachable && <p className="text-muted-foreground">No published address</p>}
      {!reachable && person?.doNotContact && (
        <p className="text-muted-foreground">
          {person.doNotContactReason ?? "On your do-not-contact list."}
        </p>
      )}
      {phones.map((c) => (
        <div key={c.channel_id} className="space-y-1">
          <p>{`Phone: ${c.value}`}</p>
          <Source url={c.source_url} />
        </div>
      ))}
      {entry.sourceUrl && <Source url={entry.sourceUrl} />}
    </li>
  );
}

/** Only one message at a time: this one comes first, also when it is for another prospect. */
function OpenMessageNotice({ message }: { message: OpenMessage }) {
  return (
    <Alert className="space-y-3">
      <p>{message.reason}</p>
      <Button asChild size="sm" variant="outline">
        {message.draft_id !== null ? (
          <Link to={`/drafts/${message.draft_id}`}>Open draft</Link>
        ) : (
          <Link to={`/research/${message.run_id}`}>Open run</Link>
        )}
      </Button>
    </Alert>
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
  const outreach = useOutreach({
    prospectId: detail.id,
    claudeMode,
    onChanged,
    readsPages: isDirect(detail.kind) && !detail.is_demo,
  });
  const { result, error } = outreach;

  if (error && !result) return <Alert variant="error">{error}</Alert>;
  if (!result) return <p className="text-sm text-muted-foreground">Checking…</p>;

  const quote = detail.application_policy_quote?.trim();
  const isRestricted = detail.application_policy !== null && detail.application_policy !== "email_ok";
  // An invitation is only worth showing in their own words.
  const policy =
    detail.application_policy && (isRestricted || quote) && POLICY_TEXT[detail.application_policy];
  // A page that is blocked too, for example by the do-not-contact list, is no way out.
  const page = result.channels.find(
    (c) => c.channel_type === "application_url" && c.status !== "ineligible" && isWebPage(c.value),
  );
  const entries = toEntries(result);

  return (
    <div className="space-y-4 text-sm">
      <p className="text-muted-foreground">
        {INTRO[detail.kind]} Checked {formatDateTime(result.checked_at)}. A high score never
        overrides this check.
      </p>
      {error && <Alert variant="error">{error}</Alert>}
      {policy && (
        <Alert variant={isRestricted ? "warning" : "info"} className="space-y-3">
          <p>{quote ? `${policy}: “${quote}”` : `${policy}.`}</p>
          {quote && detail.application_policy_url && (
            <p className="text-xs">
              Source: <ExternalLink href={detail.application_policy_url} />
            </p>
          )}
          {isRestricted && page && (
            <Button asChild>
              <a href={page.value} target="_blank" rel="noopener noreferrer">
                Open application page
                <span className="sr-only"> (opens in a new tab)</span>
              </a>
            </Button>
          )}
        </Alert>
      )}
      {result.open_message && <OpenMessageNotice message={result.open_message} />}
      {result.channels.length === 0 && (
        <p className="text-muted-foreground">
          No published contact channel yet.
          {detail.kind !== "professor" &&
            " Scan the organization's website below to look for one."}
        </p>
      )}
      {entries.length > 0 && (
        <ol className="space-y-3" aria-label="People and addresses, best first">
          {entries.map((entry) => (
            <EntryItem
              key={entry.key}
              entry={entry}
              result={result}
              outreach={outreach}
              pageFirst={Boolean(isRestricted && page)}
            />
          ))}
        </ol>
      )}
      <OutreachFooter outreach={outreach} organizationId={organizationId} />
    </div>
  );
}
