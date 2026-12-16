import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { DemoBadge, ExternalLink, formatDateTime } from "@/components/research";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Alert, Badge, Input, Label, Select } from "@/components/ui/form";
import { api, type EvidenceRow, type SourceType } from "@/lib/api";

const PAGE_SIZE = 50;
export const SOURCE_TYPE_LABELS: Record<SourceType, string> = {
  official_website: "Official website",
  job_board_api: "Job board API",
  company_registry: "Company register",
  research_database: "Research database",
  public_dataset: "Public dataset",
  web_search: "Web search",
};
const SUPPORT_LABELS: Record<EvidenceRow["supports"]["kind"], string> = {
  opportunity: "Opportunity",
  organization: "Organization",
  contact: "Person",
  channel: "Contact channel",
  none: "Removed record",
};

export function EvidencePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const prospectId = Number(searchParams.get("prospect")) || undefined;
  const runId = Number(searchParams.get("run")) || undefined;
  const [text, setText] = useState("");
  const [sourceType, setSourceType] = useState<SourceType | "">("");
  const [includeDemo, setIncludeDemo] = useState(true);
  const [offset, setOffset] = useState(0);
  const [rows, setRows] = useState<EvidenceRow[]>([]);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => setOffset(0), [text, sourceType, includeDemo, prospectId, runId]);

  useEffect(() => {
    const timer = setTimeout(() => {
      api
        .evidence({
          q: text.trim(),
          source_type: sourceType,
          include_demo: includeDemo,
          prospect_id: prospectId,
          research_run_id: runId,
          limit: PAGE_SIZE,
          offset,
        })
        .then((page) => {
          setRows(page.items);
          setTotal(page.total);
          setError(null);
        })
        .catch((e: Error) => setError(e.message));
    }, 200);
    return () => clearTimeout(timer);
  }, [text, sourceType, includeDemo, prospectId, runId, offset]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Evidence</h1>
        <p className="text-sm text-muted-foreground">
          Every source page behind your prospects, people and contact channels, with the excerpt
          that was copied from it and when it was read. Open the source to check it yourself.
        </p>
      </div>
      {(prospectId || runId) && (
        <Alert>
          Showing evidence for {prospectId ? `prospect #${prospectId}` : `research run #${runId}`}.{" "}
          <button
            type="button"
            className="text-primary hover:underline"
            onClick={() => setSearchParams({})}
          >
            Show all evidence
          </button>
        </Alert>
      )}
      <div className="flex flex-wrap items-end gap-4">
        <div className="min-w-56 flex-1 space-y-1">
          <Label htmlFor="evidence-search">Search address, title or excerpt</Label>
          <Input
            id="evidence-search"
            type="search"
            maxLength={200}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="evidence-type">Source type</Label>
          <Select
            id="evidence-type"
            value={sourceType}
            onChange={(e) => setSourceType(e.target.value as SourceType | "")}
          >
            <option value="">Any</option>
            {(Object.keys(SOURCE_TYPE_LABELS) as SourceType[]).map((t) => (
              <option key={t} value={t}>
                {SOURCE_TYPE_LABELS[t]}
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
      <p className="text-sm text-muted-foreground" role="status">
        {total} source{total === 1 ? "" : "s"}
      </p>
      <div className="space-y-3">
        {rows.map((row) => (
          <Card key={row.id}>
            <CardContent className="space-y-2 pt-4 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant="outline">{SUPPORT_LABELS[row.supports.kind]}</Badge>
                {row.supports.prospect_id ? (
                  <Link
                    className="font-medium text-primary hover:underline"
                    to={`/prospects/${row.supports.prospect_id}`}
                  >
                    {row.supports.label}
                  </Link>
                ) : (
                  <span className="font-medium">{row.supports.label}</span>
                )}
                {row.is_demo && <DemoBadge />}
              </div>
              <p>
                <ExternalLink href={row.source_url}>{row.source_title ?? row.source_url}</ExternalLink>
              </p>
              {row.excerpt && (
                <blockquote className="border-l-2 pl-3 text-muted-foreground">{row.excerpt}</blockquote>
              )}
              <p className="text-xs text-muted-foreground">
                {SOURCE_TYPE_LABELS[row.source_type as SourceType] ?? row.source_type} · read{" "}
                {formatDateTime(row.retrieved_at)}
                {row.research_run_id && (
                  <>
                    {" · "}
                    <Link className="hover:underline" to={`/research/${row.research_run_id}`}>
                      run #{row.research_run_id}
                    </Link>
                  </>
                )}
              </p>
            </CardContent>
          </Card>
        ))}
      </div>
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
    </div>
  );
}
