// T51a (DECISIONS D57, decision 16a): the page's own check of the cleaned copy the check route sends, read with the
// browser's parser. It holds no list of names: everything comes from `allowed`, the harness's
// preview_allowed.json, which the cleaner (src/chat_harness/preview.py) writes by. Names compare in lowercase:
// the parser restores SVG's mixed case.

export type Allowed = {
  elements: string[];
  svg_elements: string[];
  global_attributes: string[];
  attribute_prefixes: string[];
  element_attributes: Record<string, string[]>;
  svg_attributes: string[];
  image_address: Record<string, string>;
  image_address_prefix: string;
  image_address_blocked_prefixes: string[];
  fragment_address: Record<string, string>;
  fragment_address_prefix: string;
  meta_names: string[];
};

export type CheckResult = { ok: true } | { ok: false; found: string };

const NAME = /^[a-z][a-z0-9-]*$/;
// url( not followed, after optional spaces and at most one quote, by #: the cleaner's pattern.
const OUTSIDE_URL = /url\((?![ \t\n\r\f]*['"]?#)/i;
// UNVERIFIED: "trimmed of whitespace" read as HTML's ASCII whitespace, as the cleaner reads it.
const trim = (value: string) => value.replace(/^[ \t\n\r\f]+|[ \t\n\r\f]+$/g, "");
const CSS_SPACE = " \t\n\r\f";
const CSS_HEX = "0123456789abcdefABCDEF";
const CSS_FUNCTIONS = new Set(["url", "image-set", "-webkit-image-set"]);
const CSS_ESCAPE = /\\(?:([0-9a-fA-F]{1,6})(?:\r\n|[ \t\r\n\f])?|([^\r\n\f]))/g;

export function isAllowedImageAddress(value: string, allowed: Allowed): boolean {
  const address = trim(value).toLowerCase();
  return address.startsWith(allowed.image_address_prefix) &&
    !allowed.image_address_blocked_prefixes.some((prefix) => address.startsWith(prefix));
}

function stripCssComments(text: string): string {
  const out: string[] = [];
  let quote: string | null = null;
  let i = 0;
  while (i < text.length) {
    const c = text[i];
    if (quote !== null) {
      out.push(c);
      if (c === "\\" && i + 1 < text.length) {
        i += 1;
        out.push(text[i]);
        if (text[i] === "\r" && i + 1 < text.length && text[i + 1] === "\n") {
          i += 1;
          out.push(text[i]);
        }
      } else if (c === "\r" || c === "\n" || c === "\f") {
        quote = null;
      } else if (c === quote) {
        quote = null;
      }
      i += 1;
      continue;
    }
    if (c === "'" || c === '"') {
      quote = c;
      out.push(c);
      i += 1;
      continue;
    }
    if (c === "/" && text[i + 1] === "*") {
      const end = text.indexOf("*/", i + 2);
      i = end < 0 ? text.length : end + 2;
      out.push(" ");
      continue;
    }
    out.push(c);
    i += 1;
  }
  return out.join("");
}

function cssUnescape(text: string): string {
  return text.replace(CSS_ESCAPE, (_match, digits: string | undefined, single: string | undefined) => {
    if (digits === undefined) return single ?? "";
    const point = parseInt(digits, 16);
    if (point === 0 || point > 0x10ffff || (point >= 0xd800 && point <= 0xdfff)) return "\ufffd";
    return String.fromCodePoint(point);
  });
}

function allowedCssUrlTarget(rawArg: string, allowed: Allowed): boolean {
  let target = trim(cssUnescape(stripCssComments(rawArg)));
  if (target.length >= 2 && target[0] === target[target.length - 1] && (target[0] === "'" || target[0] === '"')) {
    target = trim(target.slice(1, -1));
  }
  return target.length > 0 &&
    (target.startsWith(allowed.fragment_address_prefix) || isAllowedImageAddress(target, allowed));
}

function cssCommentEnd(text: string, start: number): number {
  const end = text.indexOf("*/", start + 2);
  return end < 0 ? text.length : end + 2;
}

function cssStringEnd(text: string, start: number): number | null {
  const quote = text[start];
  let i = start + 1;
  while (i < text.length) {
    if (text[i] === "\\") {
      if (i + 2 < text.length && text[i + 1] === "\r" && text[i + 2] === "\n") i += 3;
      else i += i + 1 < text.length ? 2 : 1;
      continue;
    }
    if (text[i] === "\r" || text[i] === "\n" || text[i] === "\f") return i;
    if (text[i] === quote) return i + 1;
    i += 1;
  }
  return null;
}

function cssEscapeEnd(text: string, start: number): number {
  if (start + 1 >= text.length || "\r\n\f".includes(text[start + 1])) return start + 1;
  let i = start + 1;
  if (CSS_HEX.includes(text[i])) {
    let count = 0;
    while (i < text.length && count < 6 && CSS_HEX.includes(text[i])) {
      i += 1;
      count += 1;
    }
    if (i < text.length) {
      if (text[i] === "\r" && text[i + 1] === "\n") i += 2;
      else if (CSS_SPACE.includes(text[i])) i += 1;
    }
    return i;
  }
  return start + 2;
}

function ascii(c: string): boolean {
  return c.charCodeAt(0) < 128;
}

function alphanumeric(c: string): boolean {
  return /^[a-z0-9]$/i.test(c);
}

function cssName(text: string, start: number): [string, number] {
  const out: string[] = [];
  let i = start;
  while (i < text.length) {
    const c = text[i];
    if ((ascii(c) && (alphanumeric(c) || c === "_" || c === "-")) || !ascii(c)) {
      out.push(c.toLowerCase());
      i += 1;
      continue;
    }
    if (c === "\\") {
      const end = cssEscapeEnd(text, i);
      if (end === i + 1) break;
      out.push(cssUnescape(text.slice(i, end)).toLowerCase());
      i = end;
      continue;
    }
    break;
  }
  return [out.join(""), i];
}

function cssSpaceEnd(text: string, start: number): number {
  let i = start;
  while (i < text.length) {
    if (CSS_SPACE.includes(text[i])) {
      i += 1;
      continue;
    }
    if (text[i] === "/" && text[i + 1] === "*") {
      i = cssCommentEnd(text, i);
      continue;
    }
    break;
  }
  return i;
}

function cssFunctionClose(text: string, opening: number): number | null {
  let depth = 1;
  let i = opening + 1;
  while (i < text.length) {
    const c = text[i];
    if (c === "'" || c === '"') {
      const end = cssStringEnd(text, i);
      if (end === null) return null;
      i = end;
      continue;
    }
    if (c === "/" && text[i + 1] === "*") {
      i = cssCommentEnd(text, i);
      continue;
    }
    if (c === "(") depth += 1;
    else if (c === ")") {
      depth -= 1;
      if (depth === 0) return i;
    }
    i += 1;
  }
  return null;
}

function cssImportEnd(text: string, start: number): number {
  let depth = 0;
  let i = start;
  while (i < text.length) {
    const c = text[i];
    if (c === "'" || c === '"') {
      const end = cssStringEnd(text, i);
      if (end === null) return text.length;
      i = end;
      continue;
    }
    if (c === "/" && text[i + 1] === "*") {
      i = cssCommentEnd(text, i);
      continue;
    }
    if (c === "(") depth += 1;
    else if (c === ")" && depth > 0) depth -= 1;
    else if (depth === 0 && c === ";") return i + 1;
    else if (depth === 0 && (c === "\r" || c === "\n")) return i;
    i += 1;
  }
  return text.length;
}

function cssPreceded(text: string, start: number): boolean {
  return start > 0 && ascii(text[start - 1]) &&
    (alphanumeric(text[start - 1]) || text[start - 1] === "_" || text[start - 1] === "-");
}

function cssStringTarget(raw: string, allowed: Allowed): boolean {
  const target = trim(cssUnescape(raw));
  return target.length > 0 &&
    (target.startsWith(allowed.fragment_address_prefix) || isAllowedImageAddress(target, allowed));
}

function imageSetAllowed(rawArg: string, allowed: Allowed): boolean {
  let i = 0;
  while (i < rawArg.length) {
    const c = rawArg[i];
    if (c === "'" || c === '"') {
      const end = cssStringEnd(rawArg, i);
      if (end === null || rawArg[end - 1] !== c || !cssStringTarget(rawArg.slice(i + 1, end - 1), allowed)) return false;
      i = end;
      continue;
    }
    if (c === "/" && rawArg[i + 1] === "*") {
      i = cssCommentEnd(rawArg, i);
      continue;
    }
    if ((/^[a-z]$/i.test(c) || c === "_" || c === "-" || c === "\\" || !ascii(c)) && !cssPreceded(rawArg, i)) {
      const [name, end] = cssName(rawArg, i);
      if (name.length > 0) {
        const opening = cssSpaceEnd(rawArg, end);
        if (name === "url" && opening < rawArg.length && rawArg[opening] === "(") {
          const close = cssFunctionClose(rawArg, opening);
          if (close === null || !allowedCssUrlTarget(rawArg.slice(opening + 1, close), allowed)) return false;
          i = close + 1;
          continue;
        }
        i = end;
        continue;
      }
    }
    if (c === "\\") {
      i = cssEscapeEnd(rawArg, i);
      continue;
    }
    i += 1;
  }
  return true;
}

function scanCss(text: string, allowed: Allowed): { removed: number; unsafe: boolean } {
  let removed = 0;
  let unsafe = false;
  let i = 0;
  while (i < text.length) {
    const c = text[i];
    if (c === "'" || c === '"') {
      const end = cssStringEnd(text, i);
      i = end ?? text.length;
      continue;
    }
    if (c === "/" && text[i + 1] === "*") {
      i = cssCommentEnd(text, i);
      continue;
    }
    if (c === "@") {
      const [name, end] = cssName(text, i + 1);
      if (name === "import") {
        i = cssImportEnd(text, end);
        removed += 1;
        unsafe = true;
        continue;
      }
      i += 1;
      continue;
    }
    if ((/^[a-z]$/i.test(c) || c === "_" || c === "-" || c === "\\" || !ascii(c)) && !cssPreceded(text, i)) {
      const [name, end] = cssName(text, i);
      if (name.length > 0) {
        const opening = cssSpaceEnd(text, end);
        if (CSS_FUNCTIONS.has(name) && opening < text.length && text[opening] === "(") {
          const close = cssFunctionClose(text, opening);
          const rawArg = close === null ? text.slice(opening + 1) : text.slice(opening + 1, close);
          let bad = close === null;
          if (close !== null) {
            bad = name === "url" ? !allowedCssUrlTarget(rawArg, allowed) : !imageSetAllowed(rawArg, allowed);
          }
          if (bad) {
            removed += 1;
            unsafe = true;
          }
          i = close === null ? text.length : close + 1;
          continue;
        }
        i = end;
        continue;
      }
    }
    if (c === "\\") {
      i = cssEscapeEnd(text, i);
      continue;
    }
    i += 1;
  }
  return { removed, unsafe };
}

export function cssHasUnsafeAddress(text: string, allowed: Allowed): boolean {
  return scanCss(text, allowed).unsafe;
}

/** Why an attribute that survived the cleaner should not have, or null. Never its value. */
function refusedAttribute(allowed: Allowed, element: string, name: string, value: string): string | null {
  const listed =
    NAME.test(name) &&
    (allowed.global_attributes.includes(name) ||
      (allowed.element_attributes[element] ?? []).includes(name) ||
      allowed.attribute_prefixes.some((prefix) => name.startsWith(prefix)) ||
      (allowed.svg_elements.includes(element) && allowed.svg_attributes.includes(name)));
  if (!listed) return `${name} on <${element}>`;
  const address = `an address in ${name} on <${element}>`;
  if (allowed.image_address[element] === name && !isAllowedImageAddress(value, allowed)) return address;
  if (allowed.fragment_address[element] === name && !trim(value).startsWith(allowed.fragment_address_prefix))
    return address;
  if (name === "style") {
    if (cssHasUnsafeAddress(value, allowed)) return address;
  } else if (value.includes("\\") || OUTSIDE_URL.test(value)) return address;
  return null;
}

/** What a meta may carry once parsed: only charset, or only name (a listed one) and content. */
function refusedMeta(allowed: Allowed, names: string[], value: (name: string) => string): string | null {
  if (names.includes("charset")) {
    const other = names.find((n) => n !== "charset");
    return other === undefined ? null : `${other} on <meta charset>`;
  }
  if (names.includes("name") && allowed.meta_names.includes(value("name").toLowerCase())) {
    const other = names.find((n) => n !== "name" && n !== "content");
    return other === undefined ? null : `${other} on <meta name>`;
  }
  return "<meta>";
}

export function checkCleaned(cleaned: string, allowed: Allowed): CheckResult {
  const doc = new DOMParser().parseFromString(cleaned, "text/html");
  for (const el of Array.from(doc.getElementsByTagName("*"))) {
    const element = el.localName.toLowerCase();
    if (!allowed.elements.includes(element)) return { ok: false, found: `<${element}>` };
    const attributes = Array.from(el.attributes).map((a) => ({ name: a.name.toLowerCase(), value: a.value }));
    for (const { name, value } of attributes) {
      const found = refusedAttribute(allowed, element, name, value);
      if (found !== null) return { ok: false, found };
    }
    if (element === "meta") {
      const found = refusedMeta(
        allowed,
        attributes.map((a) => a.name),
        (name) => attributes.find((a) => a.name === name)?.value ?? "",
      );
      if (found !== null) return { ok: false, found };
    }
    if (element === "style" && cssHasUnsafeAddress(el.textContent ?? "", allowed)) {
      return { ok: false, found: "an address in <style>" };
    }
  }
  return { ok: true };
}
