// The page's ink-and-paper surface choice: System (follows OS), Paper (warm light), or Night (warm charcoal).
// Stored in this browser only; when storage is blocked, the choice lasts for this session.

export type Theme = "system" | "light" | "dark";

export const THEME_KEY = "chat-harness.theme";

export const THEME_LABELS: Record<Theme, string> = {
  system: "System",
  light: "Paper",
  dark: "Night",
};

export function readTheme(): Theme {
  try {
    const v = localStorage.getItem(THEME_KEY);
    if (v === "light" || v === "dark" || v === "system") return v;
  } catch {
    // storage blocked
  }
  return "system";
}

export function applyTheme(theme: Theme): void {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  if (theme === "system") root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", theme);
}

export function writeTheme(theme: Theme): void {
  applyTheme(theme);
  try {
    if (theme === "system") localStorage.removeItem(THEME_KEY);
    else localStorage.setItem(THEME_KEY, theme);
  } catch {
    // storage blocked
  }
}

export function nextTheme(current: Theme): Theme {
  return current === "system" ? "light" : current === "light" ? "dark" : "system";
}
