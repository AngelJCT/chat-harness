import type { Count } from "../types";

/** A token count exactly as the API labels it (value, method, exactness). A missing count is not a zero. */
export function CountText({ count }: { count: Count | null | undefined }) {
  if (!count) return <span className="count missing">not recorded</span>;
  return (
    <span className={`count ${count.exactness}`} data-exactness={count.exactness}>
      {count.label}
    </span>
  );
}

/** A stored number that has no exactness of its own (a limit, a server counter): shown, or "not recorded". */
export function Value({ value, unit }: { value: number | null | undefined; unit?: string }) {
  if (value === null || value === undefined) return <span className="count missing">not recorded</span>;
  return <span>{unit ? `${value} ${unit}` : value}</span>;
}
