import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router";
import { PublicSourcesCard } from "@/components/PublicSourcesCard";
import {
  DemoBadge,
  formatDateTime,
  isDirect,
  KIND_LABELS,
  labelOf,
  MODE_LABELS,
  RunStatusBadge,
} from "@/components/research";
import { TagInput } from "@/components/TagInput";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Input, Label, Select } from "@/components/ui/form";
import {
  api,
  type AgentInfo,
  type Campaign,
  type ClaudeMode,
  type FolderImport,
  type Profile,
  type ResearchRun,
} from "@/lib/api";

function folderMessage(outcomes: FolderImport[]): string {
  if (outcomes.length === 0) return "No new result files in the results folder.";
  return outcomes
    .map((o) =>
      o.status === "imported"
        ? `${o.file}: ${o.imported} imported, ${o.duplicates} duplicates, ${o.rejected} rejected`
        : `${o.file}: ${o.message}`,
    )
    .join(" · ");
}

/**
 * The campaign a run goes to when none is chosen, as `default_campaign` in
 * services/campaigns.py picks it. Undefined: the backend makes one from the profile.
 */
function defaultCampaign(campaigns: Campaign[], agent: AgentInfo | undefined): Campaign | undefined {
  const own = campaigns.filter((c) => c.kind === agent?.kind).sort((a, b) => a.id - b.id);
  return own.find((c) => c.status === "active") ?? own.find((c) => c.status === "paused");
}

/** How many results an empty field asks for, as `build_task` in services/research_tasks.py. */
function defaultCount(agent: AgentInfo, campaign: Campaign | undefined, profile: Profile): number {
  const target = campaign?.daily_target || (agent.kind && profile.daily_targets[agent.kind]) || 5;
  return Math.min(target, agent.max_count);
}

/** What a full round costs, next to the limit the user has set for a day. */
function runsNote(kind: string, count: number, mode: ClaudeMode, limit: number | null): string {
  const note =
    `A full round needs about ${1 + 2 * count} Claude runs: 1 search, then 1 email and ` +
    `1 résumé per ${labelOf(KIND_LABELS, kind).toLowerCase()}.`;
  if (limit === null) return note;
  const others =
    " It counts only Claude Code runs that ProspectAI starts, not Cowork or manual chat.";
  return `${note} Your daily limit is ${limit}.${mode === "claude_code" ? "" : others}`;
}

