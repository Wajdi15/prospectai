import { Alert } from "@/components/ui/form";

/** Sentences that may claim something untrue. Approval needs the user's word that they are true. */
export function DraftWarnings({
  warnings,
  confirmed,
  approved,
  disabled,
  onConfirm,
}: {
  warnings: string[];
  confirmed: boolean;
  approved: boolean;
  disabled: boolean;
  onConfirm: (confirmed: boolean) => void;
}) {
  if (warnings.length === 0) return null;
  return (
    <Alert variant="warning" className="space-y-2">
      <p className="font-medium">Check before you approve</p>
      <ul className="list-disc space-y-1 pl-5">
        {warnings.map((warning) => (
          <li key={warning}>{warning}</li>
        ))}
      </ul>
      {approved ? (
        <p>You confirmed that these sentences are true.</p>
      ) : (
        <label className="flex items-center gap-2 font-medium">
          <input
            type="checkbox"
            checked={confirmed}
            disabled={disabled}
            onChange={(e) => onConfirm(e.target.checked)}
          />
          These sentences are true
        </label>
      )}
    </Alert>
  );
}
