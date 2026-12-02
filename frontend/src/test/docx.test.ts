// T51a: an answer as a Word document, read back here without docx.ts: the archive, its XML, and the text it holds.

import { describe, expect, it } from "vitest";
import { docx } from "../docx";
import { textOf, unzip } from "./zip";

const W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
const R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const URL_WITH_AMP = "https://example.test/page?a=1&b=2";

const ANSWER = [
  "## Garden notes",
  "",
  "Some **bold words** and `x = 1` and a [link here](" + URL_WITH_AMP + ") [S1].",
  "",
  "- first item",
  "1. numbered item",
  "",
  "> quoted line",
  "",
  "```py",
  "def f():",
  "    return 1",
  "",
  "\tend",
  "```",
  "",
  "---",
  "",
  "| name | value |",
  "| --- | --- |",
  "| cell one | 2 |",
  "",
  "Escapes: a < b & c > d \"q\"",
].join("\n");

function xml(source: string): Document {
  const doc = new DOMParser().parseFromString(source, "application/xml");
  expect(doc.getElementsByTagName("parsererror")).toHaveLength(0);
  return doc;
}

/** Each paragraph's style and its text, tabs as \t; the paragraph's runs with their properties. */
function paragraphs(doc: Document) {
  return [...doc.getElementsByTagNameNS(W, "p")].map((p) => {
    const style = p.getElementsByTagNameNS(W, "pStyle")[0]?.getAttributeNS(W, "val") ?? null;
    const runs = [...p.getElementsByTagNameNS(W, "r")].map((r) => ({
      text: [...r.childNodes].map((n) => (n.nodeName === "w:tab" ? "\t" : n.nodeName === "w:t" ? n.textContent : "")).join(""),
      bold: r.getElementsByTagNameNS(W, "b").length > 0,
      style: r.getElementsByTagNameNS(W, "rStyle")[0]?.getAttributeNS(W, "val") ?? null,
      link: r.parentElement?.localName === "hyperlink" ? r.parentElement.getAttributeNS(R, "id") : null,
    }));
    return { style, text: runs.map((r) => r.text).join(""), runs };
  });
}

describe("an answer as .docx", () => {
  const bytes = docx(ANSWER);
  const entries = unzip(bytes);

  it("is a zip of stored entries whose CRCs match their bytes", () => {
    expect(entries.map((e) => e.name)).toEqual([
      "[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml", "word/_rels/document.xml.rels",
    ]);
    for (const e of entries) {
      expect(e.crcMatches, e.name).toBe(true);
      expect(e.method).toBe(0);
      expect(e.flags & 0x0800).toBe(0x0800); // UTF-8 names
      xml(new TextDecoder().decode(e.data));
    }
  });

  it("holds the answer's text in its structure, without the Markdown marks", () => {
    const ps = paragraphs(xml(textOf(entries, "word/document.xml")));
    const rels = xml(textOf(entries, "word/_rels/document.xml.rels"));
    expect(ps.find((p) => p.style === "Heading2")!.text).toBe("Garden notes");

    const prose = ps.find((p) => p.text.startsWith("Some "))!;
    expect(prose.text).toBe("Some bold words and x = 1 and a link here [S1].");
    expect(prose.runs.find((r) => r.bold)!.text).toBe("bold words");
    expect(prose.runs.find((r) => r.style === "CodeChar")!.text).toBe("x = 1");
    const link = prose.runs.find((r) => r.link)!;
    expect(link.text).toBe("link here");
    const rel = [...rels.getElementsByTagName("Relationship")].find((x) => x.getAttribute("Id") === link.link)!;
    expect(rel.getAttribute("Target")).toBe(URL_WITH_AMP);
    expect(rel.getAttribute("TargetMode")).toBe("External");
    expect(textOf(entries, "word/_rels/document.xml.rels")).toContain('Target="https://example.test/page?a=1&amp;b=2"');

    expect(ps.filter((p) => p.style === "ListParagraph").map((p) => p.text)).toEqual(["•\tfirst item", "1.\tnumbered item"]);
    expect(ps.find((p) => p.style === "Quote")!.text).toBe("quoted line");
    expect(ps.filter((p) => p.style === "Code").map((p) => p.text)).toEqual(["def f():", "    return 1", "", "\tend"]);
    expect(textOf(entries, "word/document.xml")).toContain('<w:t xml:space="preserve">    return 1</w:t>');

    const doc = xml(textOf(entries, "word/document.xml"));
    const cells = [...doc.getElementsByTagNameNS(W, "tc")].map((c) => c.textContent);
    expect(cells).toEqual(["name", "value", "cell one", "2"]);
    const header = doc.getElementsByTagNameNS(W, "tr")[0];
    expect([...header.getElementsByTagNameNS(W, "r")].every((r) => r.getElementsByTagNameNS(W, "b").length)).toBe(true);
    expect(doc.getElementsByTagNameNS(W, "pBdr")).toHaveLength(1); // the rule

    expect(ps.find((p) => p.text.startsWith("Escapes"))!.text).toBe('Escapes: a < b & c > d "q"');
  });

  it("gives identical bytes for the same answer, and the same document for its CRLF form", () => {
    expect(docx(ANSWER)).toEqual(bytes);
    const crlf = unzip(docx(ANSWER.replace(/\n/g, "\r\n")));
    expect(textOf(crlf, "word/document.xml")).toBe(textOf(entries, "word/document.xml"));
  });

  it("leaves out characters XML 1.0 forbids", () => {
    const doc = textOf(unzip(docx("a\u0001b\u000bc\u001fd")), "word/document.xml");
    xml(doc);
    expect(doc).toContain(">abcd<");
  });

  it("includes bare search/replace patches as code paragraphs", () => {
    const doc = textOf(unzip(docx("<<<<<<< SEARCH\nold line\n=======\nnew line\n>>>>>>> REPLACE")), "word/document.xml");
    xml(doc);
    expect(doc).toContain("old line");
    expect(doc).toContain("new line");
  });
});
