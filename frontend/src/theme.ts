// The page's ink-and-paper surface choice: System (follows OS), Paper (warm light), or Night (warm charcoal),
// paired with a press ink edition: Cobalt (default), Copyedit (vermilion red-pencil), or Studio (aged brass).
// Stored in this browser only; when storage is blocked, the choice lasts for this session.

export type Theme = "system" | "light" | "dark";
export type Edition = "cobalt" | "copyedit" | "brass";

export const THEME_KEY = "chat-harness.theme";
export const EDITION_KEY = "chat-harness.edition";

export const THEME_LABELS: Record<Theme, string> = {
  system: "System",
  light: "Paper",
  dark: "Night",
};

export const EDITION_LABELS: Record<Edition, string> = {
  cobalt: "Cobalt",
  copyedit: "Copyedit",
  brass: "Studio Brass",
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

export function readEdition(): Edition {
  try {
    const v = localStorage.getItem(EDITION_KEY);
    if (v === "cobalt" || v === "copyedit" || v === "brass") return v;
  } catch {
    // storage blocked
  }
  return "cobalt";
}

export function applyEdition(edition: Edition): void {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  if (edition === "cobalt") root.removeAttribute("data-edition");
  else root.setAttribute("data-edition", edition);
}

export function writeEdition(edition: Edition): void {
  applyEdition(edition);
  try {
    if (edition === "cobalt") localStorage.removeItem(EDITION_KEY);
    else localStorage.setItem(EDITION_KEY, edition);
  } catch {
    // storage blocked
  }
}

export function nextEdition(current: Edition): Edition {
  return current === "cobalt" ? "copyedit" : current === "copyedit" ? "brass" : "cobalt";
}
