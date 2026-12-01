// Minimal 1.5px stroke vector primitives matching Sigil.tsx's geometry.
// Hidden from assistive technology: buttons carry explicit text or aria-label.

interface Props {
  size?: number;
  className?: string;
}

const frame = (size: number, className?: string) => ({
  viewBox: "0 0 16 16",
  width: size,
  height: size,
  className: className ? `ico ${className}` : "ico",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.5,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true as const,
  focusable: "false" as const,
});

export function IconRailCollapse({ size = 15, className }: Props) {
  return (
    <svg {...frame(size, className)}>
      <rect x="2" y="2.5" width="12" height="11" rx="1.8" />
      <path d="M6 2.5v11M10.5 6.2 8.5 8l2 1.8" />
    </svg>
  );
}

export function IconRailExpand({ size = 15, className }: Props) {
  return (
    <svg {...frame(size, className)}>
      <rect x="2" y="2.5" width="12" height="11" rx="1.8" />
      <path d="M6 2.5v11M8.5 6.2 10.5 8l-2 1.8" />
    </svg>
  );
}

export function IconPlus({ size = 14, className }: Props) {
  return (
    <svg {...frame(size, className)}>
      <path d="M8 3.2v9.6M3.2 8h9.6" />
    </svg>
  );
}

export function IconSearch({ size = 14, className }: Props) {
  return (
    <svg {...frame(size, className)}>
      <circle cx="7" cy="7" r="4.2" />
      <path d="m10.2 10.2 3 3" />
    </svg>
  );
}

export function IconClose({ size = 14, className }: Props) {
  return (
    <svg {...frame(size, className)}>
      <path d="m4 4 8 8M12 4l-8 8" />
    </svg>
  );
}

export function IconMore({ size = 14, className }: Props) {
  return (
    <svg {...frame(size, className)} fill="currentColor" stroke="none">
      <circle cx="3.5" cy="8" r="1.2" />
      <circle cx="8" cy="8" r="1.2" />
      <circle cx="12.5" cy="8" r="1.2" />
    </svg>
  );
}

export function IconArrowDown({ size = 13, className }: Props) {
  return (
    <svg {...frame(size, className)}>
      <path d="M8 2.8v10.2M4.2 9.2 8 13l3.8-3.8" />
    </svg>
  );
}

export function IconPaper({ size = 14, className }: Props) {
  return (
    <svg {...frame(size, className)}>
      <circle cx="8" cy="8" r="3" />
      <path d="M8 2v1.6M8 12.4V14M2 8h1.6M12.4 8H14M3.8 3.8l1.1 1.1M11.1 11.1l1.1 1.1M12.2 3.8l-1.1 1.1M4.9 11.1l-1.1 1.1" />
    </svg>
  );
}

export function IconNight({ size = 14, className }: Props) {
  return (
    <svg {...frame(size, className)}>
      <path d="M12.8 9.8A5.2 5.2 0 0 1 6.2 3.2a5.2 5.2 0 1 0 6.6 6.6Z" />
    </svg>
  );
}

export function IconSystemTheme({ size = 14, className }: Props) {
  return (
    <svg {...frame(size, className)}>
      <circle cx="8" cy="8" r="5.2" />
      <path d="M8 2.8v10.4" />
      <path d="M8 2.8a5.2 5.2 0 0 1 0 10.4Z" fill="currentColor" stroke="none" />
    </svg>
  );
}

export function IconSliders({ size = 14, className }: Props) {
  return (
    <svg {...frame(size, className)}>
      <path d="M2.5 4.5h11M2.5 8h11M2.5 11.5h11" />
      <circle cx="5.5" cy="4.5" r="1.4" fill="var(--surface)" />
      <circle cx="10.5" cy="8" r="1.4" fill="var(--surface)" />
      <circle cx="6.8" cy="11.5" r="1.4" fill="var(--surface)" />
    </svg>
  );
}

export function IconAttach({ size = 13, className }: Props) {
  return (
    <svg {...frame(size, className)}>
      <path d="m8.8 4.6-4.1 4.1a1.6 1.6 0 0 0 2.3 2.3l4.6-4.6a3 3 0 0 0-4.2-4.2L2.8 6.8a4.4 4.4 0 0 0 6.2 6.2l3.8-3.8" />
    </svg>
  );
}

export function IconPin({ size = 13, className }: Props) {
  return (
    <svg {...frame(size, className)}>
      <path d="M5.5 2.5h5l-.8 4.2 2 1.8v1.2H4.3V8.5l2-1.8-.8-4.2Z" />
      <path d="M8 9.7V14" />
    </svg>
  );
}

export function IconZen({ size = 14, className }: Props) {
  return (
    <svg {...frame(size, className)}>
      <path d="M2.5 6V3.5a1 1 0 0 1 1-1H6M10 2.5h2.5a1 1 0 0 1 1 1V6M13.5 10v2.5a1 1 0 0 1-1 1H10M6 13.5H3.5a1 1 0 0 1-1-1V10" />
    </svg>
  );
}

export function IconInk({ size = 14, className }: Props) {
  return (
    <svg {...frame(size, className)}>
      <path d="M8 2.2C6.4 4.8 4.2 7 4.2 9.4a3.8 3.8 0 0 0 7.6 0C11.8 7 9.6 4.8 8 2.2Z" />
    </svg>
  );
}
