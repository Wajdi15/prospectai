import { useEffect, useState } from "react";
import { Link } from "react-router";
import { STATUS_LABELS } from "@/components/prospects";
import { DemoBadge, formatDate, KIND_LABELS, labelOf } from "@/components/research";
import { Alert, Badge, Label, Select } from "@/components/ui/form";
import { api, type Campaign, type TrackerRow } from "@/lib/api";

export function TrackerPage() {
  const [rows, setRows] = useState<TrackerRow[] | null>(null);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [campaign, setCampaign] = useState<number | "">("");
  const [includeDemo, setIncludeDemo] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.campaigns().then(setCampaigns).catch(() => setCampaigns([]));
  }, []);

  useEffect(() => {
    setRows(null);
    api
      .tracker({ campaign_id: campaign, include_demo: includeDemo || undefined })
      .then(setRows)
      .catch((e: Error) => setError(e.message));
  }, [campaign, includeDemo]);

  const due = rows?.filter((r) => r.overdue).length ?? 0;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Application tracker</h1>
        <p className="text-sm text-muted-foreground">
          Everything you have contacted, applied to or set a reminder for. Record replies and
          interviews on each prospect's page. Reminders are for you: nothing is sent automatically.
        </p>
      </div>
      <div className="flex flex-wrap items-end gap-4">
        <div className="space-y-1">
          <Label htmlFor="tracker-campaign">Campaign</Label>
          <Select
            id="tracker-campaign"
            value={campaign}
            onChange={(e) => setCampaign(e.target.value ? Number(e.target.value) : "")}
          >
            <option value="">All campaigns</option>
            {campaigns.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
        </div>
        <label className="flex items-center gap-2 pb-2 text-sm">
          <input
            type="checkbox"
            checked={includeDemo}
            onChange={(e) => setIncludeDemo(e.target.checked)}
          />
          Show demo data
        </label>
      </div>
      {error && <Alert variant="error">{error}</Alert>}
      {due > 0 && (
        <Alert variant="warning">
          {due} follow-up reminder{due === 1 ? " is" : "s are"} due.
        </Alert>
      )}
      {rows === null ? (
        <p className="text-sm">Loading…</p>
      ) : rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          Nothing to track yet. When you mark a draft as sent, record an application or set a
          reminder on a prospect, it appears here.
        </p>
      ) : (
        <div className="overflow-x-auto rounded-md border">
          <table className="w-full text-sm">
            <thead className="bg-muted/50 text-left">
              <tr>
                <th className="px-3 py-2 font-medium">Prospect</th>
                <th className="px-3 py-2 font-medium">Status</th>
                <th className="px-3 py-2 font-medium">Last entry</th>
                <th className="px-3 py-2 font-medium">Sent</th>
                <th className="px-3 py-2 font-medium">Follow up</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.prospect_id} className="border-t align-top">
                  <td className="px-3 py-2">
                    <Link className="font-medium text-primary hover:underline" to={`/prospects/${r.prospect_id}`}>
                      {r.title}
                    </Link>{" "}
                    {r.is_demo && <DemoBadge />}
                    <span className="block text-xs text-muted-foreground">
                      {[r.organization_name, labelOf(KIND_LABELS, r.kind), r.campaign_name]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                  </td>
                  <td className="px-3 py-2">
                    <Badge variant="outline">{STATUS_LABELS[r.status]}</Badge>
                  </td>
                  <td className="px-3 py-2">
                    {r.last_activity ? (
                      <>
                        {r.last_activity.label}
                        <span className="block text-xs text-muted-foreground">
                          {formatDate(r.last_activity.occurred_at)}
                          {r.last_activity.description && ` · ${r.last_activity.description}`}
                        </span>
                      </>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="px-3 py-2">{formatDate(r.sent_at)}</td>
                  <td className="px-3 py-2">
                    {r.follow_up_at ? (
                      r.overdue ? (
                        <Badge variant="warning">Due {formatDate(r.follow_up_at)}</Badge>
                      ) : (
                        formatDate(r.follow_up_at)
                      )
                    ) : (
                      "—"
                    )}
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
