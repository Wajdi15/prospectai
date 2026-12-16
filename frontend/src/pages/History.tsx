import { useEffect, useState } from "react";
import { Link } from "react-router";
import { DemoBadge, formatDateTime, MODE_LABELS, RunStatusBadge } from "@/components/research";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Alert, Label, Select } from "@/components/ui/form";
import { api, type AgentInfo, type Campaign, type ResearchRun, type RunStatus } from "@/lib/api";

const PAGE_SIZE = 50;
const STATUSES: RunStatus[] = ["exported", "running", "imported", "failed", "cancelled"];

export function HistoryPage() {
  const [campaignId, setCampaignId] = useState<number | "">("");
  const [status, setStatus] = useState<RunStatus | "">("");
  const [includeDemo, setIncludeDemo] = useState(true);
  const [runs, setRuns] = useState<ResearchRun[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [agents, setAgents] = useState<AgentInfo[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.campaigns().then(setCampaigns).catch(() => setCampaigns([]));
    api.agents().then(setAgents).catch(() => setAgents([]));
  }, []);

  const fetchPage = (offset: number) =>
    api.runs({
      campaign_id: campaignId,
      status: status ? [status] : [],
      include_demo: includeDemo,
      limit: PAGE_SIZE + 1,
      offset,
    });

  useEffect(() => {
    fetchPage(0)
      .then((page) => {
        setRuns(page.slice(0, PAGE_SIZE));
        setHasMore(page.length > PAGE_SIZE);
        setError(null);
      })
      .catch((e: Error) => setError(e.message));
  }, [campaignId, status, includeDemo]);

  const more = () =>
    fetchPage(runs.length)
      .then((page) => {
        setRuns((current) => [...current, ...page.slice(0, PAGE_SIZE)]);
        setHasMore(page.length > PAGE_SIZE);
      })
      .catch((e: Error) => setError(e.message));

  const agentTitle = (id: string) => agents.find((a) => a.id === id)?.title ?? id;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Research history</h1>
        <p className="text-sm text-muted-foreground">
          Every research run and public-source import: what was asked, what was imported, and
          what was rejected and why (open a run to see each item).
        </p>
      </div>
      <div className="flex flex-wrap items-end gap-4">
        <div className="space-y-1">
          <Label htmlFor="history-campaign">Campaign</Label>
          <Select
            id="history-campaign"
            value={campaignId}
            onChange={(e) => setCampaignId(Number(e.target.value) || "")}
          >
            <option value="">All campaigns</option>
            {campaigns.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="history-status">Status</Label>
          <Select
            id="history-status"
            value={status}
            onChange={(e) => setStatus(e.target.value as RunStatus | "")}
          >
            <option value="">Any</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {s}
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
      <Card>
        <CardContent className="pt-6">
          {runs.length === 0 ? (
            <p className="text-sm text-muted-foreground">No research runs match.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs text-muted-foreground">
                  <tr>
                    <th className="py-2 pr-3 font-medium">Run</th>
                    <th className="py-2 pr-3 font-medium">Campaign</th>
                    <th className="py-2 pr-3 font-medium">Status</th>
                    <th className="py-2 pr-3 font-medium">Imported</th>
                    <th className="py-2 pr-3 font-medium">Duplicates</th>
                    <th className="py-2 pr-3 font-medium">Rejected</th>
                    <th className="py-2 pr-3 font-medium">Started</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.map((run) => (
                    <tr key={run.id} className="border-t align-top">
                      <td className="py-2 pr-3">
                        <Link className="text-primary hover:underline" to={`/research/${run.id}`}>
                          #{run.id} {agentTitle(run.agent)}
                        </Link>
                        <span className="text-muted-foreground"> · {MODE_LABELS[run.mode] ?? run.mode}</span>{" "}
                        {run.is_demo && <DemoBadge />}
                      </td>
                      <td className="py-2 pr-3">{run.campaign_name ?? "—"}</td>
                      <td className="py-2 pr-3">
                        <RunStatusBadge status={run.status} />
                      </td>
                      <td className="py-2 pr-3 tabular-nums">{run.imported_count}</td>
                      <td className="py-2 pr-3 tabular-nums">{run.duplicate_count}</td>
                      <td className="py-2 pr-3 tabular-nums">{run.rejected_count}</td>
                      <td className="py-2 pr-3">{formatDateTime(run.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {hasMore && (
            <Button className="mt-3" variant="outline" size="sm" onClick={more}>
              Show older runs
            </Button>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
