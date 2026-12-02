// An answer as a Word document (T51a, decision 4), made in the browser from the blocks the answer is drawn from
// (markdown.ts). Pure: no DOM, so it runs under plain Node too. The Markdown marks hidden on the page are left out
// here as well; citation markers such as [S1] stay as text. Equal input gives identical bytes.

import { parse, type Marks, type Span } from "./markdown";

const W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
const R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const PKG = "http://schemas.openxmlformats.org/package/2006/relationships";
const XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n';

// Characters XML 1.0 does not allow (C0 controls other than tab, LF, CR; and U+FFFE, U+FFFF).
const FORBIDDEN = /[\u0000-\u0008\u000B\u000C\u000E-\u001F￾￿]/g;
const clean = (s: string) => s.replace(FORBIDDEN, "");
const escText = (s: string) => clean(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const escAttr = (s: string) => escText(s).replace(/"/g, "&quot;");

/** Text inside a run: tabs become <w:tab/>, the rest keeps its spaces. */
function runText(s: string): string {
  return s.split("\t").map((piece) => (piece ? `<w:t xml:space="preserve">${escText(piece)}</w:t>` : "")).join("<w:tab/>");
}

interface Piece {
  text: string;
  bold: boolean;
  italic: boolean;
  code: boolean;
  link?: string;
}

export function docx(text: string): Uint8Array<ArrayBuffer> {
  const { blocks, marks } = parse(text);
  const links: string[] = []; // rId2… in order of first use; rId1 is the styles part
  const linkId = (url: string) => {
    let k = links.indexOf(url);
    if (k < 0) k = links.push(url) - 1;
    return `rId${k + 2}`;
  };
  const body: string[] = [];
  const para = (style: string | null, content: string, extra = "") =>
    `<w:p>${style || extra ? `<w:pPr>${style ? `<w:pStyle w:val="${style}"/>` : ""}${extra}</w:pPr>` : ""}${content}</w:p>`;

  for (const b of blocks) {
    switch (b.kind) {
      case "h":
        body.push(para(`Heading${b.level}`, runs(text, marks, b.span, linkId)));
        break;
      case "p":
        body.push(para("Normal", runs(text, marks, b.span, linkId)));
        break;
      case "quote":
        body.push(para("Quote", runs(text, marks, b.span, linkId)));
        break;
      case "li": {
        const left = 360 * (b.depth + 1);
        body.push(para("ListParagraph", `<w:r>${runText(b.marker)}<w:tab/></w:r>${runs(text, marks, b.span, linkId)}`,
          `<w:ind w:left="${left}" w:hanging="360"/>`));
        break;
      }
      case "code":
        // One paragraph per body line, so leading spaces and empty lines are kept as they are shown.
        for (const line of b.lines.map((l) => text.slice(l.start, l.end))) {
          body.push(para("Code", line ? `<w:r>${runText(line)}</w:r>` : ""));
        }
        break;
      case "patch": {
        const patchLines = [
          "<<<<<<< SEARCH",
          ...b.search.map((l) => text.slice(l.start, l.end)),
          "=======",
          ...b.replace.map((l) => text.slice(l.start, l.end)),
          ...(b.closed ? [">>>>>>> REPLACE"] : []),
        ];
        for (const line of patchLines) {
          body.push(para("Code", line ? `<w:r>${runText(line)}</w:r>` : ""));
        }
        break;
      }
      case "hr":
        body.push(para(null, "", '<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="auto"/></w:pBdr>'));
        break;
      case "table": {
        const columns = Math.max(...b.rows.map((row) => row.length), 1);
        const border = (side: string) => `<w:${side} w:val="single" w:sz="4" w:space="0" w:color="auto"/>`;
        const rows = b.rows.map((row, r) => {
          const cells = Array.from({ length: columns }, (_, c) => {
            const cell = row[c];
            const content = cell ? runs(text, marks, cell, linkId, r === 0) : "";
            return `<w:tc><w:tcPr><w:tcW w:w="0" w:type="auto"/></w:tcPr>${para(null, content)}</w:tc>`;
          });
          return `<w:tr>${r === 0 ? "<w:trPr><w:tblHeader/></w:trPr>" : ""}${cells.join("")}</w:tr>`;
        });
        body.push(
          `<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/><w:tblBorders>` +
          ["top", "left", "bottom", "right", "insideH", "insideV"].map(border).join("") +
          `</w:tblBorders></w:tblPr><w:tblGrid>${"<w:gridCol/>".repeat(columns)}</w:tblGrid>${rows.join("")}</w:tbl>`,
          para(null, ""), // Word wants a paragraph between a table and what follows it
        );
        break;
      }
    }
  }

  // US Letter: a chosen default (the example config's timezone is America/Puerto_Rico); Word lets the reader change it.
  const document = `${XML}<w:document xmlns:w="${W}" xmlns:r="${R}"><w:body>${body.join("")}` +
    `<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" ` +
    `w:header="708" w:footer="708" w:gutter="0"/></w:sectPr></w:body></w:document>`;
  const documentRels = `${XML}<Relationships xmlns="${PKG}">` +
    `<Relationship Id="rId1" Type="${REL}/styles" Target="styles.xml"/>` +
    links.map((url, k) => `<Relationship Id="rId${k + 2}" Type="${REL}/hyperlink" Target="${escAttr(url)}" ` +
      `TargetMode="External"/>`).join("") +
    `</Relationships>`;
  return zip([
    ["[Content_Types].xml", CONTENT_TYPES],
    ["_rels/.rels", ROOT_RELS],
    ["word/document.xml", document],
    ["word/styles.xml", STYLES],
    ["word/_rels/document.xml.rels", documentRels],
  ]);
}

/** One range's shown characters as runs, a link's runs inside one w:hyperlink. */
function runs(text: string, marks: Marks, span: Span, linkId: (url: string) => string, bold = false): string {
  const pieces: Piece[] = [];
  for (let i = span.start; i < span.end; i++) {
    if (marks.hidden[i]) continue;
    const piece: Piece = { text: text[i], bold: bold || marks.bold[i] === 1, italic: marks.italic[i] === 1,
      code: marks.code[i] === 1, link: marks.link[i] };
    const last = pieces[pieces.length - 1];
    if (last && last.bold === piece.bold && last.italic === piece.italic
      && last.code === piece.code && last.link === piece.link) last.text += piece.text;
    else pieces.push(piece);
  }
  const run = (p: Piece) => {
    const props = (p.code ? '<w:rStyle w:val="CodeChar"/>' : p.link ? '<w:rStyle w:val="Hyperlink"/>' : "")
      + (p.bold ? "<w:b/>" : "") + (p.italic ? "<w:i/>" : "");
    return `<w:r>${props ? `<w:rPr>${props}</w:rPr>` : ""}${runText(p.text)}</w:r>`;
  };
  const out: string[] = [];
  for (let k = 0; k < pieces.length; ) {
    const link = pieces[k].link;
    let m = k + 1;
    while (m < pieces.length && pieces[m].link === link) m++;
    const inner = pieces.slice(k, m).map(run).join("");
    out.push(link ? `<w:hyperlink r:id="${linkId(link)}" w:history="1">${inner}</w:hyperlink>` : inner);
    k = m;
  }
  return out.join("");
}

const CONTENT_TYPES = `${XML}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">` +
  `<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>` +
  `<Default Extension="xml" ContentType="application/xml"/>` +
  `<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>` +
  `<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>` +
  `</Types>`;

const ROOT_RELS = `${XML}<Relationships xmlns="${PKG}">` +
  `<Relationship Id="rId1" Type="${REL}/officeDocument" Target="word/document.xml"/></Relationships>`;

const MONO = '<w:rFonts w:ascii="Courier New" w:hAnsi="Courier New" w:cs="Courier New"/>';
const heading = (level: number, size: number) =>
  `<w:style w:type="paragraph" w:styleId="Heading${level}"><w:name w:val="heading ${level}"/><w:basedOn w:val="Normal"/>` +
  `<w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="240" w:after="80"/>` +
  `<w:outlineLvl w:val="${level - 1}"/></w:pPr><w:rPr><w:b/><w:sz w:val="${size}"/></w:rPr></w:style>`;

const STYLES = `${XML}<w:styles xmlns:w="${W}">` +
  `<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/>` +
  `<w:sz w:val="22"/><w:lang w:val="en-US"/></w:rPr></w:rPrDefault>` +
  `<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>` +
  `<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>` +
  [[1, 32], [2, 28], [3, 26], [4, 24], [5, 22], [6, 22]].map(([level, size]) => heading(level, size)).join("") +
  `<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/><w:qFormat/>` +
  `<w:pPr><w:ind w:left="720" w:right="720"/></w:pPr><w:rPr><w:i/></w:rPr></w:style>` +
  `<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/>` +
  `<w:qFormat/><w:pPr><w:spacing w:after="40"/></w:pPr></w:style>` +
  `<w:style w:type="paragraph" w:customStyle="1" w:styleId="Code"><w:name w:val="Code"/><w:basedOn w:val="Normal"/>` +
  `<w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr><w:rPr>${MONO}<w:sz w:val="19"/></w:rPr></w:style>` +
  `<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont"><w:name w:val="Default Paragraph Font"/>` +
  `<w:uiPriority w:val="1"/><w:semiHidden/></w:style>` +
  `<w:style w:type="character" w:customStyle="1" w:styleId="CodeChar"><w:name w:val="Code Char"/>` +
  `<w:basedOn w:val="DefaultParagraphFont"/><w:rPr>${MONO}<w:sz w:val="20"/></w:rPr></w:style>` +
  `<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/><w:basedOn w:val="DefaultParagraphFont"/>` +
  `<w:rPr><w:color w:val="0563C1"/><w:u w:val="single"/></w:rPr></w:style>` +
  `</w:styles>`;

// ---- A zip of stored entries -------------------------------------------------------------------------------------

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c >>> 0;
  }
  return table;
})();

