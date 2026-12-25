import { useEffect, useState } from "react";
import { ExternalLink } from "@/components/research";
import { Button } from "@/components/ui/button";
import { Alert, Badge, Input, Label, Select } from "@/components/ui/form";
import {
  api,
  type ProspectDetail,
  type RegistryCandidate,
  type RegistrySource,
  type SourceOutcome,
} from "@/lib/api";

type Organization = NonNullable<ProspectDetail["organization"]>;

const REGISTRIES: Record<RegistrySource, string> = {
  companies_house: "Companies House (UK)",
  recherche_entreprises: "Recherche d'entreprises (France)",
  openalex: "OpenAlex / ROR (research organizations)",
};

function defaultRegistry(country: string | null): RegistrySource {
  if (country === "GB") return "companies_house";
  if (country === "FR") return "recherche_entreprises";
  return "openalex";
}

function OutcomeView({ outcome }: { outcome: SourceOutcome }) {
  const boards = Object.entries(outcome.suggestions);
  return (
    <div className="space-y-2 rounded-md border p-3 text-sm" role="status">
      <p>
        {outcome.created} new, {outcome.upgraded} upgraded, {outcome.unchanged} already known.
      </p>
      {outcome.messages.map((m) => (
        <p key={m} className="text-muted-foreground">
          {m}
        </p>
      ))}
      {boards.length > 0 && (
        <p>
          Job boards linked from the site:{" "}
          {boards.map(([source, names]) => `${source}: ${names.join(", ")}`).join("; ")}. Import their
          open jobs from the Research page.
        </p>
      )}
      {outcome.skipped.length > 0 && (
        <details>
          <summary className="cursor-pointer text-muted-foreground">
            {outcome.skipped.length} pages skipped
          </summary>
          <ul className="mt-1 list-disc pl-5 text-xs text-muted-foreground">
            {outcome.skipped.map((s) => (
              <li key={s} className="break-all">
                {s}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

export function OrganizationTools({
  organization,
  onChanged,
}: {
  organization: Organization;
  onChanged: () => void;
}) {
  const [website, setWebsite] = useState(organization.website_url ?? "");
  const [registry, setRegistry] = useState<RegistrySource>(defaultRegistry(organization.country));
  const [query, setQuery] = useState("");
  const [candidates, setCandidates] = useState<RegistryCandidate[] | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<SourceOutcome | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // The backend normalizes the address; show what it saved.
  useEffect(() => setWebsite(organization.website_url ?? ""), [organization.website_url]);

  const act = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const saveWebsite = () =>
    act(async () => {
      await api.setWebsite(organization.id, website.trim());
      onChanged();
    });
  const scan = () =>
    act(async () => {
      setOutcome(await api.scanWebsite(organization.id));
      onChanged();
    });
  const hunter = () =>
    act(async () => {
      setOutcome(await api.hunterSearch(organization.id));
      onChanged();
    });
  const search = () =>
    act(async () => {
      const result = await api.registrySearch(organization.id, registry, query.trim());
      setCandidates(result.candidates);
      setNote(result.note);
    });
  const link = (candidate: RegistryCandidate) =>
    act(async () => {
      setOutcome(await api.registryLink(organization.id, candidate.source, candidate.registry_id));
      setCandidates(null);
      onChanged();
    });

  const websiteChanged = website.trim() !== (organization.website_url ?? "");
  // A group's site is its university's, so the backend refuses to read it. Its register lookup
  // goes to the university.
  const isGroup = organization.org_type === "research_group";

  return (
    <div className="space-y-4 border-t pt-4">
      <p className="text-xs text-muted-foreground">
        Each action below runs only when you click it, using sources you turned on in Settings.
        Everything found is saved with the page it came from.
      </p>
      {error && <Alert variant="error">{error}</Alert>}
      {outcome && <OutcomeView outcome={outcome} />}

      {!isGroup && (
        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-64 flex-1 space-y-1">
            <Label htmlFor="org-website">Official website</Label>
            <Input
              id="org-website"
              type="url"
              placeholder="https://www.example.com"
              value={website}
              onChange={(e) => setWebsite(e.target.value)}
            />
          </div>
          {websiteChanged && (
            <Button variant="outline" onClick={saveWebsite} disabled={busy || website.trim().length < 4}>
              Save website
            </Button>
          )}
          <Button variant="outline" onClick={scan} disabled={busy || !organization.website_url || websiteChanged}>
            Read contact pages
          </Button>
          <Button variant="outline" onClick={hunter} disabled={busy || !organization.domain || websiteChanged}>
            Ask Hunter
          </Button>
        </div>
      )}

      <div className="space-y-2">
        {isGroup && (
          <p className="text-xs text-muted-foreground">
            Registers list the university, not the group.
          </p>
        )}
        <div className="flex flex-wrap items-end gap-2">
          <div className="space-y-1">
            <Label htmlFor="org-registry">Official register</Label>
            <Select
              id="org-registry"
              value={registry}
              onChange={(e) => {
                setRegistry(e.target.value as RegistrySource);
                setCandidates(null);
              }}
            >
              {Object.entries(REGISTRIES).map(([id, label]) => (
                <option key={id} value={id}>
                  {label}
                </option>
              ))}
            </Select>
          </div>
          <div className="min-w-48 flex-1 space-y-1">
            <Label htmlFor="org-query">Search for (optional)</Label>
            <Input
              id="org-query"
              placeholder={organization.parent_name ?? organization.name}
              value={query}
              maxLength={160}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <Button variant="outline" onClick={search} disabled={busy}>
            Search register
          </Button>
        </div>
        {organization.registry_id && (
          <p className="text-xs text-muted-foreground">
            Linked to {organization.registry_source} record {organization.registry_id}
            {organization.registry_status && ` (${organization.registry_status})`}.
          </p>
        )}
        {note && <p className="text-xs text-muted-foreground">{note}</p>}
        {candidates && candidates.length === 0 && (
          <p className="text-sm text-muted-foreground">No matching record.</p>
        )}
        {candidates && candidates.length > 0 && (
          <ul className="space-y-2">
            {candidates.map((c) => (
              <li key={c.registry_id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-2 text-sm">
                <span className="space-y-1">
                  <span className="block font-medium">
                    {c.name}{" "}
                    {!c.name_matches && <Badge variant="warning">Different name</Badge>}
                  </span>
                  <span className="block text-xs text-muted-foreground">
                    {c.summary} · <ExternalLink href={c.page_url}>Official record</ExternalLink>
                  </span>
                </span>
                <Button size="sm" variant="outline" onClick={() => link(c)} disabled={busy}>
                  This is the one
                </Button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
