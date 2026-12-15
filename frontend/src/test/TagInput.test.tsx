import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { TagInput } from "@/components/TagInput";

function Harness({ initial = [] as string[] }) {
  const [values, setValues] = useState(initial);
  return <TagInput label="Skills" values={values} onChange={setValues} />;
}

describe("TagInput", () => {
  it("adds values with Enter, ignores duplicates and removes values", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const input = screen.getByLabelText("Skills");

    await user.type(input, "Python{Enter}");
    await user.type(input, "python{Enter}");
    await user.type(input, "  {Enter}");
    expect(screen.getAllByRole("listitem")).toHaveLength(1);

    await user.click(screen.getByRole("button", { name: "Remove Python" }));
    expect(screen.queryByRole("listitem")).not.toBeInTheDocument();
  });
});
