import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import { TagInput } from "./TagInput.jsx";

afterEach(cleanup);

test("adds a normalized tag on Enter", () => {
  render(<TagInput label="Skills" />);
  const input = screen.getByLabelText("Skills");
  fireEvent.change(input, { target: { value: "  type   safety " } });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(screen.getByRole("button", { name: "Remove type safety" })).toBeTruthy();
  expect(input.value).toBe("");
});

test("refuses a duplicate and says why", () => {
  render(<TagInput label="Skills" initialTags={["React"]} />);
  const input = screen.getByLabelText("Skills");
  fireEvent.change(input, { target: { value: "react" } });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(screen.getByRole("status").textContent).toBe("Tag already added");
});
