// A thread's mark: a small printer's device drawn from the conversation's id, so a thread can be recognised in
// the rail before its title is read. Decoration only: it carries no information the id does not, two threads
// can share one, and it is hidden from assistive technology. Drawn as inline SVG in the current text colour.

const BASES = [
  <circle key="b" cx="10" cy="10" r="7" />,
  <path key="b" d="M3 11.5 A7 7 0 0 1 17 11.5" />,
  <path key="b" d="M10 3.2 L17 16 H3 Z" />,
  <rect key="b" x="3.5" y="3.5" width="13" height="13" rx="1.5" />,
  <path key="b" d="M10 2.5 L17.5 10 L10 17.5 L2.5 10 Z" />,
  <path key="b" d="M4 5.5 H16 M4 14.5 H16" />,
  <path key="b" d="M5.5 3.5 L15.5 10 L5.5 16.5" />,
  <path key="b" d="M4 17 V9.5 A6 6 0 0 1 16 9.5 V17" />,
];
const INNERS = [
  null,
  <circle key="i" cx="10" cy="10" r="1.7" fill="currentColor" stroke="none" />,
  <path key="i" d="M7 10 H13" />,
  <path key="i" d="M7.6 12.6 L12.4 7.4" />,
  <circle key="i" cx="10" cy="10" r="2.7" />,
  <path key="i" d="M10 7.3 V12.7 M7.3 10 H12.7" />,
  <path key="i" d="M7.4 8.6 L10 11.6 L12.6 8.6" />,
  <g key="i" fill="currentColor" stroke="none"><circle cx="8" cy="10" r="1.2" /><circle cx="12" cy="10" r="1.2" /></g>,
];
const CORNERS: ([number, number] | null)[] = [null, [2.6, 2.6], [17.4, 2.6], [17.4, 17.4], [2.6, 17.4]];

/** FNV-1a over the id's characters: the same id always gives the same mark. */
function hash(id: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < id.length; i++) {
    h ^= id.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}

/** Which parts make a thread's mark: a base shape, how it is turned, what stands inside it, and a corner dot. */
export function sigilOf(id: string): { base: number; turn: number; inner: number; corner: number } {
  const h = hash(id);
  return { base: h % 8, turn: (h >>> 3) % 4, inner: (h >>> 5) % 8, corner: (h >>> 8) % 5 };
}

const PROJECT_FRAMES = [
  <path key="p" d="M1.5 4.2V1.5h2.7M15.8 1.5h2.7v2.7M18.5 15.8v2.7h-2.7M4.2 18.5H1.5v-2.7" strokeWidth="1" opacity="0.55" />,
  <circle key="p" cx="10" cy="10" r="8.8" strokeWidth="0.9" strokeDasharray="2 2.4" opacity="0.5" />,
  <path key="p" d="M1.5 10H3M17 10h1.5M10 1.5V3M10 17v1.5" strokeWidth="1.1" opacity="0.55" />,
  <rect key="p" x="1.3" y="1.3" width="17.4" height="17.4" rx="4" strokeWidth="0.9" opacity="0.42" />,
];

export function projectFamily(project: string): number {
  return hash(project) % PROJECT_FRAMES.length;
}

export function Sigil({ id, size = 18, project }: { id: string; size?: number; project?: string | null }) {
  const { base, turn, inner, corner } = sigilOf(id);
  const dot = CORNERS[corner];
  const frame = project ? PROJECT_FRAMES[projectFamily(project)] : null;
  return (
    <svg className="sigil" viewBox="0 0 20 20" width={size} height={size} aria-hidden="true" focusable="false"
      fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"
      data-sigil={`${base}.${turn}.${inner}.${corner}`} data-project-family={project ? projectFamily(project) : undefined}>
      {frame}
      <g transform={`rotate(${turn * 90} 10 10)`}>{BASES[base]}</g>
      {INNERS[inner]}
      {dot && <circle cx={dot[0]} cy={dot[1]} r="1.15" fill="currentColor" stroke="none" />}
    </svg>
  );
}
