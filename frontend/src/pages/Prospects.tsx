import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { DemoBadge, formatDate, KIND_LABELS, KIND_PLURALS, labelOf } from "@/components/research";
import { OPEN_STATUSES, ScoreBadge, STATUS_LABELS, STATUSES } from "@/components/prospects";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Alert, Badge, Input, Label, Select } from "@/components/ui/form";
import {
  api,
  type Campaign,
  type ProspectFilterOptions,
  type ProspectKind,
  type ProspectQuery,
  type ProspectRow,
  type ProspectSort,
  type ProspectStatus,
} from "@/lib/api";

const PAGE_SIZE = 100;
type StatusFilter = "open" | "all" | ProspectStatus;

const SORT_LABELS: Record<ProspectSort, string> = {
  newest: "Newest first",
  score: "Highest score",
  deadline: "Closest deadline",
  posted: "Recently posted",
  organization: "Organization A–Z",
};

function statusList(filter: StatusFilter): ProspectStatus[] {
  if (filter === "all") return [];
  return filter === "open" ? OPEN_STATUSES : [filter];
}

export function ProspectsPage() {
  const [searchParams] = useSearchParams();
  const initialCampaign = Number(searchParams.get("campaign")) || "";
  const [campaignId, setCampaignId] = useState<number | "">(initialCampaign);
  const [kind, setKind] = useState<ProspectKind | "">("");
  const [status, setStatus] = useState<StatusFilter>("open");
  const [country, setCountry] = useState("");
  const [source, setSource] = useState("");
  const [minScore, setMinScore] = useState<number | "">("");
  const [hasContact, setHasContact] = useState<"" | "yes" | "no">("");
  const [sort, setSort] = useState<ProspectSort>("newest");
  const [text, setText] = useState("");
  const [includeDemo, setIncludeDemo] = useState(true);
  const [offset, setOffset] = useState(0);
  const [reload, setReload] = useState(0);

  const [rows, setRows] = useState<ProspectRow[]>([]);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [bulkStatus, setBulkStatus] = useState<ProspectStatus>("archived");
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [filterOptions, setFilterOptions] = useState<ProspectFilterOptions>({
    countries: [],
    sources: [],
  });
  const [message, setMessage] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  const query: ProspectQuery = useMemo(
    () => ({
      campaign_id: campaignId,
      kind,
      status: statusList(status),
      country,
      source,
      min_score: minScore,
      has_contact: hasContact === "" ? "" : hasContact === "yes",
      q: text.trim(),
      include_demo: includeDemo,
      sort,
    }),
    [campaignId, kind, status, country, source, minScore, hasContact, text, includeDemo, sort],
  );

  useEffect(() => {
    api.campaigns().then(setCampaigns).catch(() => setCampaigns([]));
    api.prospectFilters().then(setFilterOptions).catch(() => undefined);
  }, []);

  useEffect(() => setOffset(0), [query]);

  useEffect(() => {
    const timer = setTimeout(() => {
      api
        .prospects({ ...query, limit: PAGE_SIZE, offset })
        .then((page) => {
          setRows(page.items);
          setTotal(page.total);
          setSelected(new Set());
        })
        .catch((e: Error) => setMessage({ kind: "error", text: e.message }));
    }, 200);
    return () => clearTimeout(timer);
  }, [query, offset, reload]);

  const toggle = (id: number) =>
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const allSelected = rows.length > 0 && rows.every((r) => selected.has(r.id));

  const applyBulk = async () => {
    try {
      const { updated } = await api.bulkStatus([...selected], bulkStatus);
      setMessage({
        kind: "info",
        text: `${updated} prospect${updated === 1 ? "" : "s"} set to ${STATUS_LABELS[bulkStatus]}.`,
      });
      setReload((n) => n + 1);
    } catch (e) {
      setMessage({ kind: "error", text: (e as Error).message });
    }
  };

  const exportAs = async (format: "csv" | "json") => {
    try {
      const name = await api.exportProspects(format, query);
      setMessage({ kind: "info", text: `Saved ${name} to your downloads.` });
    } catch (e) {
      setMessage({ kind: "error", text: (e as Error).message });
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">Prospects</h1>
          <p className="text-sm text-muted-foreground">
            Each prospect has source evidence and a score out of 100 that explains itself.
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" onClick={() => exportAs("csv")}>
            Export CSV
          </Button>
          <Button variant="outline" size="sm" onClick={() => exportAs("json")}>
            Export JSON
          </Button>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="space-y-1">
          <Label htmlFor="campaign">Campaign</Label>
          <Select
            id="campaign"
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
          <Label htmlFor="kind">Type</Label>
          <Select
            id="kind"
            value={kind}
            onChange={(e) => setKind(e.target.value as ProspectKind | "")}
          >
            <option value="">All</option>
            {Object.entries(KIND_PLURALS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="status">Status</Label>
          <Select
            id="status"
            value={status}
            onChange={(e) => setStatus(e.target.value as StatusFilter)}
          >
            <option value="open">Open (not rejected or archived)</option>
            <option value="all">All</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {STATUS_LABELS[s]}
              </option>
            ))}
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="sort">Sort</Label>
          <Select id="sort" value={sort} onChange={(e) => setSort(e.target.value as ProspectSort)}>
            {(Object.keys(SORT_LABELS) as ProspectSort[]).map((s) => (
              <option key={s} value={s}>
                {SORT_LABELS[s]}
              </option>
            ))}
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="country">Country</Label>
          <Select id="country" value={country} onChange={(e) => setCountry(e.target.value)}>
            <option value="">Any</option>
            {filterOptions.countries.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="min-score">Score</Label>
          <Select
            id="min-score"
            value={minScore}
            onChange={(e) => setMinScore(e.target.value === "" ? "" : Number(e.target.value))}
          >
            <option value="">Any</option>
            <option value="40">40 or more</option>
            <option value="60">60 or more</option>
            <option value="80">80 or more</option>
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="contact">Published contact</Label>
          <Select
            id="contact"
            value={hasContact}
            onChange={(e) => setHasContact(e.target.value as "" | "yes" | "no")}
          >
            <option value="">Any</option>
            <option value="yes">Has a contact or channel</option>
            <option value="no">No contact yet</option>
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="source">Source</Label>
          <Select id="source" value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">Any</option>
            {filterOptions.sources.map((s) => (
              <option key={s} value={s}>
                {s.replaceAll("_", " ")}
              </option>
            ))}
          </Select>
        </div>
      </div>
      <div className="flex flex-wrap items-end gap-4">
        <div className="min-w-56 flex-1 space-y-1">
          <Label htmlFor="search">Search title, organization or your notes</Label>
          <Input
            id="search"
            type="search"
            value={text}
            maxLength={100}
            onChange={(e) => setText(e.target.value)}
          />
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

      {message && <Alert variant={message.kind}>{message.text}</Alert>}

      <Card>
        <CardContent className="space-y-3 pt-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-sm text-muted-foreground" role="status">
              {total} prospect{total === 1 ? "" : "s"}
              {total > PAGE_SIZE && ` · showing ${offset + 1}–${offset + rows.length}`}
            </p>
            {selected.size > 0 && (
              <div className="flex items-center gap-2">
                <span className="text-sm">{selected.size} selected</span>
                <Select
                  aria-label="New status for the selected prospects"
                  value={bulkStatus}
                  className="w-40"
                  onChange={(e) => setBulkStatus(e.target.value as ProspectStatus)}
                >
                  {STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {STATUS_LABELS[s]}
                    </option>
                  ))}
                </Select>
                <Button size="sm" onClick={applyBulk}>
                  Set status
                </Button>
              </div>
            )}
          </div>
          {rows.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              Nothing matches. Change the filters, create a research run, or load the synthetic
              demo on the Research page.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs text-muted-foreground">
                  <tr>
                    <th className="py-2 pr-2">
                      <input
                        type="checkbox"
                        aria-label="Select all on this page"
                        checked={allSelected}
                        onChange={() =>
                          setSelected(allSelected ? new Set() : new Set(rows.map((r) => r.id)))
                        }
                      />
                    </th>
                    <th className="py-2 pr-3 font-medium">Score</th>
                    <th className="py-2 pr-3 font-medium">Opportunity</th>
                    <th className="py-2 pr-3 font-medium">Organization</th>
                    <th className="py-2 pr-3 font-medium">Status</th>
                    <th className="py-2 pr-3 font-medium">Campaign</th>
                    <th className="py-2 pr-3 font-medium">Country</th>
                    <th className="py-2 pr-3 font-medium">Deadline</th>
                    <th className="py-2 pr-3 font-medium">Added</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.id} className="border-t align-top">
                      <td className="py-2 pr-2">
                        <input
                          type="checkbox"
                          aria-label={`Select ${row.title ?? `prospect ${row.id}`}`}
                          checked={selected.has(row.id)}
                          onChange={() => toggle(row.id)}
                        />
                      </td>
                      <td className="py-2 pr-3">
                        <ScoreBadge score={row.score_total} />
                      </td>
                      <td className="py-2 pr-3">
                        <Link className="text-primary hover:underline" to={`/prospects/${row.id}`}>
                          {row.title ?? `Prospect #${row.id}`}
                        </Link>{" "}
                        <Badge variant="outline">{labelOf(KIND_LABELS, row.kind)}</Badge>{" "}
                        {row.is_demo && <DemoBadge />}
                      </td>
                      <td className="py-2 pr-3">{row.organization_name ?? "—"}</td>
                      <td className="py-2 pr-3">{STATUS_LABELS[row.status]}</td>
                      <td className="py-2 pr-3">{row.campaign_name}</td>
                      <td className="py-2 pr-3">{row.country ?? "—"}</td>
                      <td className="py-2 pr-3">{formatDate(row.deadline_at)}</td>
                      <td className="py-2 pr-3">{formatDate(row.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {total > PAGE_SIZE && (
            <div className="flex gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
              >
                Previous
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={offset + PAGE_SIZE >= total}
                onClick={() => setOffset(offset + PAGE_SIZE)}
              >
                Next
              </Button>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
