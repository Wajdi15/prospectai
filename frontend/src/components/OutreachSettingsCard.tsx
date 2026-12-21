import { useEffect, useState } from "react";
import { REQUIREMENT_TEXT } from "@/components/outreach";
import { ExternalLink, formatDate } from "@/components/research";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Badge, Input, Label, Select } from "@/components/ui/form";
import {
  api,
  type CountryRule,
  type Options,
  type OutreachRules,
  type Requirement,
  type RuleOutcome,
  type RuleRow,
  type SuppressionEntry,
} from "@/lib/api";

const OUTCOMES: RuleOutcome[] = ["allowed", "consent", "review", "unknown"];
const REQUIREMENTS = Object.keys(REQUIREMENT_TEXT) as Requirement[];
const EMPTY_RULE: CountryRule = {
  organizational: "review",
  named: "review",
  requirements: ["identify_sender", "opt_out"],
  company_register: null,
  note: "",
};

function RuleEditor({
  row,
  outcomes,
  onSave,
  onCancel,
}: {
  row: { country: string; country_name: string; rule: CountryRule };
  outcomes: Record<RuleOutcome, string>;
  onSave: (rule: CountryRule) => void;
  onCancel: () => void;
}) {
  const [rule, setRule] = useState<CountryRule>(row.rule);
  const toggle = (requirement: Requirement) =>
    setRule((r) => ({
      ...r,
      requirements: r.requirements.includes(requirement)
        ? r.requirements.filter((x) => x !== requirement)
        : [...r.requirements, requirement],
    }));
  const id = `rule-${row.country}`;
  return (
    <div className="space-y-3 rounded-md border p-3">
      <p className="font-medium">{row.country_name}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        {(["organizational", "named"] as const).map((field) => (
          <div key={field} className="space-y-1">
            <Label htmlFor={`${id}-${field}`}>
              {field === "organizational"
                ? "Organization address (info@, contact@)"
                : "A person's published work address"}
            </Label>
            <Select
              id={`${id}-${field}`}
              value={rule[field]}
              onChange={(e) => setRule({ ...rule, [field]: e.target.value as RuleOutcome })}
            >
              {OUTCOMES.map((o) => (
                <option key={o} value={o}>
                  {outcomes[o] ?? o}
                </option>
              ))}
            </Select>
          </div>
        ))}
      </div>
      <fieldset className="space-y-1">
        <legend className="text-sm font-medium">Every client message must include</legend>
        {REQUIREMENTS.map((r) => (
          <label key={r} className="flex items-center gap-2">
            <input type="checkbox" checked={rule.requirements.includes(r)} onChange={() => toggle(r)} />
            {REQUIREMENT_TEXT[r]}
          </label>
        ))}
      </fieldset>
      <div className="space-y-1">
        <Label htmlFor={`${id}-note`}>Note</Label>
        <Input
          id={`${id}-note`}
          maxLength={600}
          value={rule.note}
          onChange={(e) => setRule({ ...rule, note: e.target.value })}
        />
      </div>
      <div className="flex gap-2">
        <Button size="sm" onClick={() => onSave(rule)}>
          Save rule
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

function RuleSummary({ rule, outcomes }: { rule: CountryRule | null; outcomes: Record<RuleOutcome, string> }) {
  if (!rule) return <span className="text-muted-foreground">No rule: no client drafts</span>;
  return (
    <span>
      Organization: {outcomes[rule.organizational] ?? rule.organizational} · Person:{" "}
      {outcomes[rule.named] ?? rule.named}
      {rule.company_register === "companies_house" && " · registered companies only"}
    </span>
  );
}

function SuppressionList() {
  const [entries, setEntries] = useState<SuppressionEntry[]>([]);
  const [kind, setKind] = useState<"email" | "domain">("email");
  const [value, setValue] = useState("");
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  const load = () => api.suppression().then(setEntries).catch(() => setEntries([]));
  useEffect(() => {
    load();
  }, []);

  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.addSuppression({ kind, value, reason: reason.trim() || null });
      setValue("");
      setReason("");
      setMessage({ kind: "info", text: "Added. Every prospect was checked again." });
      load();
    } catch (error) {
      setMessage({ kind: "error", text: (error as Error).message });
    }
  };

  return (
    <div className="space-y-3">
      <form className="grid gap-2 sm:grid-cols-[8rem_1fr_1fr_auto]" onSubmit={add}>
        <Select aria-label="Type" value={kind} onChange={(e) => setKind(e.target.value as "email" | "domain")}>
          <option value="email">Address</option>
          <option value="domain">Domain</option>
        </Select>
        <Input
          aria-label={kind === "email" ? "Email address" : "Domain"}
          placeholder={kind === "email" ? "name@example.com" : "example.com"}
          required
          maxLength={320}
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <Input
          aria-label="Reason (optional)"
          placeholder="Reason (optional)"
          maxLength={300}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
        <Button type="submit" variant="outline">
          Add
        </Button>
      </form>
      {message && <Alert variant={message.kind}>{message.text}</Alert>}
      {entries.length === 0 ? (
        <p className="text-sm text-muted-foreground">Nobody on the list.</p>
      ) : (
        <ul className="divide-y rounded-md border text-sm">
          {entries.map((entry) => (
            <li key={entry.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
              <span>
                <Badge variant="outline">{entry.kind}</Badge>{" "}
                <span className="break-all font-medium">{entry.label}</span>
                {entry.reason && <span className="text-muted-foreground"> · {entry.reason}</span>}
                <span className="block text-xs text-muted-foreground">
                  Added {formatDate(entry.created_at)}
                  {entry.expires_at && ` · until ${formatDate(entry.expires_at)}`}
                </span>
              </span>
              <Button
                size="sm"
                variant="ghost"
                onClick={async () => {
                  if (!window.confirm(`Remove ${entry.label} from the do-not-contact list?`)) return;
                  try {
                    await api.removeSuppression(entry.id);
                    load();
                  } catch (error) {
                    setMessage({ kind: "error", text: (error as Error).message });
                  }
                }}
              >
                Remove
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function OutreachSettingsCard() {
  const [data, setData] = useState<OutreachRules | null>(null);
  const [options, setOptions] = useState<Options | null>(null);
  const [editing, setEditing] = useState<{ country: string; country_name: string; rule: CountryRule } | null>(null);
  const [newCountry, setNewCountry] = useState("");
  const [cooldown, setCooldown] = useState("90");
  const [message, setMessage] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  useEffect(() => {
    api
      .outreachRules()
      .then((rules) => {
        setData(rules);
        setCooldown(String(rules.client_cooldown_days));
      })
      .catch((e: Error) => setMessage({ kind: "error", text: e.message }));
    api.options().then(setOptions).catch(() => setOptions(null));
  }, []);

  const apply = async (action: () => Promise<OutreachRules>, done: string) => {
    try {
      const rules = await action();
      setData(rules);
      setCooldown(String(rules.client_cooldown_days));
      setEditing(null);
      setMessage({ kind: "info", text: `${done} Every prospect was checked again.` });
    } catch (e) {
      setMessage({ kind: "error", text: (e as Error).message });
    }
  };

  const edit = (row: RuleRow) =>
    setEditing({
      country: row.country,
      country_name: row.country_name,
      rule: { ...EMPTY_RULE, ...(row.effective ?? {}) },
    });

  const known = new Set(data?.rules.map((r) => r.country));
  const editor = editing && (
    <RuleEditor
      key={editing.country}
      row={editing}
      outcomes={data?.outcomes ?? ({} as Record<RuleOutcome, string>)}
      onSave={(rule) =>
        apply(() => api.setRule(editing.country, rule), `Saved the rule for ${editing.country_name}.`)
      }
      onCancel={() => setEditing(null)}
    />
  );

  return (
    <Card id="outreach">
      <CardHeader>
        <CardTitle>Outreach rules</CardTitle>
        <CardDescription>
          When ProspectAI may draft an unsolicited client email. Applications to published
          openings are always allowed. For client messages, the rules of the recipient's country
          and of the country you work from (Profile) both apply, and the stricter one wins.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6 text-sm">
        <Alert variant="warning">
          These defaults summarize official guidance as reviewed on{" "}
          {data ? formatDate(`${data.reviewed}T12:00:00Z`) : "…"}. They are not legal advice, the
          law changes, and your situation (for example sole traders, or your own country) may
          differ. Check the linked sources and change any rule to match your own advice.
        </Alert>
        {message && <Alert variant={message.kind}>{message.text}</Alert>}

        <div className="space-y-2">
          <Label htmlFor="cooldown">Days between client messages to the same organization</Label>
          <div className="flex gap-2">
            <Input
              id="cooldown"
              type="number"
              min={0}
              max={3650}
              className="w-28"
              value={cooldown}
              onChange={(e) => setCooldown(e.target.value)}
            />
            <Button
              size="sm"
              variant="outline"
              disabled={!data || cooldown === String(data.client_cooldown_days) || cooldown === ""}
              onClick={() => apply(() => api.setCooldown(Number(cooldown)), "Saved.")}
            >
              Save
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">
            There is never a second message to the same address for the same prospect.
          </p>
        </div>

        {editing && !known.has(editing.country) && editor}

        {data && (
          <ul className="divide-y rounded-md border">
            {data.rules.map((row) =>
              editing?.country === row.country ? (
                <li key={row.country} className="p-2">
                  {editor}
                </li>
              ) : (
              <li key={row.country} className="space-y-1 px-3 py-2">
                <p className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{row.country_name}</span>
                  {row.override && <Badge variant="warning">Your rule</Badge>}
                </p>
                <p>
                  <RuleSummary rule={row.effective} outcomes={data.outcomes} />
                </p>
                {row.effective &&
                  row.effective.requirements.length > 0 &&
                  [row.effective.organizational, row.effective.named].includes("allowed") && (
                  <p className="text-xs text-muted-foreground">
                    Must include: {row.effective.requirements.map((r) => REQUIREMENT_TEXT[r].toLowerCase()).join(", ")}
                  </p>
                )}
                {row.effective?.note && <p className="text-xs text-muted-foreground">{row.effective.note}</p>}
                {row.sources.length > 0 && (
                  <p className="flex flex-wrap gap-x-3 text-xs">
                    {row.sources.map((url, i) => (
                      <ExternalLink key={url} href={url}>
                        Source {i + 1}
                      </ExternalLink>
                    ))}
                  </p>
                )}
                <p className="flex gap-2">
                  <Button size="sm" variant="ghost" onClick={() => edit(row)}>
                    Change
                  </Button>
                  {row.override && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() =>
                        apply(
                          () => api.resetRule(row.country),
                          row.default ? "Back to the default rule." : "Rule removed.",
                        )
                      }
                    >
                      {row.default ? "Use the default" : "Remove"}
                    </Button>
                  )}
                </p>
              </li>
              ),
            )}
          </ul>
        )}

        <div className="flex flex-wrap items-end gap-2">
          <div className="space-y-1">
            <Label htmlFor="new-rule-country">Add a rule for another country</Label>
            <Select id="new-rule-country" value={newCountry} onChange={(e) => setNewCountry(e.target.value)}>
              <option value="">Choose a country</option>
              {options?.countries
                .filter((c) => !known.has(c.code))
                .map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.name}
                  </option>
                ))}
            </Select>
          </div>
          <Button
            size="sm"
            variant="outline"
            disabled={!newCountry}
            onClick={() => {
              const name = options?.countries.find((c) => c.code === newCountry)?.name ?? newCountry;
              setEditing({ country: newCountry, country_name: name, rule: EMPTY_RULE });
              setNewCountry("");
            }}
          >
            Add rule
          </Button>
        </div>

        <div className="space-y-2 border-t pt-4">
          <p className="font-medium">Do-not-contact list</p>
          <p className="text-muted-foreground">
            Addresses, domains and organizations that never get a draft, whatever the rules say.
            Add an organization from its prospect page. A domain covers its subdomains.
          </p>
          <SuppressionList />
        </div>
      </CardContent>
    </Card>
  );
}
