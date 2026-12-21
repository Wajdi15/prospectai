import { useEffect, useState } from "react";
import { Link } from "react-router";
import { formatDate } from "@/components/research";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert } from "@/components/ui/form";
import { api, type Analytics, type Funnel } from "@/lib/api";

const STAGES: { key: keyof Funnel; label: string }[] = [
  { key: "found", label: "Found" },
  { key: "shortlisted", label: "Shortlisted or further" },
  { key: "reached", label: "Applied or contacted" },
  { key: "replied", label: "Got a reply" },
  { key: "interviewed", label: "Interview" },
  { key: "offers", label: "Offer" },
];

function percent(part: number, whole: number): string {
  return whole ? `${Math.round((part / whole) * 100)}%` : "—";
}

/** One series, so one hue and no legend; every bar carries its own label. */
function FunnelChart({ funnel }: { funnel: Funnel }) {
  const top = Math.max(funnel.found, 1);
  return (
    <ol className="space-y-3" aria-label="Funnel">
      {STAGES.map((stage, index) => {
        const value = funnel[stage.key];
        const previous = index ? funnel[STAGES[index - 1].key] : null;
        const share = previous ? percent(value, previous) : null;
        return (
          <li key={stage.key} className="grid grid-cols-[11rem_1fr] items-center gap-3 text-sm">
            <span>{stage.label}</span>
            <div
              className="group flex items-center gap-2"
              title={`${stage.label}: ${value}${share ? ` (${share} of the step before)` : ""}`}
            >
              <div className="h-5 flex-1 rounded-r-[4px] bg-muted/60">
                <div
                  className="h-5 rounded-r-[4px] bg-primary transition-opacity group-hover:opacity-80"
                  style={{ width: `${(value / top) * 100}%`, minWidth: value ? "2px" : 0 }}
                />
              </div>
              <span className="w-24 shrink-0 tabular-nums">
                {value}
                {share && <span className="text-muted-foreground"> · {share}</span>}
              </span>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

function FunnelTable({
  rows,
  label,
}: {
  rows: (Funnel & { name: string; campaign_id?: number | null })[];
  label: string;
}) {
  if (rows.length === 0) return <p className="text-sm text-muted-foreground">No data yet.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-left text-muted-foreground">
          <tr>
            <th className="py-1 pr-3 font-medium">{label}</th>
            {STAGES.map((s) => (
              <th key={s.key} className="px-2 py-1 text-right font-medium">
                {s.label.split(" ")[0]}
              </th>
            ))}
            <th className="px-2 py-1 text-right font-medium">Reply rate</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.name} className="border-t">
              <td className="py-1 pr-3">
                {row.campaign_id ? (
                  <Link className="text-primary hover:underline" to={`/prospects?campaign=${row.campaign_id}`}>
                    {row.name}
                  </Link>
                ) : (
                  row.name.replaceAll("_", " ")
                )}
              </td>
              {STAGES.map((s) => (
                <td key={s.key} className="px-2 py-1 text-right tabular-nums">
                  {row[s.key]}
                </td>
              ))}
              <td className="px-2 py-1 text-right tabular-nums">{percent(row.replied, row.reached)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Tile({ label, value, note }: { label: string; value: number | string; note?: string }) {
  return (
    <div className="rounded-md border bg-card p-4">
      <p className="text-sm text-muted-foreground">{label}</p>
      <p className="text-2xl font-semibold tabular-nums">{value}</p>
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
    </div>
  );
}

export function AnalyticsPage() {
  const [data, setData] = useState<Analytics | null>(null);
  const [includeDemo, setIncludeDemo] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .analytics(includeDemo)
      .then(setData)
      .catch((e: Error) => setError(e.message));
  }, [includeDemo]);

  if (error) return <Alert variant="error">{error}</Alert>;
  if (!data) return <p className="text-sm">Loading…</p>;
  const { total } = data;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Analytics</h1>
          <p className="text-sm text-muted-foreground">{data.notes.join(" ")}</p>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={includeDemo}
            onChange={(e) => setIncludeDemo(e.target.checked)}
          />
          Include demo data
        </label>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Tile label="Prospects found" value={total.found} />
        <Tile
          label="Applied or contacted"
          value={total.reached}
          note={`${percent(total.reached, total.found)} of found`}
        />
        <Tile label="Replies" value={total.replied} note={`${percent(total.replied, total.reached)} reply rate`} />
        <Tile
          label="Follow-ups due"
          value={data.follow_ups_due}
          note={data.follow_ups_due ? "See the Tracker" : undefined}
        />
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Funnel</CardTitle>
          <CardDescription>
            How many prospects reached each stage. The percentage compares each stage with the one
            before it.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <FunnelChart funnel={total} />
        </CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Last 8 weeks</CardTitle>
            <CardDescription>Messages and applications you sent, and replies you recorded.</CardDescription>
          </CardHeader>
          <CardContent>
            <table className="w-full text-sm">
              <thead className="text-left text-muted-foreground">
                <tr>
                  <th className="py-1 font-medium">Week of</th>
                  <th className="py-1 text-right font-medium">Sent</th>
                  <th className="py-1 text-right font-medium">Replies</th>
                </tr>
              </thead>
              <tbody>
                {data.weekly.map((week) => (
                  <tr key={week.week_start} className="border-t">
                    <td className="py-1">{formatDate(`${week.week_start}T12:00:00Z`)}</td>
                    <td className="py-1 text-right tabular-nums">{week.sent}</td>
                    <td className="py-1 text-right tabular-nums">{week.replies}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Drafts and statuses</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 text-sm">
            <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1">
              <dt>Drafts written</dt>
              <dd className="text-right tabular-nums">{data.drafts.created ?? 0}</dd>
              <dt>Waiting for review</dt>
              <dd className="text-right tabular-nums">{data.drafts.draft ?? 0}</dd>
              <dt>Marked as sent</dt>
              <dd className="text-right tabular-nums">{data.drafts.sent ?? 0}</dd>
            </dl>
            <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 border-t pt-3">
              {Object.entries(data.by_status).map(([status, count]) => (
                <div key={status} className="contents">
                  <dt>{status}</dt>
                  <dd className="text-right tabular-nums">{count}</dd>
                </div>
              ))}
            </dl>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>By campaign</CardTitle>
        </CardHeader>
        <CardContent>
          <FunnelTable rows={data.by_campaign} label="Campaign" />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>By source</CardTitle>
          <CardDescription>Where the opportunities were found.</CardDescription>
        </CardHeader>
        <CardContent>
          <FunnelTable rows={data.by_source} label="Source" />
        </CardContent>
      </Card>
    </div>
  );
}
