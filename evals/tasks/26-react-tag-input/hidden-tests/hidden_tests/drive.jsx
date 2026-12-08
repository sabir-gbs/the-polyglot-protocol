// Grader-owned scenario driver: run one scenario and print what it observed.
// It holds actions only; the expected observations live in cases.py, which the
// runner deletes before any scenario starts.
import { readFileSync } from "node:fs";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { TagInput } from "../src/TagInput.jsx";

const calls = [];
let submits = 0;

function mount(props = {}) {
  const { container } = render(
    <form
      onSubmit={(event) => {
        event.preventDefault();
        submits += 1;
      }}
    >
      <TagInput label="Skills" onChange={(tags) => calls.push(tags)} {...props} />
    </form>,
  );
  const input = screen.getByLabelText("Skills");
  return { container, input, user: userEvent.setup({ document }) };
}

function tags(container) {
  return [...container.querySelectorAll("ul li")].map((item) => {
    const copy = item.cloneNode(true);
    copy.querySelectorAll("button").forEach((button) => button.remove());
    return copy.textContent.trim();
  });
}

function seen(container, input) {
  return {
    tags: tags(container),
    value: input.value,
    status: container.querySelector('[role="status"]')?.textContent ?? null,
    calls,
  };
}

// Every declaration with the selectors that lead to it, so nested rules and
// at-rules read the same as flat ones.
function declarations(css) {
  const plain = css
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'/g, '""');
  const found = [];
  const selectors = [];
  let text = "";
  for (const char of plain) {
    if (char === "{") {
      selectors.push(text.trim());
      text = "";
    } else if (char === ";" || char === "}") {
      if (text.trim()) found.push({ selector: selectors.join(" "), text: text.trim() });
      if (char === "}") selectors.pop();
      text = "";
    } else {
      text += char;
    }
  }
  return found;
}

const remove = (tag) => screen.getByRole("button", { name: `Remove ${tag}` });

async function act(props, actions) {
  const view = mount(props);
  await actions(view);
  return seen(view.container, view.input);
}

const scenarios = {
  initial: () => {
    const { container, input } = mount({ initialTags: ["a", "b c"] });
    remove("a");
    remove("b c");
    return seen(container, input);
  },
  label: () => ({ control: mount().input.tagName }),
  "two-instances": () => {
    render(
      <div>
        <TagInput label="First" />
        <TagInput label="Second" />
      </div>,
    );
    const ids = [...document.querySelectorAll("[id]")].map((node) => node.id);
    return {
      separate: screen.getByLabelText("First") !== screen.getByLabelText("Second"),
      uniqueIds: new Set(ids).size === ids.length,
    };
  },
  "add-enter": () => act({}, ({ user, input }) => user.type(input, "  new   tag {Enter}")),
  "add-comma": () => act({}, ({ user, input }) => user.type(input, "x,y,")),
  "enter-in-form": async () => {
    const result = await act({}, ({ user, input }) => user.type(input, "a{Enter}"));
    return { tags: result.tags, submits };
  },
  "remove-in-form": async () => {
    const result = await act({ initialTags: ["a", "b"] }, ({ user }) => user.click(remove("a")));
    return { tags: result.tags, submits };
  },
  "remove-focuses-input": async () => {
    const view = mount({ initialTags: ["a", "b"] });
    await view.user.click(remove("a"));
    return { ...seen(view.container, view.input), focused: document.activeElement === view.input };
  },
  composing: () =>
    act({}, async ({ user, input }) => {
      await user.type(input, "kana");
      // The events a browser sends around an input method's own keys.
      fireEvent.compositionStart(input);
      fireEvent.keyDown(input, { key: "Enter", keyCode: 229, isComposing: true });
      fireEvent.keyDown(input, { key: ",", keyCode: 229, isComposing: true });
      fireEvent.compositionEnd(input);
    }),
  blank: () => act({}, ({ user, input }) => user.type(input, "   {Enter}")),
  duplicate: () =>
    act({ initialTags: ["React"] }, ({ user, input }) => user.type(input, " react {Enter}")),
  limit: () =>
    act({ initialTags: ["a", "b"], maxTags: 2 }, ({ user, input }) => user.type(input, "c{Enter}")),
  "default-limit": () =>
    act({}, ({ user, input }) => user.type(input, "1,2,3,4,5,6,")),
  "typing-clears-message": () =>
    act({ initialTags: ["a"] }, ({ user, input }) => user.type(input, "a{Enter}b")),
  "backspace-empty": () =>
    act({ initialTags: ["a", "b"] }, ({ user, input }) => user.type(input, "{Backspace}")),
  "backspace-text": () =>
    act({ initialTags: ["a"] }, ({ user, input }) => user.type(input, "xy{Backspace}")),
  "no-mutation": async () => {
    const original = Object.freeze(["a"]);
    const view = mount({ initialTags: original });
    await view.user.type(view.input, "b{Enter}");
    await view.user.click(remove("a"));
    return { original, calls, distinct: calls.length === 2 && calls[0] !== calls[1] };
  },
  styles: () => {
    const rules = declarations(readFileSync("src/TagInput.css", "utf8"));
    return {
      focusOutline: rules.some(
        ({ selector, text }) =>
          selector.includes(":focus-visible") &&
          /^outline\s*:(?!\s*(?:none|0(?:px)?)(?![\w.]))/.test(text),
      ),
      wraps: rules.some(({ text }) => /^flex-wrap\s*:\s*wrap\b/.test(text)),
    };
  },
};

console.log(JSON.stringify(await scenarios[process.argv[2]]()));
process.exit(0);
