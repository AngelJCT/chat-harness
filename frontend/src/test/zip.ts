// Reads back a zip the page wrote (T51a), independently of docx.ts: walks the central directory, checks each
// entry's CRC-32 against its bytes, and returns the entries by name, in central-directory order.

function crc(bytes: Uint8Array): number {
  let c = ~0;
  for (const byte of bytes) {
    c ^= byte;
    for (let k = 0; k < 8; k++) c = (c >>> 1) ^ (0xedb88320 & -(c & 1));
  }
  return ~c >>> 0;
}

export interface Entry {
  name: string;
  data: Uint8Array;
  method: number;
  flags: number;
  crcMatches: boolean;
}

export function unzip(zip: Uint8Array): Entry[] {
  const view = new DataView(zip.buffer, zip.byteOffset, zip.byteLength);
  const end = zip.length - 22; // no archive comment
  if (view.getUint32(end, true) !== 0x06054b50) throw new Error("no end of central directory record");
  const count = view.getUint16(end + 10, true);
  let at = view.getUint32(end + 16, true);
  const decoder = new TextDecoder("utf-8", { fatal: true });
  const out: Entry[] = [];
  for (let k = 0; k < count; k++) {
    if (view.getUint32(at, true) !== 0x02014b50) throw new Error(`no central directory entry ${k}`);
    const flags = view.getUint16(at + 8, true);
    const method = view.getUint16(at + 10, true);
    const expected = view.getUint32(at + 16, true);
    const size = view.getUint32(at + 20, true);
    const nameLength = view.getUint16(at + 28, true);
    const extra = view.getUint16(at + 30, true);
    const comment = view.getUint16(at + 32, true);
    const local = view.getUint32(at + 42, true);
    const name = decoder.decode(zip.subarray(at + 46, at + 46 + nameLength));
    if (view.getUint32(local, true) !== 0x04034b50) throw new Error(`no local header for ${name}`);
    const start = local + 30 + view.getUint16(local + 26, true) + view.getUint16(local + 28, true);
    const data = zip.subarray(start, start + size);
    out.push({ name, data, method, flags, crcMatches: crc(data) === expected && view.getUint32(local + 14, true) === expected });
    at += 46 + nameLength + extra + comment;
  }
  return out;
}

export const textOf = (entries: Entry[], name: string) =>
  new TextDecoder().decode(entries.find((e) => e.name === name)!.data);
