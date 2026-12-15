import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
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
      research_run_id: 1, is_demo: true, created_at: "2026-12-15T10:00:00Z",
      summary: "Builds APIs.", location_text: "Berlin", requirements_text: '"EU work permit required."',
      posted_at: null, deadline_at: null, agent_notes: "Python matches.",
      organization: {
        id: 1, name: "Northwind Example GmbH", org_type: "company", country: "DE",
        domain: "northwind.example.com", website_url: "https://northwind.example.com",
        description: null, is_demo: true,
      },
      evidence: [{
        id: 1, source_url: "https://careers.northwind.example.com/jobs/1", source_title: "Backend Engineer",
        source_type: "official_website", retrieved_at: "2026-12-15T10:00:00Z", excerpt: "We are hiring.", is_demo: true,
      }],
      contacts: [],
      channels: [{
        id: 1, type: "published_organizational_email", value: "jobs@northwind.example.com",
        source_url: "https://northwind.example.com/careers", verified_at: null, verification_method: null,
        is_demo: true, evidence: [],
      }],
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
    expect(screen.getByText(/not independently verified/)).toBeInTheDocument();
    expect(screen.getByText("Eligibility: unknown")).toBeInTheDocument();
    expect(screen.getByText(/unverified\)/)).toBeInTheDocument();
    expect(screen.getByText("We are hiring.")).toBeInTheDocument();
  });
});
