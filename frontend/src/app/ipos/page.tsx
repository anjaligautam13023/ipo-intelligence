import Link from "next/link";

import { Badge, Card, ErrorNote, MissingNote, Section } from "@/components/ui";
import { api, attempt } from "@/lib/api";
import { ABSENT, date, inrCompact, num, titleise } from "@/lib/format";

export const dynamic = "force-dynamic";

const STATUSES = [
  "",
  "upcoming",
  "open",
  "closed",
  "allotment_pending",
  "listing_pending",
  "listed",
];

type Search = Record<string, string | string[] | undefined>;

function one(search: Search, key: string): string | undefined {
  const value = search[key];
  return Array.isArray(value) ? value[0] : value;
}

export default async function IposPage({
  searchParams,
}: {
  searchParams: Promise<Search>;
}) {
  const search = await searchParams;
  const params = {
    status: one(search, "status"),
    sector: one(search, "sector"),
    listing_from: one(search, "listing_from"),
    listing_to: one(search, "listing_to"),
    min_issue_size_inr: one(search, "min_issue_size_inr"),
    max_issue_size_inr: one(search, "max_issue_size_inr"),
    min_expected_gain_pct: one(search, "min_expected_gain_pct"),
    max_expected_gain_pct: one(search, "max_expected_gain_pct"),
    search: one(search, "search"),
    limit: "100",
  };

  const [list, sectors] = await Promise.all([
    attempt(api.listIpos(params)),
    attempt(api.sectors()),
  ]);

  if (!list.ok) {
    return <ErrorNote error={list.error} status={list.status} />;
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold tracking-tight">Mainboard IPOs</h1>
        <p className="mt-1 text-sm text-ink-secondary">
          {num(list.data.total, 0)} issue{list.data.total === 1 ? "" : "s"} match the current
          filters. Expected-gain filters apply to the latest prediction that is still current.
        </p>
      </header>

      <Card>
        <form className="flex flex-wrap items-end gap-3" method="get">
          <Field label="Search">
            <input
              type="search"
              name="search"
              defaultValue={params.search ?? ""}
              placeholder="Company name"
              className="w-48 rounded border border-hairline bg-surface px-2 py-1.5 text-sm"
            />
          </Field>
          <Field label="Status">
            <select
              name="status"
              defaultValue={params.status ?? ""}
              className="w-40 rounded border border-hairline bg-surface px-2 py-1.5 text-sm"
            >
              {STATUSES.map((status) => (
                <option key={status || "any"} value={status}>
                  {status ? titleise(status) : "Any status"}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Sector">
            <select
              name="sector"
              defaultValue={params.sector ?? ""}
              className="w-48 rounded border border-hairline bg-surface px-2 py-1.5 text-sm"
            >
              <option value="">Any sector</option>
              {(sectors.ok ? sectors.data : []).map((sector) => (
                <option key={sector} value={sector}>
                  {sector}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Listing from">
            <input
              type="date"
              name="listing_from"
              defaultValue={params.listing_from ?? ""}
              className="rounded border border-hairline bg-surface px-2 py-1.5 text-sm"
            />
          </Field>
          <Field label="Listing to">
            <input
              type="date"
              name="listing_to"
              defaultValue={params.listing_to ?? ""}
              className="rounded border border-hairline bg-surface px-2 py-1.5 text-sm"
            />
          </Field>
          <Field label="Min expected gain %">
            <input
              type="number"
              step="0.5"
              name="min_expected_gain_pct"
              defaultValue={params.min_expected_gain_pct ?? ""}
              className="w-28 rounded border border-hairline bg-surface px-2 py-1.5 text-sm"
            />
          </Field>
          <Field label="Min issue size (INR)">
            <input
              type="number"
              step="10000000"
              name="min_issue_size_inr"
              defaultValue={params.min_issue_size_inr ?? ""}
              className="w-36 rounded border border-hairline bg-surface px-2 py-1.5 text-sm"
            />
          </Field>
          <div className="flex gap-2">
            <button
              type="submit"
              className="rounded border border-series-1 px-3 py-1.5 text-sm text-series-1"
            >
              Apply
            </button>
            <Link
              href="/ipos"
              className="rounded border border-hairline px-3 py-1.5 text-sm text-ink-secondary"
            >
              Clear
            </Link>
          </div>
        </form>
      </Card>

      <Section title="Results">
        {list.data.items.length ? (
          <Card className="overflow-x-auto p-0">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-hairline text-left text-xs uppercase tracking-wide text-ink-muted">
                  <th className="px-4 py-2.5 font-medium">Company</th>
                  <th className="px-4 py-2.5 font-medium">Status</th>
                  <th className="px-4 py-2.5 font-medium">Sector</th>
                  <th className="px-4 py-2.5 text-right font-medium">Price band</th>
                  <th className="px-4 py-2.5 text-right font-medium">Issue size</th>
                  <th className="px-4 py-2.5 text-right font-medium">Lot</th>
                  <th className="px-4 py-2.5 font-medium">Listing</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((ipo) => (
                  <tr key={ipo.id} className="border-b border-hairline last:border-0">
                    <td className="px-4 py-2.5">
                      <Link
                        href={`/ipos/${ipo.slug}`}
                        className="font-medium text-series-1 underline decoration-dotted underline-offset-2"
                      >
                        {ipo.company_name}
                      </Link>
                      {ipo.symbol ? (
                        <span className="ml-2 text-xs text-ink-muted">{ipo.symbol}</span>
                      ) : null}
                    </td>
                    <td className="px-4 py-2.5">
                      <Badge tone={ipo.status === "open" ? "info" : "neutral"}>
                        {titleise(ipo.status)}
                      </Badge>
                    </td>
                    <td className="px-4 py-2.5 text-ink-secondary">{ipo.sector ?? ABSENT}</td>
                    <td className="tabular px-4 py-2.5 text-right">
                      {ipo.price_band_lower
                        ? `₹${num(ipo.price_band_lower, 0)}–${num(ipo.price_band_upper, 0)}`
                        : ABSENT}
                    </td>
                    <td className="tabular px-4 py-2.5 text-right">
                      {inrCompact(ipo.total_issue_size_inr)}
                    </td>
                    <td className="tabular px-4 py-2.5 text-right">{ipo.lot_size ?? ABSENT}</td>
                    <td className="tabular px-4 py-2.5">{date(ipo.listing_date)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        ) : (
          <MissingNote>
            No issue matches these filters. The platform does not invent records to fill a
            list, so an empty result means nothing has been ingested that matches.
          </MissingNote>
        )}
      </Section>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-xs text-ink-muted">{label}</span>
      {children}
    </label>
  );
}
