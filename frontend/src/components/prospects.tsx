import { useId } from "react";
import { KIND_PLURALS } from "@/components/research";
import { Button } from "@/components/ui/button";
import { Badge, Input, Label, Select } from "@/components/ui/form";
import type {
  CampaignKind,
  Options,
  ProspectStatus,
  Score,
  ScoreKey,
  ScoringCriterion,
  Weights,
} from "@/lib/api";
import { cn } from "@/lib/utils";

export const STATUS_LABELS: Record<ProspectStatus, string> = {
  new: "New",
  reviewing: "Reviewing",
  shortlisted: "Shortlisted",
  contacted: "Contacted",
  applied: "Applied",
  interviewing: "Interviewing",
  offer: "Offer",
  rejected: "Rejected",
  archived: "Archived",
};

export const STATUSES = Object.keys(STATUS_LABELS) as ProspectStatus[];
/** Everything still in play: not rejected and not archived. */
export const OPEN_STATUSES = STATUSES.filter((s) => s !== "rejected" && s !== "archived");

export const CAMPAIGN_KIND_LABELS: Record<CampaignKind, string> = {
  ...KIND_PLURALS,
  mixed: "Mixed",
};

export const DEFAULT_WEIGHTS: Weights = {
  fit: 35,
  relevance: 25,
  evidence: 15,
  location: 15,
  freshness: 10,
};

export const WEIGHT_KEYS = Object.keys(DEFAULT_WEIGHTS) as ScoreKey[];

export function scoreVariant(score: number | null): "default" | "outline" | "warning" {
  if (score === null) return "outline";
  if (score >= 70) return "default";
  return score >= 40 ? "outline" : "warning";
}

export function ScoreBadge({ score }: { score: number | null }) {
  return (
    <Badge variant={scoreVariant(score)} className="tabular-nums" title="Score out of 100">
      {score ?? "—"}
    </Badge>
  );
}

/** Every criterion with its points, weight and the reasons behind it. */
export function ScoreExplanation({ score }: { score: Score }) {
  return (
    <div className="space-y-4">
      <p className="text-sm">
        <span className="text-3xl font-semibold tabular-nums">{score.total}</span>
        <span className="text-muted-foreground"> / 100</span>
      </p>
      <ul className="space-y-3">
        {score.criteria.map((c) => (
          <li key={c.key} className="space-y-1">
            <div className="flex items-baseline justify-between gap-2 text-sm">
              <span className="font-medium">{c.label}</span>
              <span className="tabular-nums text-muted-foreground">
                {c.points} / {c.weight}
              </span>
            </div>
            <div
              className="h-2 overflow-hidden rounded bg-secondary"
              role="meter"
              aria-label={`${c.label}: ${c.points} of ${c.weight} points`}
              aria-valuemin={0}
              aria-valuemax={c.weight}
              aria-valuenow={c.points}
            >
              <div
                className="h-full bg-primary"
                style={{ width: `${c.weight ? (c.points / c.weight) * 100 : 0}%` }}
              />
            </div>
            <ul className="list-disc space-y-0.5 pl-5 text-xs text-muted-foreground">
              {c.reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted-foreground">
        Scores come from fixed rules over the stored data; nothing is guessed. Whether a contact
        may be approached is a separate check that no score can override.
      </p>
    </div>
  );
}

export function WeightsEditor({
  value,
  criteria,
  onChange,
}: {
  value: Weights;
  criteria: ScoringCriterion[];
  onChange: (weights: Weights) => void;
}) {
  const id = useId();
  const total = WEIGHT_KEYS.reduce((sum, key) => sum + (value[key] || 0), 0);
  const label = (key: ScoreKey) => criteria.find((c) => c.key === key)?.label ?? key;
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-5">
        {WEIGHT_KEYS.map((key) => (
          <div key={key} className="space-y-1">
            <Label htmlFor={`${id}-${key}`} className="text-xs">
              {label(key)}
            </Label>
            <Input
              id={`${id}-${key}`}
              type="number"
              min={0}
              max={100}
              value={value[key]}
              onChange={(e) =>
                onChange({ ...value, [key]: Math.max(0, Math.min(100, Number(e.target.value) || 0)) })
              }
            />
          </div>
        ))}
      </div>
      <p
        className={cn("text-xs", total === 100 ? "text-muted-foreground" : "text-destructive")}
        role="status"
      >
        Total: {total} / 100{total !== 100 && " — the weights must add up to 100."}
      </p>
      <Button type="button" variant="ghost" size="sm" onClick={() => onChange(DEFAULT_WEIGHTS)}>
        Use the defaults (35 / 25 / 15 / 15 / 10)
      </Button>
    </div>
  );
}

export function CountryPicker({
  label,
  values,
  options,
  onChange,
}: {
  label: string;
  values: string[];
  options: Options | null;
  onChange: (codes: string[]) => void;
}) {
  const id = useId();
  const name = (code: string) => options?.countries.find((c) => c.code === code)?.name ?? code;
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <Select
        id={id}
        value=""
        onChange={(e) => {
          const code = e.target.value;
          if (code && !values.includes(code)) onChange([...values, code]);
        }}
      >
        <option value="">Add a country…</option>
        {options?.countries
          .filter((c) => !values.includes(c.code))
          .map((c) => (
            <option key={c.code} value={c.code}>
              {c.name}
            </option>
          ))}
      </Select>
      <div className="flex flex-wrap gap-1">
        {values.map((code) => (
          <Badge key={code} variant="outline">
            {name(code)}
            <button
              type="button"
              className="ml-1 text-muted-foreground hover:text-foreground"
              aria-label={`Remove ${name(code)}`}
              onClick={() => onChange(values.filter((v) => v !== code))}
            >
              ×
            </button>
          </Badge>
        ))}
      </div>
    </div>
  );
}
