import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { TagInput } from "@/components/TagInput";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Input, Label, Select } from "@/components/ui/form";
import { api, type ImportResult } from "@/lib/api";

// Imports from public sources that ProspectAI reads itself, without Claude.
export function PublicSourcesCard() {
  const navigate = useNavigate();
  const [board, setBoard] = useState({ source: "greenhouse" as "greenhouse" | "lever", name: "", organization: "" });
  const [boardKeywords, setBoardKeywords] = useState<string[]>([]);
  const [cordisKeywords, setCordisKeywords] = useState<string[]>([]);
  const [cordisKind, setCordisKind] = useState<"research" | "client">("research");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const start = async (action: () => Promise<ImportResult>) => {
    setBusy(true);
    setError(null);
    try {
      const result = await action();
      navigate(`/research/${result.run.id}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const importBoard = () =>
    start(() =>
      api.importJobBoard({
        source: board.source,
        board: board.name.trim(),
        organization: board.organization.trim() || undefined,
        keywords: boardKeywords,
      }),
    );
  const searchCordis = () =>
    start(() => api.searchCordis({ keywords: cordisKeywords, kind: cordisKind }));

  return (
    <Card>
      <CardHeader>
        <CardTitle>Public sources</CardTitle>
        <CardDescription>
          ProspectAI reads these itself, without Claude. Turn each one on in{" "}
          <Link to="/settings" className="text-primary hover:underline">
            Settings
          </Link>{" "}
          first.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        {error && <Alert variant="error">{error}</Alert>}
        <section className="space-y-3" aria-labelledby="job-board-title">
          <h3 id="job-board-title" className="font-medium">
            Company job board
          </h3>
          <p className="text-sm text-muted-foreground">
            The board name is the last part of the company's careers address, for example{" "}
            <span className="font-mono">boards.greenhouse.io/<b>acme</b></span> or{" "}
            <span className="font-mono">jobs.lever.co/<b>acme</b></span>.
          </p>
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-2">
              <Label htmlFor="board-source">Board type</Label>
              <Select
                id="board-source"
                value={board.source}
                onChange={(e) => setBoard({ ...board, source: e.target.value as "greenhouse" | "lever" })}
              >
                <option value="greenhouse">Greenhouse</option>
                <option value="lever">Lever</option>
              </Select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="board-name">Board name</Label>
              <Input
                id="board-name"
                value={board.name}
                maxLength={80}
                onChange={(e) => setBoard({ ...board, name: e.target.value })}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="board-org">Company name (optional)</Label>
              <Input
                id="board-org"
                value={board.organization}
                maxLength={300}
                onChange={(e) => setBoard({ ...board, organization: e.target.value })}
              />
            </div>
          </div>
          <TagInput
            label="Only jobs mentioning (optional)"
            values={boardKeywords}
            onChange={setBoardKeywords}
            placeholder="for example Python"
          />
          <Button onClick={importBoard} disabled={busy || board.name.trim().length < 2}>
            Import open jobs
          </Button>
        </section>

        <section className="space-y-3" aria-labelledby="cordis-title">
          <h3 id="cordis-title" className="font-medium">
            EU research projects (CORDIS)
          </h3>
          <p className="text-sm text-muted-foreground">
            Finds ongoing EU-funded projects in your target countries and the organization that
            coordinates each one. Reads the CORDIS file you loaded in Settings.
          </p>
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-2">
              <Label htmlFor="cordis-kind">Save as</Label>
              <Select
                id="cordis-kind"
                value={cordisKind}
                onChange={(e) => setCordisKind(e.target.value as "research" | "client")}
              >
                <option value="research">Research prospects</option>
                <option value="client">Potential clients</option>
              </Select>
            </div>
          </div>
          <TagInput
            label="Keywords (all must match)"
            values={cordisKeywords}
            onChange={setCordisKeywords}
            placeholder="for example machine learning"
          />
          <Button onClick={searchCordis} disabled={busy || cordisKeywords.length === 0}>
            Search projects
          </Button>
        </section>
      </CardContent>
    </Card>
  );
}
