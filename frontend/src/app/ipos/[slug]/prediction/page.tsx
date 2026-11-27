import Link from "next/link";

import { FactorContributionChart } from "@/components/charts/FactorContributionChart";
import { ScenarioRangeChart } from "@/components/charts/ScenarioRangeChart";
import {
  Badge,
  Card,
  ErrorNote,
  FindingList,
  MissingNote,
  Section,
  StatTile,
} from "@/components/ui";
import { DEFAULT_TARGET, api, attempt } from "@/lib/api";
import {
  ABSENT,
  dateTime,
  inr,
  num,
  pct,
  share,
  targetLabel,
  titleise,
} from "@/lib/format";
import type { FactorResult, PredictionDetail } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function PredictionPage({
  params,
  searchParams,
}: {
  params: Promise<{ slug: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { slug } = await params;
  const search = await searchParams;
  const target = (Array.isArray(search.target) ? search.target[0] : search.target) ?? DEFAULT_TARGET;

  const [ipo, existing] = await Promise.all([
    attempt(api.ipo(slug)),
    attempt(api.latestPrediction(slug, target)),
  ]);

  if (!ipo.ok) return <ErrorNote error={ipo.error} status={ipo.status} />;

  const generated = existing.ok ? null : await attempt(api.createPrediction(slug, target));
  const prediction: PredictionDetail | null = existing.ok
    ? existing.data
    : generated?.ok
      ? generated.data.prediction
      : null;

  if (!prediction) {
    const message =
      generated && !generated.ok
        ? generated.error
        : !existing.ok
          ? existing.error
          : "The prediction endpoint returned no prediction row.";
    return <ErrorNote error={message} status={0} />;
  }

  const explained = await attempt(api.explain(prediction.id));
  const calibration = await attempt(api.calibration(target));

  return (
    <div className="space-y-8">
      <header className="space-y-2">
        <nav className="text-xs text-ink-secondary">
          <Link href={`/ipos/${slug}`} className="text-series-1 hover:underline">
            {ipo.data.company_name}
          </Link>
          <span className="mx-1">/</span>
          <span>Listing gain prediction</span>
        </nav>
        <h1 className="text-xl font-semibold tracking-tight">
          {targetLabel(prediction.target)} gain, {ipo.data.company_name}
        </h1>
        <p className="text-sm text-ink-secondary">
          Generated {dateTime(prediction.prediction_timestamp)} by{" "}
          <strong>{prediction.model_version ?? ABSENT}</strong>
          {prediction.model_kind ? ` (${titleise(prediction.model_kind)})` : ""}. Only inputs
          dated on or before that moment were used.
        </p>
        <div className="flex flex-wrap gap-2">
          <Link
            href={`/ipos/${slug}/prediction?target=listing_open_gain_pct`}
            className={`rounded border px-3 py-1 text-xs ${
              target === "listing_open_gain_pct"
                ? "border-series-1 text-series-1"
                : "border-hairline text-ink-secondary"
            }`}
          >
            Listing-day open
          </Link>
          <Link
            href={`/ipos/${slug}/prediction?target=listing_close_gain_pct`}
            className={`rounded border px-3 py-1 text-xs ${
              target === "listing_close_gain_pct"
                ? "border-series-1 text-series-1"
                : "border-hairline text-ink-secondary"
            }`}
          >
            Listing-day close
          </Link>
        </div>
      </header>

      {!prediction.is_numeric ? (
        <Section title="No estimate was issued">
          <Card className="border-status-serious/50 space-y-3">
            <p className="text-base font-semibold">
              Insufficient verified evidence to generate a reliable listing gain estimate.
            </p>
            <p className="text-sm text-ink-secondary">{prediction.refusal_reason}</p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <StatTile
                label="Evidence completeness"
                value={share(prediction.evidence_completeness, 0)}
              />
              <StatTile
                label="Overall score"
                value={prediction.overall_score === null ? ABSENT : num(prediction.overall_score, 3)}
              />
              <StatTile
                label="Verified outcomes available"
                value={
                  calibration.ok ? num(calibration.data.n_observations, 0) : ABSENT
                }
                note={
                  calibration.ok
                    ? `${num(calibration.data.min_observations_required, 0)} are required`
                    : null
                }
              />
            </div>
            {prediction.missing_information?.length ? (
              <div>
                <h3 className="text-xs uppercase tracking-wide text-ink-muted">
                  What is missing
                </h3>
                <ul className="mt-1 flex flex-wrap gap-2">
                  {prediction.missing_information.map((item) => (
                    <li
                      key={item}
                      className="rounded border border-hairline px-2 py-0.5 text-xs text-ink-secondary"
                    >
                      {item}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </Card>
        </Section>
      ) : (
        <>
          <Section title="Estimate">
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <StatTile
                  label="Bearish"
                  value={pct(prediction.bearish_gain_pct)}
                  note={inr(prediction.bearish_listing_price)}
                />
                <StatTile
                  label="Base"
                  value={pct(prediction.base_gain_pct)}
                  note={inr(prediction.base_listing_price)}
                />
                <StatTile
                  label="Bullish"
                  value={pct(prediction.bullish_gain_pct)}
                  note={inr(prediction.bullish_listing_price)}
                />
                <StatTile
                  label="Issue price used"
                  value={inr(prediction.issue_price_used)}
                  note={
                    prediction.lot_size_used
                      ? `${num(prediction.lot_size_used, 0)} shares per lot`
                      : null
                  }
                />
              </div>

              <ScenarioRangeChart
                range={{
                  bearish: prediction.bearish_gain_pct ?? 0,
                  base: prediction.base_gain_pct ?? 0,
                  bullish: prediction.bullish_gain_pct ?? 0,
                  intervalLower: prediction.interval_lower_gain_pct,
                  intervalUpper: prediction.interval_upper_gain_pct,
                  nominalCoverage: prediction.interval_nominal_coverage,
                  calibrationN: prediction.interval_calibration_n,
                }}
              />

              <Card>
                <h3 className="mb-2 text-sm font-semibold">Per-lot arithmetic, base case</h3>
                <table className="w-full border-collapse text-sm">
                  <tbody>
                    <Row label="Gain per share" value={inr(prediction.gain_per_share_inr)} />
                    <Row
                      label="Gross profit per lot"
                      value={inr(prediction.gross_profit_per_lot_inr)}
                    />
                    <Row
                      label="Net profit per lot, after charges and tax"
                      value={inr(prediction.net_profit_per_lot_inr)}
                    />
                  </tbody>
                </table>
                <p className="mt-2 text-xs text-ink-secondary">
                  Net of securities transaction tax, exchange and regulator fees, stamp duty,
                  GST, depository charges and short-term capital gains tax at the rates below.
                  These rates are assumptions the operator must verify against current
                  regulation.
                </p>
                {prediction.charge_assumptions ? (
                  <details className="mt-2">
                    <summary className="cursor-pointer text-xs text-ink-secondary">
                      Charge assumptions, as of {String(prediction.charge_assumptions.rates_as_of)}
                    </summary>
                    <ChargeSchedule schedule={prediction.charge_assumptions} />
                  </details>
                ) : null}
              </Card>
            </div>
          </Section>

          <Section
            title="Interval"
            subtitle="Calibrated on out-of-sample errors from verified history, not on how confident the model is."
          >
            <Card className="space-y-2">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
                <StatTile
                  label="Interval"
                  value={
                    prediction.interval_lower_gain_pct !== null
                      ? `${pct(prediction.interval_lower_gain_pct)} to ${pct(prediction.interval_upper_gain_pct)}`
                      : ABSENT
                  }
                />
                <StatTile
                  label="Nominal coverage"
                  value={share(prediction.interval_nominal_coverage, 0)}
                />
                <StatTile
                  label="Calibrated on"
                  value={
                    prediction.interval_calibration_n
                      ? `${num(prediction.interval_calibration_n, 0)} outcomes`
                      : ABSENT
                  }
                />
                <StatTile
                  label="Evidence completeness"
                  value={share(prediction.evidence_completeness, 0)}
                />
              </div>
              <p className="text-xs text-ink-secondary">{prediction.interval_method}</p>
              {prediction.assumptions?.interval_interpretation ? (
                <MissingNote>{String(prediction.assumptions.interval_interpretation)}</MissingNote>
              ) : null}
            </Card>
          </Section>

          <Section title="Factor contribution">
            {prediction.factor_breakdown?.length ? (
              <div className="space-y-4">
                <FactorContributionChart factors={prediction.factor_breakdown} />
                <FactorDetail factors={prediction.factor_breakdown} />
              </div>
            ) : (
              <MissingNote>No factor breakdown was stored with this prediction.</MissingNote>
            )}
          </Section>

          <Section title="How the number was derived">
            <Card>
              <p className="mb-3 font-mono text-xs text-ink-secondary">
                listing_gain_pct = ((predicted_listing_price - issue_price) / issue_price) * 100
              </p>
              <ol className="space-y-2 text-sm">
                {(prediction.formula_trace ?? []).map((step, index) => (
                  <li
                    key={`${String(step.step)}-${index}`}
                    className="border-b border-hairline pb-2 last:border-0"
                  >
                    <div className="font-mono text-xs text-ink">{String(step.step)}</div>
                    <div className="font-mono text-xs text-ink-secondary">
                      {String(step.expression)}
                    </div>
                    <div className="mt-0.5 text-xs text-ink-muted">
                      {Object.entries((step.values ?? {}) as Record<string, unknown>)
                        .map(([key, value]) => `${key} = ${String(value)}`)
                        .join(" · ")}
                    </div>
                    <div className="tabular mt-0.5 text-xs">= {String(step.result)}</div>
                  </li>
                ))}
              </ol>
            </Card>
          </Section>
        </>
      )}

      <Section title="Supporting and opposing evidence">
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Card>
            <h3 className="mb-2 text-sm font-semibold text-status-good">Supporting</h3>
            <FindingList
              findings={prediction.supporting_factors ?? []}
              emptyMessage="Nothing in the evidence crossed a supporting threshold."
            />
          </Card>
          <Card>
            <h3 className="mb-2 text-sm font-semibold text-status-critical">Opposing</h3>
            <FindingList
              findings={prediction.opposing_factors ?? []}
              emptyMessage="Nothing in the evidence crossed an opposing threshold."
            />
          </Card>
        </div>
      </Section>

      <Section title="Grey market premium">
        {prediction.gmp_used ? (
          <Card className="border-status-serious/40 space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone="warning">Unofficial signal applied</Badge>
              <span className="text-sm text-ink-secondary">
                Contribution {pct(prediction.gmp_contribution_pct_points)} to the point estimate.
              </span>
            </div>
            <p className="text-xs text-ink-secondary">
              {String(prediction.assumptions?.gmp_overlay ?? "")}
            </p>
          </Card>
        ) : (
          <MissingNote>
            {String(
              prediction.assumptions?.gmp_overlay ??
                "The grey market premium was not used in this prediction. The core model is fitted without it.",
            )}
          </MissingNote>
        )}
      </Section>

      <Section
        title="Input snapshot"
        subtitle="The exact inputs this prediction was computed from, stored immutably so the run can be reproduced."
      >
        {explained.ok ? (
          <Card className="space-y-3">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <StatTile
                label="Snapshot"
                value={`#${String(explained.data.snapshot?.id ?? ABSENT)}`}
                note={`hash ${String(explained.data.snapshot?.input_hash ?? "").slice(0, 12)}`}
              />
              <StatTile
                label="Newest input used"
                value={dateTime(explained.data.snapshot?.max_input_observed_at)}
              />
              <StatTile
                label="Sources referenced"
                value={num(
                  (explained.data.snapshot?.source_references as unknown[] | undefined)?.length ?? 0,
                  0,
                )}
              />
            </div>
            <details>
              <summary className="cursor-pointer text-xs text-ink-secondary">
                Feature vector passed to the model
              </summary>
              <div className="mt-2 max-h-72 overflow-y-auto">
                <table className="w-full border-collapse text-xs">
                  <tbody>
                    {Object.entries(
                      (explained.data.snapshot?.feature_vector ?? {}) as Record<string, number | null>,
                    ).map(([key, value]) => (
                      <tr key={key} className="border-b border-hairline last:border-0">
                        <td className="py-1 pr-3 font-mono text-[11px] text-ink-secondary">{key}</td>
                        <td className="tabular py-1 text-right">
                          {value === null ? "unavailable" : num(value, 4)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
            <details>
              <summary className="cursor-pointer text-xs text-ink-secondary">
                Calibration this prediction used
              </summary>
              <pre className="mt-2 max-h-72 overflow-auto rounded bg-plane p-3 text-[11px] text-ink-secondary">
                {JSON.stringify(explained.data.assumptions?.calibration ?? {}, null, 2)}
              </pre>
            </details>
          </Card>
        ) : (
          <ErrorNote error={explained.error} status={explained.status} />
        )}
      </Section>
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <tr className="border-b border-hairline last:border-0">
      <th scope="row" className="py-2 pr-4 text-left font-normal text-ink-secondary">
        {label}
      </th>
      <td className="tabular py-2 text-right font-medium">{value}</td>
    </tr>
  );
}

function ChargeSchedule({ schedule }: { schedule: Record<string, unknown> }) {
  const notes = (schedule.notes as string[] | undefined) ?? [];
  const entries = Object.entries(schedule).filter(
    ([key]) => key !== "notes" && key !== "jurisdiction",
  );
  return (
    <div className="mt-2 space-y-2">
      <p className="text-xs text-ink-muted">{String(schedule.jurisdiction ?? "")}</p>
      <table className="w-full border-collapse text-xs">
        <tbody>
          {entries.map(([key, value]) => (
            <tr key={key} className="border-b border-hairline last:border-0">
              <td className="py-1 pr-3 font-mono text-[11px] text-ink-secondary">{key}</td>
              <td className="tabular py-1 text-right">{String(value)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {notes.length ? (
        <ul className="list-disc space-y-1 pl-5 text-xs text-ink-secondary">
          {notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function FactorDetail({ factors }: { factors: FactorResult[] }) {
  return (
    <Card>
      <h3 className="mb-2 text-sm font-semibold">Every factor, every signal</h3>
      <div className="space-y-4">
        {factors.map((factor) => (
          <details key={factor.key} className="border-b border-hairline pb-3 last:border-0">
            <summary className="cursor-pointer">
              <span className="text-sm font-medium">{factor.label}</span>
              <span className="ml-2 text-xs text-ink-secondary">
                {factor.available
                  ? `score ${num(factor.score, 3)} × weight ${share(factor.effective_weight, 1)} = ${num(factor.weighted_contribution, 3)}`
                  : "no signal available, weight redistributed"}
              </span>
            </summary>
            <p className="mt-1 text-xs text-ink-secondary">{factor.description}</p>
            <table className="mt-2 w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-hairline text-left text-ink-muted">
                  <th className="py-1 pr-3 font-medium">Signal</th>
                  <th className="py-1 pr-3 text-right font-medium">Raw value</th>
                  <th className="py-1 pr-3 text-right font-medium">Score</th>
                  <th className="py-1 pr-3 text-right font-medium">Weight</th>
                  <th className="py-1 font-medium">Mapping and rationale</th>
                </tr>
              </thead>
              <tbody>
                {factor.signals.map((signal) => (
                  <tr key={signal.key} className="border-b border-hairline align-top last:border-0">
                    <td className="py-1.5 pr-3">
                      {signal.label}
                      <span className="mt-0.5 block font-mono text-[10px] text-ink-muted">
                        {signal.source_metric}
                      </span>
                    </td>
                    <td className="tabular py-1.5 pr-3 text-right">
                      {signal.raw_value === null ? "unavailable" : num(signal.raw_value, 3)}
                    </td>
                    <td className="tabular py-1.5 pr-3 text-right">
                      {signal.score === null ? ABSENT : num(signal.score, 3)}
                    </td>
                    <td className="tabular py-1.5 pr-3 text-right">
                      {num(signal.weight_within_factor, 2)}
                    </td>
                    <td className="py-1.5 text-ink-secondary">
                      <span className="block">{signal.mapping}</span>
                      <span className="block text-ink-muted">{signal.rationale}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        ))}
      </div>
    </Card>
  );
}
