import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { UserDirectory } from "./UserDirectory";

const rootEl = document.getElementById("root");
if (rootEl) {
  createRoot(rootEl).render(
    <StrictMode>
      <UserDirectory endpoint="/api/users" />
    </StrictMode>,
  );
}
