import { X } from "lucide-react";
import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge, Input, Label } from "@/components/ui/form";

interface TagInputProps {
  label: string;
  values: string[];
  onChange: (values: string[]) => void;
  placeholder?: string;
  maxLength?: number;
  /** The greatest number of values. */
  max?: number;
  /** What the caller takes even when the greatest number is reached. */
  unlimited?: (value: string) => boolean;
  /** For a caller that also uses what is typed but not added yet. */
  text?: string;
  onTextChange?: (text: string) => void;
}

/** Two values that differ only in spaces are the same one. */
export function cleanTag(text: string): string {
  return text.trim().replace(/\s+/g, " ");
}

/** Free-text list editor: type, press Enter or "Add", remove with the x button. */
export function TagInput({
  label,
  values,
  onChange,
  placeholder,
  maxLength = 120,
  max,
  unlimited,
  text,
  onTextChange,
}: TagInputProps) {
  const [ownText, setOwnText] = useState("");
  const draft = text ?? ownText;
  const setDraft = onTextChange ?? setOwnText;
  const id = useId();
  const full = max !== undefined && values.length >= max;

  const add = () => {
    const value = cleanTag(draft);
    if (!value) return;
    if (!values.some((v) => v.toLowerCase() === value.toLowerCase())) {
      // Refused text stays in the input. The input stays open for what is unlimited.
      if (full && !unlimited?.(value)) return;
      onChange([...values, value]);
    }
    setDraft("");
  };

  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <div className="flex gap-2">
        <Input
          id={id}
          value={draft}
          maxLength={maxLength}
          placeholder={placeholder}
          aria-describedby={full ? `${id}-max` : undefined}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              add();
            }
          }}
        />
        <Button type="button" variant="outline" onClick={add}>
          Add
        </Button>
      </div>
      {max !== undefined && (
        // Always there: a screen reader announces only a change inside of it.
        <p id={`${id}-max`} role="status" className={full ? "text-xs text-muted-foreground" : "sr-only"}>
          {full && `At most ${max}.`}
        </p>
      )}
      {values.length > 0 && (
        <ul className="flex flex-wrap gap-2" aria-label={`${label} list`}>
          {values.map((value) => (
            <li key={value}>
              <Badge>
                {value}
                <button
                  type="button"
                  className="rounded-sm hover:text-destructive focus-visible:outline-2"
                  aria-label={`Remove ${value}`}
                  onClick={() => onChange(values.filter((v) => v !== value))}
                >
                  <X className="size-3" aria-hidden />
                </button>
              </Badge>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
