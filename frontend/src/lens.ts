// The source lens: which words a sentence and its cited passage share. Plain word overlap, done in the page:
// it shows where to look in the passage, and proves nothing about whether the sentence says what the passage says.

const STOP = new Set(("the and for that this with from are was were has have had not but its their they them his her " +
  "you your our out who what when where which while will would can could should may might into over under about " +
  "than then also such more most some any all each per one two los las una uno unos unas del que por con para como " +
  "pero sus este esta estos estas fue son han hay muy mas sin sobre entre desde hasta").split(" "));
const WORD = /[\p{L}\p{N}]+(?:[.,]\p{N}+)*/gu;
const CITATION = /\[[^\]\n]*\]/g;

export const fold = (word: string) =>
  word.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replace(/(?<=\d),(?=\d)/g, "");

/** The words of a sentence worth looking for: numbers, and words of three letters or more that are not filler. */
export function keyWords(sentence: string): Set<string> {
  const out = new Set<string>();
  for (const m of sentence.replace(CITATION, " ").matchAll(WORD)) {
    const word = fold(m[0]);
    if (/\d/.test(word) || (word.length >= 3 && !STOP.has(word))) out.add(word);
  }
  return out;
}

export interface Piece {
  text: string;
  hit: boolean;
}

/** The passage cut into pieces, those that are one of the sentence's words marked. */
export function shared(sentence: string, passage: string): Piece[] {
  const words = keyWords(sentence);
  const out: Piece[] = [];
  let at = 0;
  for (const m of passage.matchAll(WORD)) {
    if (!words.has(fold(m[0]))) continue;
    if (m.index > at) out.push({ text: passage.slice(at, m.index), hit: false });
    out.push({ text: m[0], hit: true });
    at = m.index + m[0].length;
  }
  if (at < passage.length) out.push({ text: passage.slice(at), hit: false });
  return out;
}
