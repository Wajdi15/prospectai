import { Check, Copy, ExternalLink as ExternalIcon } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/form";
import type { ChannelType, ProspectKind, RunStatus } from "@/lib/api";

export const KIND_LABELS: Record<ProspectKind, string> = {
  job: "Job",
  client: "Client",
  research: "Research",
  startup: "Startup",
  professor: "Professor",
};

/** The types in filters and for campaigns. */
export const KIND_PLURALS: Record<ProspectKind, string> = {
  job: "Jobs",
  client: "Clients",
  research: "Research",
  startup: "Startups",
  professor: "Professors",
};

/** A value this version does not know is shown by its own name instead of breaking the page. */
export function labelOf(labels: Partial<Record<string, string>>, value: string): string {
  return labels[value] ?? value.replaceAll("_", " ");
}

/** Startups and professors: the user writes to them without an advertised job. */
export function isDirect(kind: string | null): boolean {
  return kind === "startup" || kind === "professor";
}

export const CHANNEL_LABELS: Record<ChannelType, string> = {
  published_professional_email: "Published professional email",
  published_organizational_email: "Published organizational email",
  verified_email: "Independently verified email",
  unverified_email: "Unverified email",
  application_url: "Official application or contact page",
  business_phone: "Published business phone",
  contact_form: "Contact form",
};

export const MODE_LABELS: Record<string, string> = {
  cowork: "Cowork",
  claude_code: "Claude Code",
  manual: "Manual chat",
  adapter: "Source adapter",
};

const STATUS_TEXT: Record<RunStatus, string> = {
  pending: "Pending",
  exported: "Waiting for results",
  running: "Running",
  imported: "Imported",
  failed: "Failed",
  cancelled: "Cancelled",
};

export function RunStatusBadge({ status }: { status: RunStatus }) {
  const variant = status === "failed" ? "warning" : status === "imported" ? "default" : "outline";
  return <Badge variant={variant}>{STATUS_TEXT[status]}</Badge>;
}

export function DemoBadge() {
  return <Badge variant="warning">Demo (fictional)</Badge>;
}

export function isWebPage(href: string): boolean {
  try {
    return ["http:", "https:"].includes(new URL(href).protocol);
  } catch {
    return false;
  }
}

/** Links only to http(s) pages. Anything else is shown as plain text. */
export function ExternalLink({ href, children }: { href: string; children?: React.ReactNode }) {
  if (!isWebPage(href)) return <span className="break-all">{children ?? href}</span>;
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer nofollow"
      className="inline-flex items-center gap-1 break-all text-primary underline-offset-4 hover:underline"
    >
      {children ?? href}
      <ExternalIcon className="size-3 shrink-0" aria-hidden />
      <span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      onClick={async () => {
        await navigator.clipboard.writeText(text);
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
      }}
    >
      {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
      {copied ? "Copied" : label}
    </Button>
  );
}

export function formatDate(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleDateString();
}

export function formatDateTime(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}
