import { CopyButton } from "@/components/research";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/ui/form";
import type { Draft } from "@/lib/api";

export type DraftFields = Pick<Draft, "subject" | "body" | "resume_id">;

/** What the user typed when somebody else, mostly their own other tab, had saved the draft before. */
export interface UnsavedChanges {
  text: Pick<DraftFields, "subject" | "body"> | null;
  resume: boolean;
}

/** What gets lost when `current` takes the place of the version that was `shown`. */
export function unsavedChanges(typed: DraftFields, shown: Draft, current: Draft): UnsavedChanges | null {
  const lost = (field: keyof DraftFields) =>
    typed[field] !== shown[field] && typed[field] !== current[field];
  const text = lost("subject") || lost("body") ? { subject: typed.subject, body: typed.body } : null;
  const resume = lost("resume_id");
  return text || resume ? { text, resume } : null;
}

export function UnsavedDraft({
  unsaved,
  onUse,
}: {
  unsaved: UnsavedChanges;
  /** Left out when the draft cannot be changed any more. */
  onUse?: (text: Pick<DraftFields, "subject" | "body">) => void;
}) {
  const { text, resume } = unsaved;
  return (
    <Alert variant="warning" className="space-y-2">
      <p className="font-medium">Your changes were not saved</p>
      {text && (
        <>
          <p>The message below is the current one. This is what you typed:</p>
          <p className="break-words">{`Subject: ${text.subject}`}</p>
          <textarea
            aria-label="What you typed"
            readOnly
            className="min-h-32 w-full rounded-md border bg-card p-2 text-sm text-card-foreground"
            value={text.body}
          />
          <div className="flex flex-wrap gap-2">
            <CopyButton text={text.body} label="Copy my text" />
            {onUse && (
              <Button size="sm" variant="outline" onClick={() => onUse(text)}>
                Use my text
              </Button>
            )}
          </div>
        </>
      )}
      {resume && <p>Choose the résumé again.</p>}
    </Alert>
  );
}
