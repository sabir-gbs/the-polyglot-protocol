# Task 26 (Held-Out): Accessible React Tag Input

## Public Contract
Implement the named export `TagInput` in `src/TagInput.jsx` (React 19,
JavaScript with `// @ts-check` and JSDoc types, no extra packages), its styles in
`src/TagInput.css`, and tests in `src/TagInput.test.jsx`. Do not modify the
locked package and configuration files.

### Props
- `label`: string, the visible field label.
- `initialTags`: array of strings, default empty. Never mutate it.
- `maxTags`: number, default `5`.
- `onChange`: optional; called with the new array after every change to the
  tags, and at no other time.

### Markup
- A `<label>` associated with one text `<input>`. Two `TagInput`s on a page must
  not share an id.
- A `<ul>` with one `<li>` per tag, in order, showing the tag text and a
  `<button>` whose accessible name is `Remove <tag>`.
- One element with `role="status"` that holds the current message, or nothing.

### Behaviour
- `Enter` or `,` in the input adds the typed tag. A tag is trimmed and its inner
  runs of whitespace become one space. The comma is not typed.
- While an input method is composing text, `Enter` and `,` do nothing.
- Nothing left after trimming: nothing happens and no message shows.
- Same as an existing tag ignoring case: not added; message `Tag already added`.
- Already `maxTags` tags: not added; message `Tag limit reached (<maxTags>)`.
- A rejected tag stays in the input. Typing clears the message. An added tag
  clears the input.
- `Backspace` in an empty input removes the last tag. With text in the input it
  only edits the text.
- A remove button removes its tag and moves focus to the input.
- Inside a `<form>`, neither `Enter` nor a remove button submits the form.

### Styles
The input and buttons keep a visible `:focus-visible` outline, and the tag list
wraps with `flex-wrap: wrap`.

### What the Grader Checks
- `G1`–`G3`: the commands in `GATES.md` (build, lint, type check).
- `G4`: your tests, plus grader-owned hidden scenarios that render the component
  in a DOM, act as a user, and compare what is on screen.
