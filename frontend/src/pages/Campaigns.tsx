import { useCallback, useEffect, useId, useState } from "react";
import { Link } from "react-router";
import { formatDate, labelOf } from "@/components/research";
import {
  CAMPAIGN_KIND_LABELS,
  CountryPicker,
  DEFAULT_WEIGHTS,
  STATUS_LABELS,
  WEIGHT_KEYS,
  WeightsEditor,
} from "@/components/prospects";
import { TagInput } from "@/components/TagInput";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Badge, Input, Label, Select } from "@/components/ui/form";
import {
  api,
  type Campaign,
  type CampaignInput,
  type CampaignKind,
  type Options,
  type ProspectStatus,
  type ScoringCriterion,
  type Weights,
} from "@/lib/api";

interface Draft {
  name: string;
  kind: CampaignKind;
  daily_target: number;
  target_countries: string[];
  keywords: string[];
  customWeights: boolean;
  weights: Weights;
}

const emptyDraft: Draft = {
  name: "",
  kind: "job",
  daily_target: 0,
  target_countries: [],
  keywords: [],
  customWeights: false,
  weights: DEFAULT_WEIGHTS,
};

function draftFrom(campaign: Campaign): Draft {
  return {
    name: campaign.name,
    kind: campaign.kind,
    daily_target: campaign.daily_target,
    target_countries: campaign.target_countries,
    keywords: campaign.keywords,
    customWeights: !campaign.uses_default_weights,
    weights: campaign.scoring_weights,
  };
}

function weightsTotal(weights: Weights): number {
  return WEIGHT_KEYS.reduce((sum, key) => sum + weights[key], 0);
}

