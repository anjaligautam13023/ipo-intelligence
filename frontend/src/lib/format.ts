const CRORE = 1e7;
const LAKH = 1e5;

/** Em dash for a genuinely absent value, so a blank is never read as zero. */
export const ABSENT = "—";

export function num(value: number | string | null | undefined, digits = 2): string {
  if (value === null || value === undefined || value === "") return ABSENT;
  const parsed = typeof value === "string" ? Number(value) : value;
  if (!Number.isFinite(parsed)) return ABSENT;
  return parsed.toLocaleString("en-IN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function pct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return ABSENT;
  return `${value >= 0 ? "+" : ""}${num(value, digits)}%`;
}

export function plainPct(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return ABSENT;
  return `${num(value, digits)}%`;
}

export function share(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return ABSENT;
  return `${num(value * 100, digits)}%`;
}

export function inr(value: number | string | null | undefined, digits = 2): string {
  if (value === null || value === undefined || value === "") return ABSENT;
  const parsed = typeof value === "string" ? Number(value) : value;
  if (!Number.isFinite(parsed)) return ABSENT;
  return `₹${num(parsed, digits)}`;
}

/** Indian convention: crore above 1 crore, lakh below, so figures stay readable. */
export function inrCompact(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === "") return ABSENT;
  const parsed = typeof value === "string" ? Number(value) : value;
  if (!Number.isFinite(parsed)) return ABSENT;
  const abs = Math.abs(parsed);
  if (abs >= CRORE) return `₹${num(parsed / CRORE, 2)} cr`;
  if (abs >= LAKH) return `₹${num(parsed / LAKH, 2)} lakh`;
  return `₹${num(parsed, 0)}`;
}

export function multiple(value: number | string | null | undefined, digits = 2): string {
  if (value === null || value === undefined || value === "") return ABSENT;
  const parsed = typeof value === "string" ? Number(value) : value;
  if (!Number.isFinite(parsed)) return ABSENT;
  return `${num(parsed, digits)}x`;
}

export function metricValue(
  value: number | null | undefined,
  unit: string | null | undefined,
): string {
  if (value === null || value === undefined) return ABSENT;
  switch (unit) {
    case "%":
      return plainPct(value, 2);
    case "pp":
      return `${num(value, 2)} pp`;
    case "x":
      return multiple(value);
    case "INR":
      return inrCompact(value);
    default:
      return num(value, Math.abs(value) < 10 ? 3 : 2);
  }
}

export function date(value: string | null | undefined): string {
  if (!value) return ABSENT;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return ABSENT;
  return parsed.toLocaleDateString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

export function dateTime(value: string | null | undefined): string {
  if (!value) return ABSENT;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return ABSENT;
  return `${parsed.toLocaleDateString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  })}, ${parsed.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}`;
}

export function titleise(value: string | null | undefined): string {
  if (!value) return ABSENT;
  return value
    .replace(/_/g, " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

export function targetLabel(target: string): string {
  return target === "listing_close_gain_pct" ? "Listing-day close" : "Listing-day open";
}

export const STATUS_TONE: Record<string, string> = {
  upcoming: "text-ink-secondary",
  open: "text-series-1",
  closed: "text-ink-secondary",
  allotment_pending: "text-ink-secondary",
  listing_pending: "text-ink-secondary",
  listed: "text-ink-secondary",
  withdrawn: "text-ink-muted",
};