export function crc32(bytes: Uint8Array): number {
  let c = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

// 1980-01-01 00:00, the earliest DOS date: a fixed stamp, so the same answer gives the same bytes.
const DOS_TIME = 0;
const DOS_DATE = (0 << 9) | (1 << 5) | 1;
const UTF8_NAMES = 0x0800;

// UNVERIFIED: that Word and LibreOffice open a .docx whose entries are stored (method 0, no compression) is not
// checked. Pages opens one (Angel, 2026-11-24). The format allows it; whether the other two accept it is unconfirmed.
function zip(files: [string, string][]): Uint8Array<ArrayBuffer> {
  const encoder = new TextEncoder();
  const entries = files.map(([name, content]) => {
    const nameBytes = encoder.encode(name);
    const data = encoder.encode(content);
    return { nameBytes, data, crc: crc32(data), offset: 0 };
  });
  const localSize = entries.reduce((n, e) => n + 30 + e.nameBytes.length + e.data.length, 0);
  const centralSize = entries.reduce((n, e) => n + 46 + e.nameBytes.length, 0);
  const out = new Uint8Array(localSize + centralSize + 22);
  const view = new DataView(out.buffer);
  let at = 0;
  const u16 = (v: number) => (view.setUint16(at, v, true), (at += 2));
  const u32 = (v: number) => (view.setUint32(at, v, true), (at += 4));
  const bytes = (b: Uint8Array) => (out.set(b, at), (at += b.length));

  for (const e of entries) {
    e.offset = at;
    u32(0x04034b50); u16(20); u16(UTF8_NAMES); u16(0); u16(DOS_TIME); u16(DOS_DATE);
    u32(e.crc); u32(e.data.length); u32(e.data.length); u16(e.nameBytes.length); u16(0);
    bytes(e.nameBytes);
    bytes(e.data);
  }
  const central = at;
  for (const e of entries) {
    u32(0x02014b50); u16(20); u16(20); u16(UTF8_NAMES); u16(0); u16(DOS_TIME); u16(DOS_DATE);
    u32(e.crc); u32(e.data.length); u32(e.data.length); u16(e.nameBytes.length); u16(0); u16(0);
    u16(0); u16(0); u32(0); u32(e.offset);
    bytes(e.nameBytes);
  }
  u32(0x06054b50); u16(0); u16(0); u16(entries.length); u16(entries.length);
  u32(centralSize); u32(central); u16(0);
  return out;
}
