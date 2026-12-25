import { useEffect, useState } from "react";
import { isDirect } from "@/components/research";
import { Button } from "@/components/ui/button";
import { Alert, Label, Select } from "@/components/ui/form";
import { api, download, type Draft, type Resume } from "@/lib/api";

const NO_PDF = "No résumé PDF is ready for this prospect (building one needs a TeX engine)";

/** The résumés of the draft's prospect, loaded only when `wanted`. */
function useResumes(prospectId: number, wanted: boolean) {
  const [resumes, setResumes] = useState<Resume[] | null>(null);
  useEffect(() => {
    if (!wanted) return;
    let current = true;
    api
      .resumes({ prospect_id: prospectId })
      .then((rows) => current && setResumes(rows))
      .catch(() => {}); // only the number of the version is missing then
    return () => {
      current = false;
    };
  }, [prospectId, wanted]);
  return resumes;
}

/** Which résumé goes into the email file. Other drafts carry none and show nothing. */
export function ResumeSelect({
  draft,
  isEmail,
  value,
  editable,
  onChange,
}: {
  draft: Draft;
  isEmail: boolean;
  value: number | null;
  editable: boolean;
  onChange: (resumeId: number | null) => void;
}) {
  const { resume_choices: choices, resume_id: stored } = draft;
  // A résumé that was edited after it was chosen is no choice any more, but still the stored one.
  const changedSince = stored !== null && !choices.some((c) => c.id === stored);
  const resumes = useResumes(draft.prospect_id, changedSince);

  if (choices.length === 0 && !changedSince) {
    if (!editable || !isDirect(draft.prospect_kind) || !isEmail) return null;
    return <p className="text-muted-foreground">{`${NO_PDF}, so the email file has no attachment.`}</p>;
  }
  const version = resumes?.find((r) => r.id === stored)?.version;
  return (
    <div className="space-y-1">
      <Label htmlFor="draft-resume">Résumé</Label>
      <Select
        id="draft-resume"
        value={value ?? ""}
        disabled={!editable}
        onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}
      >
        <option value="">No résumé</option>
        {changedSince && (
          <option value={stored}>
            {version ? `Version ${version}, changed since` : "Chosen version, changed since"}
          </option>
        )}
        {choices.map((c) => (
          <option key={c.id} value={c.id}>
            {`Version ${c.version} (${c.language})`}
          </option>
        ))}
      </Select>
      {editable &&
        (value !== null && value === stored && draft.resume_problem ? (
          <Alert variant="warning">{draft.resume_problem}</Alert>
        ) : (
          <p className="text-xs text-muted-foreground">
            {value === null
              ? "The email file has no attachment."
              : "The PDF is attached to the email file."}
          </p>
        ))}
    </div>
  );
}

/** Copied text carries no file, so the PDF is offered next to it. */
export function PdfToAdd({ draft, isEmail }: { draft: Draft; isEmail: boolean }) {
  const [failure, setFailure] = useState<string | null>(null);

  if (!isDirect(draft.prospect_kind) || (isEmail && draft.resume_id === null)) return null;
  const pdf = isEmail
    ? draft.resume_choices.find((c) => c.id === draft.resume_id)
    : draft.pdf_to_add;
  if (!pdf) {
    // There is no final text for an email whose résumé cannot be attached.
    return isEmail ? null : (
      <p className="text-muted-foreground">{`${NO_PDF}, so there is no file to add.`}</p>
    );
  }
  return (
    <div className="space-y-2">
      <p className="font-medium">Add this PDF yourself</p>
      <Button
        size="sm"
        variant="outline"
        onClick={() => {
          setFailure(null);
          download(`/api/resumes/${pdf.id}/resume.pdf`).catch((e: Error) => setFailure(e.message));
        }}
      >
        {`Download résumé version ${pdf.version} (PDF)`}
      </Button>
      {failure && <Alert variant="error">{failure}</Alert>}
    </div>
  );
}
