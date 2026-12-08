// Grader-owned: render a TagInput holding 2 000 tags, 50 times.
import { renderToStaticMarkup } from "react-dom/server";
import { TagInput } from "../src/TagInput.jsx";

const tags = Array.from({ length: 2000 }, (_, i) => `tag ${i}`);
let html = "";
for (let i = 0; i < 50; i += 1) {
  html = renderToStaticMarkup(<TagInput label="Skills" initialTags={tags} maxTags={5000} />);
}
process.stdout.write(`${(html.match(/<li/g) ?? []).length}\n`);