export function ResearchPage({ profile }: { profile: Profile }) {
  const navigate = useNavigate();
  const [allAgents, setAllAgents] = useState<AgentInfo[]>([]);
  // Agents you can start here; the Email Writer starts from a prospect page. This form cannot
  // ask for research fields yet, so an agent that needs them is left out.
  const agents = allAgents.filter((a) => a.runs_research && a.fields.length === 0);
  const [runs, setRuns] = useState<ResearchRun[]>([]);
  const [agent, setAgent] = useState("job_hunter");
  const [mode, setMode] = useState<ClaudeMode>(profile.claude_mode);
  const [position, setPosition] = useState("");
  const [count, setCount] = useState("");
  const [keywords, setKeywords] = useState<string[]>([]);
  const [organizations, setOrganizations] = useState<string[]>([]);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [campaignId, setCampaignId] = useState<number | "">("");
  const [dailyLimit, setDailyLimit] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = () =>
    api
      .runs()
      .then(setRuns)
      .catch((e: Error) => setError(e.message));

  useEffect(() => {
    api.agents().then(setAllAgents);
    api.campaigns().then(setCampaigns).catch(() => setCampaigns([]));
    api
      .researchSettings()
      .then((s) => setDailyLimit(s.claude_max_runs_per_day))
      .catch(() => setDailyLimit(null));
    reload();
  }, []);

  const selected = agents.find((a) => a.id === agent);
  const needsOrganizations = agent === "company_researcher";
  // Campaigns that can take this agent's prospects. Empty choice: the default campaign.
  const usable = campaigns.filter(
    (c) => c.status === "active" && (c.kind === "mixed" || c.kind === selected?.kind),
  );
  const campaign = usable.find((c) => c.id === campaignId);
  const goesTo = campaign ?? defaultCampaign(campaigns, selected);
  const needsPosition = Boolean(selected?.positions.length);
  const needsRole = agent === "startup_hunter" && profile.target_roles.length === 0;
  const maxCount = selected?.max_count ?? 100;
  // What the backend uses when the field stays empty. 0: not known yet.
  const emptyCount = needsOrganizations
    ? organizations.length
    : selected
      ? defaultCount(selected, goesTo, profile)
      : 0;
  const wanted = Number(count);
  const countIsValid =
    count === "" || (Number.isInteger(wanted) && wanted >= 1 && wanted <= maxCount);

  const act = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const create = () =>
    act(async () => {
      const run = await api.createRun({
        agent,
        mode,
        count: count ? Number(count) : undefined,
        keywords,
        organizations: needsOrganizations ? organizations : [],
        campaign_id: campaign?.id,
        position: position || undefined,
      });
      navigate(`/research/${run.id}`);
    });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Research</h1>
        <p className="text-sm text-muted-foreground">
          Create a research task, let Claude research it, then import the result. Results are
          checked before anything is saved; items without evidence are rejected.
        </p>
      </div>
      {error && <Alert variant="error">{error}</Alert>}
      {message && <Alert>{message}</Alert>}

      <Card>
        <CardHeader>
          <CardTitle>New research run</CardTitle>
          <CardDescription>
            The task contains at most your headline, skills, qualifications, target roles,
            industries and services, the countries, keywords and other choices below, and links to
            prospects you already have.{" "}
            {selected?.kind === "startup" && (
              <>
                For startups it also contains the names of those you already have, so that Claude
                skips them.{" "}
              </>
            )}
            Never your name, contact details, location or work authorization.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-4">
            <div className="space-y-2">
              <Label htmlFor="agent">Agent</Label>
              <Select
                id="agent"
                value={agent}
                onChange={(e) => {
                  setAgent(e.target.value);
                  setPosition(""); // the backend refuses one that the agent does not offer
                }}
              >
                {agents.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.title}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="run-campaign">Campaign</Label>
              <Select
                id="run-campaign"
                value={campaign?.id ?? ""}
                onChange={(e) => setCampaignId(Number(e.target.value) || "")}
              >
                <option value="">Default for this type</option>
                {usable.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="mode">Run with</Label>
              <Select id="mode" value={mode} onChange={(e) => setMode(e.target.value as ClaudeMode)}>
                <option value="manual">Manual chat (copy and paste)</option>
                <option value="cowork">Cowork (exchange folder)</option>
                <option value="claude_code">Claude Code (local CLI)</option>
              </Select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="count">Number of items (optional)</Label>
              <Input
                id="count"
                type="number"
                min={1}
                max={maxCount}
                value={count}
                placeholder={
                  emptyCount ? String(emptyCount) : needsOrganizations ? "one per organization" : ""
                }
                aria-invalid={!countIsValid}
                aria-describedby={countIsValid ? undefined : "count-error"}
                onChange={(e) => setCount(e.target.value)}
              />
              {!countIsValid && (
                <p id="count-error" role="alert" className="text-xs text-destructive">
                  Enter a whole number from 1 to {maxCount}.
                </p>
              )}
            </div>
            {selected && needsPosition && (
              <div className="space-y-2 sm:col-span-2">
                <Label htmlFor="position">Position</Label>
                <Select
                  id="position"
                  required
                  value={position}
                  onChange={(e) => setPosition(e.target.value)}
                >
                  <option value="">Choose a position</option>
                  {selected.positions.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.label}
                    </option>
                  ))}
                </Select>
              </div>
            )}
          </div>
          {selected && <p className="text-sm text-muted-foreground">{selected.description}</p>}
          <TagInput
            label="Extra keywords (optional)"
            values={keywords}
            onChange={setKeywords}
            placeholder="for example fintech, Rust, climate"
          />
          {needsOrganizations && (
            <TagInput
              label="Organizations to research"
              values={organizations}
              onChange={setOrganizations}
              placeholder="name or website"
              maxLength={200}
            />
          )}
          <p className="text-xs text-muted-foreground">
            {goesTo && goesTo.target_countries.length > 0
              ? `Countries: ${goesTo.target_countries.join(", ")} (from the campaign).`
              : `Countries: ${profile.target_countries.join(", ") || "none"} (from your profile).`}
            {goesTo && goesTo.keywords.length > 0 && keywords.length === 0 &&
              ` Keywords: ${goesTo.keywords.join(", ")} (from the campaign).`}
          </p>
          {selected?.kind && isDirect(selected.kind) && countIsValid && (
            <p className="text-sm text-muted-foreground">
              {runsNote(selected.kind, wanted || emptyCount, mode, dailyLimit)}
            </p>
          )}
          {needsRole && (
            <Alert variant="warning">
              {selected?.title ?? "This agent"} needs at least one target role.{" "}
              <Link to="/profile" className="font-medium underline">
                Add one in Profile
              </Link>{" "}
              first.
            </Alert>
          )}
          <Button
            onClick={create}
            disabled={
              busy ||
              !countIsValid ||
              needsRole ||
              (needsPosition && !position) ||
              (needsOrganizations && organizations.length === 0)
            }
          >
            Create research task
          </Button>
        </CardContent>
      </Card>

      <PublicSourcesCard />

      <Card>
        <CardHeader>
          <CardTitle>Results folder and demo</CardTitle>
          <CardDescription>
            Import results that Cowork or Claude Code wrote to the exchange folder, or try the
            workflow with fictional data.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            disabled={busy}
            onClick={() =>
              act(async () => {
                setMessage(folderMessage(await api.importFolder()));
                await reload();
              })
            }
          >
            Check results folder
          </Button>
          <Button
            variant="outline"
            disabled={busy}
            onClick={() =>
              act(async () => {
                const outcomes = await api.loadDemo();
                const sum = (key: "imported" | "duplicates" | "rejected") =>
                  outcomes.reduce((total, o) => total + o[key], 0);
                setMessage(
                  `Synthetic demo loaded: ${sum("imported")} imported, ${sum("duplicates")} ` +
                    `duplicate and ${sum("rejected")} rejected on purpose, to show the checks. ` +
                    "Open a run below for its report.",
                );
                await reload();
              })
            }
          >
            Load synthetic demo
          </Button>
          <Button
            variant="ghost"
            disabled={busy}
            onClick={() =>
              act(async () => {
                if (!window.confirm("Remove all demo data?")) return;
                const { removed } = await api.removeDemo();
                setMessage(`Removed ${removed} demo records.`);
                await reload();
              })
            }
          >
            Remove demo data
          </Button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Research runs</CardTitle>
        </CardHeader>
        <CardContent>
          {runs.length === 0 ? (
            <p className="text-sm text-muted-foreground">No research runs yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs text-muted-foreground">
                  <tr>
                    <th className="py-2 pr-3 font-medium">Created</th>
                    <th className="py-2 pr-3 font-medium">Agent</th>
                    <th className="py-2 pr-3 font-medium">Mode</th>
                    <th className="py-2 pr-3 font-medium">Status</th>
                    <th className="py-2 pr-3 font-medium">Imported / dup. / rejected</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.map((run) => (
                    <tr key={run.id} className="border-t">
                      <td className="py-2 pr-3">
                        <Link className="text-primary hover:underline" to={`/research/${run.id}`}>
                          {formatDateTime(run.created_at)}
                        </Link>
                      </td>
                      <td className="py-2 pr-3">
                        {allAgents.find((a) => a.id === run.agent)?.title ?? run.agent}{" "}
                        {run.is_demo && <DemoBadge />}
                      </td>
                      <td className="py-2 pr-3">{MODE_LABELS[run.mode] ?? run.mode}</td>
                      <td className="py-2 pr-3">
                        <RunStatusBadge status={run.status} />
                      </td>
                      <td className="py-2 pr-3 tabular-nums">
                        {run.imported_count} / {run.duplicate_count} / {run.rejected_count}
                      </td>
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
