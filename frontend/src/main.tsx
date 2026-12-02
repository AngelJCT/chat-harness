import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { applyEdition, applyTheme, readEdition, readTheme } from "./theme";
import "./fonts/fonts.css";
import "./styles.css";

applyTheme(readTheme());
applyEdition(readEdition());

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  </StrictMode>,
);
