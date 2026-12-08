// @ts-check
import { useId, useRef, useState } from "react";
import "./TagInput.css";

/**
 * Trim a typed tag and collapse its inner whitespace.
 * @param {string} raw
 * @returns {string}
 */
function normalizeTag(raw) {
  return raw.trim().replace(/\s+/g, " ");
}

/**
 * A labelled list of tags that is added to and trimmed with the keyboard.
 * @param {{
 *   label: string,
 *   initialTags?: readonly string[],
 *   maxTags?: number,
 *   onChange?: (tags: string[]) => void,
 * }} props
 */
export function TagInput({ label, initialTags = [], maxTags = 5, onChange }) {
  const id = useId();
  const inputRef = useRef(/** @type {HTMLInputElement | null} */ (null));
  const [tags, setTags] = useState(() => [...initialTags]);
  const [draft, setDraft] = useState("");
  const [message, setMessage] = useState("");

  /** @param {string[]} next */
  function commit(next) {
    setTags(next);
    setMessage("");
    onChange?.(next);
  }

  function add() {
    const tag = normalizeTag(draft);
    if (tag === "") {
      return;
    }
    const lower = tag.toLowerCase();
    if (tags.some((existing) => existing.toLowerCase() === lower)) {
      setMessage("Tag already added");
    } else if (tags.length >= maxTags) {
      setMessage(`Tag limit reached (${maxTags})`);
    } else {
      commit([...tags, tag]);
      setDraft("");
    }
  }

  /** @param {import("react").KeyboardEvent<HTMLInputElement>} event */
  function handleKeyDown(event) {
    // The Enter that confirms an input-method composition belongs to it.
    if (event.nativeEvent.isComposing) {
      return;
    }
    if (event.key === "Enter" || event.key === ",") {
      event.preventDefault();
      add();
    } else if (event.key === "Backspace" && draft === "" && tags.length > 0) {
      commit(tags.slice(0, -1));
    }
  }

  /** @param {string} tag */
  function remove(tag) {
    commit(tags.filter((existing) => existing !== tag));
    inputRef.current?.focus();
  }

  return (
    <div className="tag-input">
      <label htmlFor={id}>{label}</label>
      <ul className="tag-input__list">
        {tags.map((tag) => (
          <li key={tag}>
            <span>{tag}</span>
            {/* type="button": the default type submits a surrounding form. */}
            <button type="button" aria-label={`Remove ${tag}`} onClick={() => remove(tag)}>
              ×
            </button>
          </li>
        ))}
      </ul>
      <input
        id={id}
        ref={inputRef}
        type="text"
        value={draft}
        onChange={(event) => {
          setDraft(event.target.value);
          setMessage("");
        }}
        onKeyDown={handleKeyDown}
      />
      <p role="status">{message}</p>
    </div>
  );
}
