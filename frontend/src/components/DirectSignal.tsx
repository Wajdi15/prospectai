import { ExternalLink, formatDate, labelOf } from "@/components/research";
import type { DirectSignal as Signal, ProspectDetail } from "@/lib/api";

const SIGNAL_LABELS: Record<Signal["type"], string> = {
  funding: "Funding",
  launch: "Launch",
  growing_team: "Growing team",
  publication: "Publication",
  project: "Project",
};

/**
 * Only the year for a publication: that is what its page states reliably. When the page of a growing
 * team shows no date, there is no posting date either, and the stored date is the day it was read.
 */
function when(signal: Signal, postedAt: string | null): string {
  if (signal.type === "growing_team" && signal.date && !postedAt)
    return `no date published, page read on ${formatDate(`${signal.date}T12:00:00Z`)}`;
  if (signal.date && signal.type !== "publication") return formatDate(`${signal.date}T12:00:00Z`);
  return String(signal.year ?? signal.date?.slice(0, 4) ?? "—");
}

/** Why this startup or professor is worth writing to now, and what the user looks for there. */
export function DirectSignal({ detail }: { detail: ProspectDetail }) {
  const { signal, position, fields } = detail;
  return (
    <>
      {signal && (
        <div>
          <p className="font-medium">
            <ExternalLink href={signal.url}>{signal.title}</ExternalLink>
          </p>
          <p className="text-muted-foreground">
            {`${labelOf(SIGNAL_LABELS, signal.type)} · ${when(signal, detail.posted_at)}`}
          </p>
        </div>
      )}
      {(position || fields.length > 0) && (
        <dl className="grid gap-2 sm:grid-cols-[10rem_1fr]">
          {position && (
            <>
              <dt className="font-medium">You are looking for</dt>
              <dd>{position}</dd>
            </>
          )}
          {fields.length > 0 && (
            <>
              <dt className="font-medium">Your fields</dt>
              <dd>{fields.join(", ")}</dd>
            </>
          )}
        </dl>
      )}
    </>
  );
}
