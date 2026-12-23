import { useEffect, useState } from "react";
import { BrowserRouter, Navigate, NavLink, Route, Routes, useNavigate } from "react-router";
import { Alert, Badge } from "@/components/ui/form";
import { api, type Profile } from "@/lib/api";
import { cn } from "@/lib/utils";
import { AnalyticsPage } from "@/pages/Analytics";
import { CampaignsPage } from "@/pages/Campaigns";
import { Dashboard } from "@/pages/Dashboard";
import { DraftPage, DraftsPage } from "@/pages/Drafts";
import { EvidencePage } from "@/pages/Evidence";
import { FactsPage } from "@/pages/Facts";
import { HistoryPage } from "@/pages/History";
import { Onboarding } from "@/pages/Onboarding";
import { ProfilePage } from "@/pages/Profile";
import { ProspectDetailPage } from "@/pages/ProspectDetail";
import { ProspectsPage } from "@/pages/Prospects";
import { ResearchPage } from "@/pages/Research";
import { ResearchRunPage } from "@/pages/ResearchRunPage";
import { ResumePage, ResumesPage } from "@/pages/Resumes";
import { SettingsPage } from "@/pages/Settings";
import { TrackerPage } from "@/pages/Tracker";

const NAV = [
  { to: "/", label: "Dashboard" },
  { to: "/research", label: "Research" },
  { to: "/campaigns", label: "Campaigns" },
  { to: "/prospects", label: "Prospects" },
  { to: "/drafts", label: "Drafts" },
  { to: "/resumes", label: "Résumés" },
  { to: "/tracker", label: "Tracker" },
  { to: "/analytics", label: "Analytics" },
  { to: "/history", label: "History" },
  { to: "/evidence", label: "Evidence" },
  { to: "/profile", label: "Profile" },
  { to: "/settings", label: "Settings" },
];

function Shell({ profile, children }: { profile: Profile; children: React.ReactNode }) {
  return (
    <div className="min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:p-2">
        Skip to content
      </a>
      <header className="border-b bg-card">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-3">
            <span className="text-lg font-semibold">ProspectAI</span>
            <Badge variant="outline">Local only</Badge>
            {profile.is_demo && <Badge variant="warning">Demo data (fictional)</Badge>}
          </div>
          <nav aria-label="Main">
            <ul className="flex flex-wrap gap-1">
              {NAV.map((item) => (
                <li key={item.to}>
                  <NavLink
                    to={item.to}
                    end={item.to === "/"}
                    className={({ isActive }) =>
                      cn(
                        "rounded-md px-3 py-2 text-sm hover:bg-accent",
                        isActive && "bg-accent font-medium",
                      )
                    }
                  >
                    {item.label}
                  </NavLink>
                </li>
              ))}
            </ul>
          </nav>
        </div>
      </header>
      <main id="main" className="mx-auto max-w-5xl px-4 py-8">
        {children}
      </main>
    </div>
  );
}

function AppRoutes() {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();

  const reload = () =>
    api
      .getProfile()
      .then(setProfile)
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));

  useEffect(() => {
    reload();
  }, []);

  if (loading) return <p className="p-8 text-sm text-muted-foreground">Loading…</p>;
  if (error) {
    return (
      <div className="mx-auto max-w-xl p-8">
        <Alert variant="error">
          Cannot reach the local ProspectAI server: {error}. Start it with the start script.
        </Alert>
      </div>
    );
  }

  if (!profile?.onboarding_completed) {
    return (
      <Routes>
        <Route
          path="/onboarding"
          element={
            <Onboarding
              profile={profile}
              onComplete={(done) => {
                setProfile(done);
                navigate("/");
              }}
            />
          }
        />
        <Route path="*" element={<Navigate to="/onboarding" replace />} />
      </Routes>
    );
  }

  return (
    <Shell profile={profile}>
      <Routes>
        <Route path="/" element={<Dashboard profile={profile} />} />
        <Route path="/research" element={<ResearchPage profile={profile} />} />
        <Route path="/research/:id" element={<ResearchRunPage />} />
        <Route path="/campaigns" element={<CampaignsPage />} />
        <Route path="/history" element={<HistoryPage />} />
        <Route path="/evidence" element={<EvidencePage />} />
        <Route path="/prospects" element={<ProspectsPage />} />
        <Route path="/prospects/:id" element={<ProspectDetailPage profile={profile} />} />
        <Route path="/drafts" element={<DraftsPage />} />
        <Route path="/drafts/:id" element={<DraftPage />} />
        <Route path="/resumes" element={<ResumesPage />} />
        <Route path="/resumes/:id" element={<ResumePage profile={profile} />} />
        <Route path="/tracker" element={<TrackerPage />} />
        <Route path="/analytics" element={<AnalyticsPage />} />
        <Route path="/profile" element={<ProfilePage profile={profile} onChange={reload} />} />
        <Route path="/profile/facts" element={<FactsPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Shell>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  );
}
