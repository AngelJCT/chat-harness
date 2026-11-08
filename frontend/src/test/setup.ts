import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(() => {
  cleanup();
  localStorage.clear(); // the layout's per-viewer choices (panels, rail, tab, groups) start fresh in each test
});