function CampaignForm({
  initial,
  options,
  criteria,
  submitLabel,
  onSubmit,
  onCancel,
}: {
  initial: Draft;
  options: Options | null;
  criteria: ScoringCriterion[];
  submitLabel: string;
  onSubmit: (draft: Draft) => Promise<void>;
  onCancel?: () => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState<Draft>(initial);
  const [busy, setBusy] = useState(false);
  const update = (patch: Partial<Draft>) => setDraft((d) => ({ ...d, ...patch }));
  const invalid =
    !draft.name.trim() || (draft.customWeights && weightsTotal(draft.weights) !== 100);

  return (
    <form
      className="space-y-4"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          await onSubmit(draft);
        } finally {
          setBusy(false);
        }
      }}
    >
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="space-y-2">
          <Label htmlFor={`${id}-name`}>Name</Label>
          <Input
            id={`${id}-name`}
            value={draft.name}
            maxLength={120}
            required
            onChange={(e) => update({ name: e.target.value })}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor={`${id}-kind`}>Prospects</Label>
          <Select
            id={`${id}-kind`}
            value={draft.kind}
            onChange={(e) => update({ kind: e.target.value as CampaignKind })}
          >
            {(Object.keys(CAMPAIGN_KIND_LABELS) as CampaignKind[]).map((k) => (
              <option key={k} value={k}>
                {CAMPAIGN_KIND_LABELS[k]}
              </option>
            ))}
          </Select>
        </div>
        <div className="space-y-2">
          <Label htmlFor={`${id}-daily`}>Daily target</Label>
          <Input
            id={`${id}-daily`}
            type="number"
            min={0}
            max={200}
            value={draft.daily_target}
            onChange={(e) => update({ daily_target: Math.max(0, Number(e.target.value) || 0) })}
          />
        </div>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <CountryPicker
          label="Target countries (empty: use your profile's)"
          values={draft.target_countries}
          options={options}
          onChange={(target_countries) => update({ target_countries })}
        />
        <TagInput
          label="Keywords"
          values={draft.keywords}
          placeholder="For example: payments, FastAPI"
          onChange={(keywords) => update({ keywords })}
        />
      </div>
      <fieldset className="space-y-2">
        <legend className="text-sm font-medium">Scoring weights</legend>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={draft.customWeights}
            onChange={(e) => update({ customWeights: e.target.checked })}
          />
          Use custom weights for this campaign
        </label>
        {draft.customWeights && (
          <WeightsEditor
            value={draft.weights}
            criteria={criteria}
            onChange={(weights) => update({ weights })}
          />
        )}
      </fieldset>
      <div className="flex gap-2">
        <Button type="submit" disabled={busy || invalid}>
          {submitLabel}
        </Button>
        {onCancel && (
          <Button type="button" variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}

function input(draft: Draft): CampaignInput {
  return {
    name: draft.name.trim(),
    kind: draft.kind,
    daily_target: draft.daily_target,
    target_countries: draft.target_countries,
    keywords: draft.keywords,
    scoring_weights: draft.customWeights ? draft.weights : null,
  };
}

function StatusCounts({ counts }: { counts: Campaign["by_status"] }) {
  const entries = Object.entries(counts) as [ProspectStatus, number][];
  if (!entries.length) return null;
  return (
    <div className="flex flex-wrap gap-1">
      {entries.map(([status, count]) => (
        <Badge key={status} variant="outline">
          {STATUS_LABELS[status]}: {count}
        </Badge>
      ))}
    </div>
  );
}

export function CampaignsPage() {
  const [campaigns, setCampaigns] = useState<Campaign[] | null>(null);
  const [options, setOptions] = useState<Options | null>(null);
  const [criteria, setCriteria] = useState<ScoringCriterion[]>([]);
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);
  const [message, setMessage] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  const load = useCallback(
    () =>
      api
        .campaigns()
        .then(setCampaigns)
        .catch((e: Error) => setMessage({ kind: "error", text: e.message })),
    [],
  );

  useEffect(() => {
    load();
    api.options().then(setOptions).catch(() => setOptions(null));
    api.scoringCriteria().then(setCriteria).catch(() => setCriteria([]));
  }, [load]);

  const act = async (work: () => Promise<unknown>, success: string) => {
    try {
      await work();
      setMessage({ kind: "info", text: success });
      await load();
      return true;
    } catch (e) {
      setMessage({ kind: "error", text: (e as Error).message });
      return false;
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">Campaigns</h1>
          <p className="text-sm text-muted-foreground">
            Separate searches with their own countries, keywords and scoring weights. Research
            runs go to the campaign you pick when you start them.
          </p>
        </div>
        {!creating && <Button onClick={() => setCreating(true)}>New campaign</Button>}
      </div>

      {message && <Alert variant={message.kind}>{message.text}</Alert>}

      {creating && (
        <Card>
          <CardHeader>
            <CardTitle>New campaign</CardTitle>
          </CardHeader>
          <CardContent>
            <CampaignForm
              initial={emptyDraft}
              options={options}
              criteria={criteria}
              submitLabel="Create campaign"
              onCancel={() => setCreating(false)}
              onSubmit={async (draft) => {
                if (await act(() => api.createCampaign(input(draft)), "Campaign created.")) {
                  setCreating(false);
                }
              }}
            />
          </CardContent>
        </Card>
      )}

      {campaigns === null ? (
        <p className="text-sm">Loading…</p>
      ) : campaigns.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No campaigns yet. Create one, or start a research run: a default campaign is made for
          you.
        </p>
      ) : (
        campaigns.map((campaign) => (
          <Card key={campaign.id} className={campaign.status === "archived" ? "opacity-70" : ""}>
            <CardHeader>
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <CardTitle>{campaign.name}</CardTitle>
                  <CardDescription>
                    {labelOf(CAMPAIGN_KIND_LABELS, campaign.kind)}
                    {campaign.target_countries.length > 0 &&
                      ` · ${campaign.target_countries.join(", ")}`}
                    {campaign.daily_target > 0 && ` · ${campaign.daily_target} a day`}
                  </CardDescription>
                </div>
                <Badge variant={campaign.status === "active" ? "default" : "outline"}>
                  {campaign.status}
                </Badge>
              </div>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              {editing === campaign.id ? (
                <CampaignForm
                  initial={draftFrom(campaign)}
                  options={options}
                  criteria={criteria}
                  submitLabel="Save changes"
                  onCancel={() => setEditing(null)}
                  onSubmit={async (draft) => {
                    const saved = await act(
                      () => api.updateCampaign(campaign.id, input(draft)),
                      "Saved. Scores were recalculated.",
                    );
                    if (saved) setEditing(null);
                  }}
                />
              ) : (
                <>
                  <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-4">
                    <div>
                      <dt className="text-xs text-muted-foreground">Prospects</dt>
                      <dd className="tabular-nums">{campaign.prospect_count}</dd>
                    </div>
                    <div>
                      <dt className="text-xs text-muted-foreground">New today</dt>
                      <dd className="tabular-nums">{campaign.new_today}</dd>
                    </div>
                    <div>
                      <dt className="text-xs text-muted-foreground">Average score</dt>
                      <dd className="tabular-nums">{campaign.average_score ?? "—"}</dd>
                    </div>
                    <div>
                      <dt className="text-xs text-muted-foreground">Research runs</dt>
                      <dd>
                        {campaign.run_count}
                        {campaign.last_run_at && ` · last ${formatDate(campaign.last_run_at)}`}
                      </dd>
                    </div>
                  </dl>
                  <StatusCounts counts={campaign.by_status} />
                  {campaign.keywords.length > 0 && (
                    <p>
                      <span className="text-muted-foreground">Keywords: </span>
                      {campaign.keywords.join(", ")}
                    </p>
                  )}
                  <p className="text-muted-foreground">
                    Weights:{" "}
                    {campaign.uses_default_weights
                      ? "default (35 / 25 / 15 / 15 / 10)"
                      : WEIGHT_KEYS.map((k) => campaign.scoring_weights[k]).join(" / ")}
                  </p>
                  <div className="flex flex-wrap gap-2">
                    <Button asChild variant="outline" size="sm">
                      <Link to={`/prospects?campaign=${campaign.id}`}>View prospects</Link>
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => setEditing(campaign.id)}>
                      Edit
                    </Button>
                    {campaign.status !== "active" && (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() =>
                          act(
                            () => api.updateCampaign(campaign.id, { status: "active" }),
                            `“${campaign.name}” is active again.`,
                          )
                        }
                      >
                        Resume
                      </Button>
                    )}
                    {campaign.status === "active" && (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() =>
                          act(
                            () => api.updateCampaign(campaign.id, { status: "paused" }),
                            `“${campaign.name}” is paused. It takes no new research runs.`,
                          )
                        }
                      >
                        Pause
                      </Button>
                    )}
                    {campaign.status !== "archived" && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() =>
                          act(
                            () => api.updateCampaign(campaign.id, { status: "archived" }),
                            `“${campaign.name}” is archived. Its prospects are kept.`,
                          )
                        }
                      >
                        Archive
                      </Button>
                    )}
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() =>
                        act(
                          () => api.rescoreCampaign(campaign.id),
                          "Scores were recalculated from the stored data.",
                        )
                      }
                    >
                      Recalculate scores
                    </Button>
                    {campaign.prospect_count === 0 && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          if (window.confirm(`Delete the empty campaign “${campaign.name}”?`)) {
                            act(() => api.deleteCampaign(campaign.id), "Campaign deleted.");
                          }
                        }}
                      >
                        Delete
                      </Button>
                    )}
                  </div>
                </>
              )}
            </CardContent>
          </Card>
        ))
      )}
    </div>
  );
}
