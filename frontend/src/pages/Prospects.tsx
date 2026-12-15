import { useEffect, useState } from "react";
import { Link } from "react-router";
import { DemoBadge, formatDate, KIND_LABELS } from "@/components/research";
import { Card, CardContent } from "@/components/ui/card";
import { Alert, Badge, Input, Label, Select } from "@/components/ui/form";
import { api, type ProspectKind, type ProspectRow } from "@/lib/api";

export function ProspectsPage() {
  const [kind, setKind] = useState<ProspectKind | "">("");
  const [query, setQuery] = useState("");
  const [includeDemo, setIncludeDemo] = useState(true);
  const [rows, setRows] = useState<ProspectRow[]>([]);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const timer = setTimeout(() => {
      api
        .prospects({ kind, q: query.trim(), include_demo: includeDemo, limit: 100 })
        .then((page) => {
          setRows(page.items);
          setTotal(page.total);
          setError(null);
        })
        .catch((e: Error) => setError(e.message));
    }, 200);
    return () => clearTimeout(timer);
  }, [kind, query, includeDemo]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Prospects</h1>
        <p className="text-sm text-muted-foreground">
          Imported from research results, each with its source evidence. Scores and eligibility
          checks arrive in Phase 4; until then every prospect shows eligibility "unknown".
        </p>
      </div>

      <div className="flex flex-wrap items-end gap-4">
        <div className="space-y-2">
          <Label htmlFor="kind">Type</Label>
          <Select
            id="kind"
            value={kind}
            onChange={(e) => setKind(e.target.value as ProspectKind | "")}
          >
            <option value="">All</option>
            <option value="job">Jobs</option>
            <option value="client">Clients</option>
            <option value="research">Research</option>
          </Select>
        </div>
        <div className="min-w-56 flex-1 space-y-2">
          <Label htmlFor="search">Search title or organization</Label>
          <Input
            id="search"
            type="search"
            value={query}
            maxLength={100}
            onChange={(e) => setQuery(e.target.value)}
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

      {error && <Alert variant="error">{error}</Alert>}

      <Card>
        <CardContent className="pt-6">
          <p className="mb-3 text-sm text-muted-foreground" role="status">
            {total} prospect{total === 1 ? "" : "s"}
          </p>
          {rows.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              Nothing yet. Create a research run, or load the synthetic demo on the Research
              page.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs text-muted-foreground">
                  <tr>
                    <th className="py-2 pr-3 font-medium">Opportunity</th>
                    <th className="py-2 pr-3 font-medium">Organization</th>
                    <th className="py-2 pr-3 font-medium">Type</th>
                    <th className="py-2 pr-3 font-medium">Country</th>
                    <th className="py-2 pr-3 font-medium">Evidence</th>
                    <th className="py-2 pr-3 font-medium">Added</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.id} className="border-t align-top">
                      <td className="py-2 pr-3">
                        <Link className="text-primary hover:underline" to={`/prospects/${row.id}`}>
                          {row.title ?? `Prospect #${row.id}`}
                        </Link>{" "}
                        {row.is_demo && <DemoBadge />}
                      </td>
                      <td className="py-2 pr-3">{row.organization_name ?? "—"}</td>
                      <td className="py-2 pr-3">
                        <Badge variant="outline">{KIND_LABELS[row.kind]}</Badge>
                      </td>
                      <td className="py-2 pr-3">{row.country ?? "—"}</td>
                      <td className="py-2 pr-3 tabular-nums">{row.evidence_count}</td>
                      <td className="py-2 pr-3">{formatDate(row.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
