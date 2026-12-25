import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ExternalLink } from "@/components/research";
import { api, type ProspectDetail } from "@/lib/api";
import { ProspectDetailPage } from "@/pages/ProspectDetail";

describe("ExternalLink", () => {
  it("links only to http and https pages", () => {
    render(
      <>
        <ExternalLink href="javascript:alert(1)">bad</ExternalLink>
        <ExternalLink href="https://jobs.example.com/role">good</ExternalLink>
      </>,
    );
    expect(screen.queryByRole("link", { name: /bad/ })).toBeNull();
    const good = screen.getByRole("link", { name: /good/ });
    expect(good).toHaveAttribute("rel", "noopener noreferrer nofollow");
    expect(good).toHaveAttribute("target", "_blank");
  });
});

describe("Prospect detail", () => {
  it("labels demo data and unverified channels", async () => {
    const detail: ProspectDetail = {
      id: 3, kind: "job", status: "new", title: "Backend Engineer", organization_name: "Northwind Example GmbH",
      country: "DE", remote_policy: "hybrid", url: "https://careers.northwind.example.com/jobs/1",
      evidence_count: 1, contact_count: 1, score_total: null, eligibility_status: "unknown",
      eligibility_reasons: [], follow_up_at: null,
      research_run_id: 1, is_demo: true, created_at: "2026-12-15T10:00:00Z",
      source_name: "claude_manual", campaign_id: 1, campaign_name: "Jobs",
      summary: "Builds APIs.", location_text: "Berlin", requirements_text: '"EU work permit required."',
      posted_at: null, deadline_at: null, agent_notes: "Python matches.",
      notes: null, first_seen_at: "2026-12-15T10:00:00Z", last_seen_at: "2026-12-15T10:00:00Z",
      score: null, activities: [],
      organization: {
        id: 1, name: "Northwind Example GmbH", parent_name: null, org_type: "company", country: "DE",
        domain: "northwind.example.com", website_url: "https://northwind.example.com",
        description: null, registry_source: null, registry_id: null, registry_status: null,
        is_demo: true, evidence: [],
      },
      evidence: [{
        id: 1, source_url: "https://careers.northwind.example.com/jobs/1", source_title: "Backend Engineer",
        source_type: "official_website", retrieved_at: "2026-12-15T10:00:00Z", excerpt: "We are hiring.", is_demo: true,
      }],
      contacts: [],
      channels: [{
        id: 1, type: "published_organizational_email", value: "jobs@northwind.example.com",
        source_url: "https://northwind.example.com/careers", verified_at: null, verification_method: null,
        verification_status: "not_checked", verification_detail: null, is_demo: true, evidence: [],
      }],
      signal: null, position: null, fields: [], application_policy: null, application_policy_quote: null,
    application_policy_url: null,
    };
    vi.spyOn(api, "prospect").mockResolvedValue(detail);
    render(
      <MemoryRouter initialEntries={["/prospects/3"]}>
        <Routes>
          <Route path="/prospects/:id" element={<ProspectDetailPage />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(await screen.findByText(/This is fictional demo data/)).toBeInTheDocument();
    expect(screen.getByText(/Published on a public page/)).toBeInTheDocument();
    // Demo data is never sent to a provider or fetched from the web.
    expect(screen.queryByRole("button", { name: /Check with/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Read contact pages" })).toBeNull();
    expect(screen.getByText("Not checked or unclear")).toBeInTheDocument();
    expect(screen.getByText(/unverified\)/)).toBeInTheDocument();
    expect(screen.getByText("We are hiring.")).toBeInTheDocument();
  });
});

function realDetail(): ProspectDetail {
  return {
    id: 4, kind: "client", status: "new", title: "Cargoline Example", organization_name: "Cargoline Example Ltd",
    country: "GB", remote_policy: "unknown", url: "https://www.cargoline.example.com/",
    evidence_count: 1, contact_count: 0, score_total: null, eligibility_status: "unknown",
    eligibility_reasons: [], follow_up_at: null,
    research_run_id: 2, is_demo: false, created_at: "2026-12-15T10:00:00Z",
    source_name: "claude_manual", campaign_id: 2, campaign_name: "Clients",
    summary: null, location_text: null, requirements_text: null, posted_at: null, deadline_at: null,
    agent_notes: null, notes: null, first_seen_at: null, last_seen_at: null, score: null,
    activities: [],
    organization: {
      id: 7, name: "Cargoline Example Ltd", parent_name: null, org_type: "company", country: "GB",
      domain: "cargoline.example.com", website_url: "https://www.cargoline.example.com/",
      description: null, registry_source: null, registry_id: null, registry_status: null,
      is_demo: false, evidence: [],
    },
    evidence: [],
    contacts: [],
    channels: [{
      id: 9, type: "unverified_email", value: "hello@cargoline.example.com",
      source_url: "https://www.cargoline.example.com/team", verified_at: null, verification_method: null,
      verification_status: "risky", verification_detail: "The server accepts every address.",
      is_demo: false, evidence: [],
    }],
    signal: null, position: null, fields: [], application_policy: null, application_policy_quote: null,
    application_policy_url: null,
  };
}

describe("Prospect detail with sources", () => {
  it("explains unverified addresses and verifies only on request", async () => {
    vi.spyOn(api, "prospect").mockResolvedValue(realDetail());
    const verify = vi.spyOn(api, "verifyChannel").mockResolvedValue({
      status: "risky", method: "Verifalia", detail: "The server accepts every address.",
    });
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/prospects/4"]}>
        <Routes>
          <Route path="/prospects/:id" element={<ProspectDetailPage />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(await screen.findByText(/Not seen on a public page/)).toBeInTheDocument();
    expect(screen.getByText("Risky (cannot be confirmed)")).toBeInTheDocument();
    expect(verify).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Check with Verifalia" }));
    expect(verify).toHaveBeenCalledWith(9, "verifalia");
  });

  it("links a register record only after the user picks it", async () => {
    vi.spyOn(api, "prospect").mockResolvedValue(realDetail());
    const search = vi.spyOn(api, "registrySearch").mockResolvedValue({
      candidates: [{
        source: "companies_house", registry_id: "01234567", name: "CARGOLINE EXAMPLE LTD",
        country: "GB", status: "active", summary: "Company 01234567, active",
        page_url: "https://find-and-update.company-information.service.gov.uk/company/01234567",
        name_matches: true,
      }],
      note: null,
    });
    const link = vi.spyOn(api, "registryLink").mockResolvedValue({
      created: 1, upgraded: 0, unchanged: 0, skipped: [], messages: ["Linked."], suggestions: {},
    });
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/prospects/4"]}>
        <Routes>
          <Route path="/prospects/:id" element={<ProspectDetailPage />} />
        </Routes>
      </MemoryRouter>,
    );
    // The UK register is suggested for a UK organization.
    expect(await screen.findByLabelText("Official register")).toHaveValue("companies_house");
    await user.click(screen.getByRole("button", { name: "Search register" }));
    expect(search).toHaveBeenCalledWith(7, "companies_house", "");
    expect(link).not.toHaveBeenCalled();
    await user.click(await screen.findByRole("button", { name: "This is the one" }));
    expect(link).toHaveBeenCalledWith(7, "companies_house", "01234567");
    expect(await screen.findByText("1 new, 0 upgraded, 0 already known.")).toBeInTheDocument();
  });
});
