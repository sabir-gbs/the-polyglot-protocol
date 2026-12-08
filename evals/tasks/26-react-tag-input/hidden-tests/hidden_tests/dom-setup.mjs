// Grader-owned: give the scenario driver a DOM before React is loaded.
import { JSDOM } from "jsdom";

const dom = new JSDOM("<!doctype html><html><body></body></html>", {
  url: "http://localhost/",
  pretendToBeVisual: true,
});
const names = [
  "document", "navigator", "HTMLElement", "HTMLInputElement", "Node", "Element",
  "Event", "KeyboardEvent", "MouseEvent", "MutationObserver",
];
for (const name of names) {
  Object.defineProperty(globalThis, name, {
    value: dom.window[name],
    configurable: true,
    writable: true,
  });
}
globalThis.window = dom.window;
globalThis.getComputedStyle = dom.window.getComputedStyle.bind(dom.window);
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
