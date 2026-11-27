import {
  CoverageChart,
  ErrorDistributionChart,
  MaeTrendChart,
  PredictedVsActualChart,
} from "@/components/charts/LearningCharts";
import { Badge, Card, ErrorNote, MissingNote, Section, StatTile } from "@/components/ui";
import { DEFAULT_TARGET, api, attempt } from "@/lib/api";
import { ABSENT, date, dateTime, num, share, targetLabel, titleise } from "@/lib/format";
import type { MetricSummary } from "@/lib/types";

export const dynamic = "force-dynamic";

const ATTRIBUTION_LABELS: Record<string, string> = {
  within_tolerance: "Within tolerance",
  overestimated_institutional_demand: "Overestimated institutional demand",
  overvalued_company: "Issue was priced above peers",
  poor_financial_fundamentals: "Weak financial fundamentals under-weighted",
  unexpected_market_correction: "Market corrected after the prediction",
  market_rallied_after_prediction: "Market rallied after the prediction",
  unreliable_gmp_signal: "Grey market premium signal misled",
  thin_evidence_base: "Thin evidence at prediction time",
  possible_model_overfitting: "Possible model overfitting",
  high_volatility_regime: "High-volatility regime",
  unexplained: "Unexplained, needs manual review",
  no_numeric_prediction: "No numeric prediction to score",
};

export default async function LearningPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const search = await searchParams;
  const target = (Array.isArray(search.target) ? search.target[0] : search.target) ?? DEFAULT_TARGET;

  const [summary, points, trend, versions, runs, backtest, gmp, dataset, pending] =
    await Promise.all([
      attempt(api.learningSummary(target)),
      attempt(api.predictedVsActual(target)),
      attempt(api.trend(target)),
      attempt(api.modelVersions()),
      attempt(api.trainingRuns()),
      attempt(api.backtest(target)),
      attempt(api.gmpContribution(target)),
      attempt(api.dataset()),
      attempt(api.pendingVerification()),
    ]);

  if (!summary.ok) return <ErrorNote error={summary.error} status={summary.status} />;

  const overall = summary.data.overall;
  const scored = overall.n_observations > 0;

  return (
    <div className="space-y-8">
      <header className="space-y-2">
        <h1 className="text-xl font-semibold tracking-tight">Model accuracy</h1>
        <p className="max-w-3xl text-sm text-ink-secondary">
          Every prediction is compared with the verified exchange outcome once it exists. The
          numbers below are measured, not asserted, and they are recomputed from scratch each
          time rather than updated in place.
        </p>
        <div className="flex gap-2">
          {["listing_open_gain_pct", "listing_close_gain_pct"].map((option) => (
            <a
              key={option}
              href={`/learning?target=${option}`}
              className={`rounded border px-3 py-1 text-xs ${
                target === option ? "border-series-1 text-series-1" : "border-hairline text-ink-secondary"
              }`}
            >
              {targetLabel(option)}
            </a>
          ))}
        </div>
      </header>

      <Section title="Overall accuracy">
        {scored ? (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4 lg:grid-cols-7">
            <StatTile label="Scored listings" value={num(overall.n_observations, 0)} />
            <StatTile label="MAE" value={`${num(overall.mae, 2)} pp`} />
            <StatTile label="RMSE" value={`${num(overall.rmse, 2)} pp`} />
            <StatTile
              label="Mean error"
              value={`${num(overall.mean_error, 2)} pp`}
              note={(overall.mean_error ?? 0) > 0 ? "under-predicts" : "over-predicts"}
            />
            <StatTile label="Direction" value={share(overall.directional_accuracy, 0)} />
            <StatTile
              label="Scenario bracket"
              value={share(overall.scenario_classification_accuracy, 0)}
              note="Actual fell between bearish and bullish"
            />
            <StatTile
              label="Interval coverage"
              value={share(overall.interval_coverage, 0)}
              note={
                overall.interval_nominal_coverage
                  ? `stated ${share(overall.interval_nominal_coverage, 0)}`
                  : null
              }
            />
          </div>
        ) : (
          <MissingNote>
            No prediction has been scored against a verified outcome for this target yet, so
            there is no accuracy to report. The platform shows nothing rather than a
            placeholder figure.
          </MissingNote>
        )}
      </Section>

      {points.ok && points.data.length ? (
        <>
          <PredictedVsActualChart points={points.data} />
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <ErrorDistributionChart points={points.data} />
            <CoverageChart
              observed={overall.interval_coverage}
              nominal={overall.interval_nominal_coverage}
            />
          </div>
        </>
      ) : null}

      {trend.ok ? <MaeTrendChart points={trend.data} /> : null}

      <Section
        title="Why predictions missed"
        subtitle="Reason codes attached to each scored prediction, each carrying the metric that triggered it."
      >
        {Object.keys(summary.data.attribution_counts).length ? (
          <Card>
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-hairline text-left text-xs uppercase tracking-wide text-ink-muted">
                  <th className="py-2 pr-4 font-medium">Reason</th>
                  <th className="py-2 text-right font-medium">Listings</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(summary.data.attribution_counts).map(([code, count]) => (
                  <tr key={code} className="border-b border-hairline last:border-0">
                    <td className="py-2 pr-4">{ATTRIBUTION_LABELS[code] ?? titleise(code)}</td>
                    <td className="tabular py-2 text-right">{num(count, 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        ) : (
          <MissingNote>No error has been attributed yet.</MissingNote>
        )}
      </Section>

      <Section
        title="Accuracy by segment"
        subtitle="Where the model is reliable and where it is not. A segment with few observations is reported with its count so the figure is not over-read."
      >
        <div className="space-y-4">
          {Object.entries(summary.data.segments).map(([key, buckets]) => (
            <Card key={key}>
              <h3 className="mb-2 text-sm font-semibold">{titleise(key)}</h3>
              <SegmentTable buckets={buckets} />
            </Card>
          ))}
        </div>
      </Section>

      <Section
        title="Walk-forward backtest"
        subtitle="Every historical listing re-predicted using only the listings that had already happened at the time."
      >
        {backtest.ok ? (
          <Card className="space-y-3">
            <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
              <StatTile label="Evaluated" value={num(backtest.data.n_evaluated, 0)} />
              <StatTile
                label="Skipped"
                value={num(backtest.data.n_skipped, 0)}
                note="Too little prior history to calibrate"
              />
              <StatTile label="MAE" value={`${num(backtest.data.mae, 2)} pp`} />
              <StatTile
                label="Direction"
                value={share(backtest.data.directional_accuracy, 0)}
              />
              <StatTile
                label="Interval coverage"
                value={share(backtest.data.interval_coverage, 0)}
                note={
                  backtest.data.interval_nominal_coverage
                    ? `stated ${share(backtest.data.interval_nominal_coverage, 0)}`
                    : null
                }
              />
            </div>
            {backtest.data.interval_coverage !== null &&
            backtest.data.interval_nominal_coverage !== null &&
            Math.abs(
              Number(backtest.data.interval_coverage) -
                Number(backtest.data.interval_nominal_coverage),
            ) > 0.1 ? (
              <MissingNote>
                Observed coverage differs from the stated level by more than ten percentage
                points. The interval is not yet well calibrated at this sample size; treat its
                width as indicative.
              </MissingNote>
            ) : null}
          </Card>
        ) : (
          <ErrorNote error={backtest.error} status={backtest.status} />
        )}
      </Section>

      <Section
        title="Grey market premium contribution"
        subtitle="Whether the unofficial signal measurably improves out-of-sample error. It is used in predictions only while it does."
      >
        {gmp.ok ? (
          <Card>
            <div className="flex flex-wrap items-center gap-3">
              <Badge
                tone={
                  gmp.data.verdict === "gmp_helps"
                    ? "good"
                    : gmp.data.verdict === "insufficient_data"
                      ? "neutral"
                      : "warning"
                }
              >
                {titleise(String(gmp.data.verdict))}
              </Badge>
              <span className="text-sm text-ink-secondary">
                Without it: MAE {num(gmp.data.without_gmp?.mae, 2)} pp over{" "}
                {num(gmp.data.without_gmp?.n, 0)} listings. With it: MAE{" "}
                {num(gmp.data.with_gmp?.mae, 2)} pp over {num(gmp.data.with_gmp?.n, 0)}.
              </span>
            </div>
            <p className="mt-2 text-xs text-ink-secondary">{String(gmp.data.note)}</p>
          </Card>
        ) : null}
      </Section>

      <Section
        title="Training data"
        subtitle="Only verified outcomes enter the dataset. An unverified or estimated result never becomes a training target."
      >
        {dataset.ok ? (
          <Card>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <StatTile label="Training rows" value={num(dataset.data.total_rows, 0)} />
              <StatTile
                label="Calibration minimum"
                value={num(dataset.data.min_calibration_observations, 0)}
              />
              <StatTile label="Earliest listing" value={date(dataset.data.earliest_listing)} />
              <StatTile label="Latest listing" value={date(dataset.data.latest_listing)} />
            </div>
            <p className="mt-3 text-xs text-ink-secondary">
              Mean evidence completeness across the dataset{" "}
              {share(dataset.data.mean_evidence_completeness, 0)}.
            </p>
          </Card>
        ) : null}
      </Section>

      <Section title="Model versions" subtitle="Nothing is deleted; a replaced version is archived and can be rolled back to.">
        {versions.ok && versions.data.length ? (
          <Card className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-hairline text-left text-xs uppercase tracking-wide text-ink-muted">
                  <th className="py-2 pr-4 font-medium">Version</th>
                  <th className="py-2 pr-4 font-medium">Kind</th>
                  <th className="py-2 pr-4 font-medium">Target</th>
                  <th className="py-2 pr-4 font-medium">Stage</th>
                  <th className="py-2 pr-4 font-medium">Promoted</th>
                  <th className="py-2 font-medium">Why</th>
                </tr>
              </thead>
              <tbody>
                {versions.data.map((version) => (
                  <tr key={version.id} className="border-b border-hairline align-top last:border-0">
                    <td className="py-2 pr-4 font-mono text-xs">
                      {version.name}:{version.version}
                    </td>
                    <td className="py-2 pr-4">{titleise(version.kind)}</td>
                    <td className="py-2 pr-4 text-xs text-ink-secondary">
                      {targetLabel(version.target)}
                    </td>
                    <td className="py-2 pr-4">
                      <Badge
                        tone={
                          version.stage === "production"
                            ? "good"
                            : version.stage === "rejected"
                              ? "warning"
                              : "neutral"
                        }
                      >
                        {titleise(version.stage)}
                      </Badge>
                    </td>
                    <td className="py-2 pr-4 text-xs">{dateTime(version.promoted_at)}</td>
                    <td className="py-2 text-xs text-ink-secondary">
                      {version.promotion_reason ?? ABSENT}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        ) : (
          <MissingNote>No model version has been registered yet.</MissingNote>
        )}
      </Section>

      <Section
        title="Training runs"
        subtitle="Each run records its chronological split boundaries, its leakage checks and how it compared with the benchmarks it had to beat."
      >
        {runs.ok && runs.data.length ? (
          <Card className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-hairline text-left text-xs uppercase tracking-wide text-ink-muted">
                  <th className="py-2 pr-4 font-medium">Run</th>
                  <th className="py-2 pr-4 font-medium">Kind</th>
                  <th className="py-2 pr-4 text-right font-medium">Train / Val / Test</th>
                  <th className="py-2 pr-4 text-right font-medium">Test MAE</th>
                  <th className="py-2 pr-4 text-right font-medium">Baseline</th>
                  <th className="py-2 pr-4 text-right font-medium">Scoring model</th>
                  <th className="py-2 font-medium">Leakage check</th>
                </tr>
              </thead>
              <tbody>
                {runs.data.map((run) => (
                  <tr key={run.id} className="border-b border-hairline last:border-0">
                    <td className="py-2 pr-4 text-xs">
                      #{run.id}
                      <span className="block text-ink-muted">{dateTime(run.started_at)}</span>
                    </td>
                    <td className="py-2 pr-4">{titleise(run.kind)}</td>
                    <td className="tabular py-2 pr-4 text-right">
                      {run.n_train ?? ABSENT} / {run.n_validation ?? ABSENT} / {run.n_test ?? ABSENT}
                    </td>
                    <td className="tabular py-2 pr-4 text-right">{num(run.test_mae, 2)}</td>
                    <td className="tabular py-2 pr-4 text-right">
                      {num(run.baseline_test_mae, 2)}
                    </td>
                    <td className="tabular py-2 pr-4 text-right">
                      {num(run.scoring_model_test_mae, 2)}
                    </td>
                    <td className="py-2 text-xs">
                      {run.leakage_checks?.chronological ? (
                        <Badge tone="good">passed</Badge>
                      ) : (
                        <Badge tone="neutral">not recorded</Badge>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        ) : (
          <MissingNote>
            No machine-learning run has happened yet. Until the dataset reaches the configured
            minimum, the transparent scoring model remains in use and ML predictions are
            reported as unavailable.
          </MissingNote>
        )}
      </Section>

      {pending.ok && pending.data.length ? (
        <Section
          title="Awaiting verification"
          subtitle="These issues have passed their listing date with no verified exchange outcome on file, so they are excluded from accuracy and from training."
        >
          <Card>
            <ul className="space-y-1 text-sm">
              {pending.data.map((row) => (
                <li key={String(row.slug)} className="flex justify-between gap-3">
                  <span>{String(row.company_name)}</span>
                  <span className="tabular text-ink-secondary">
                    listed {date(row.listing_date as string)}
                  </span>
                </li>
              ))}
            </ul>
          </Card>
        </Section>
      ) : null}
    </div>
  );
}

function SegmentTable({ buckets }: { buckets: Record<string, MetricSummary> }) {
  const rows = Object.entries(buckets).filter(([, metrics]) => metrics.n_observations > 0);
  if (!rows.length) {
    return <MissingNote>No scored listing falls into this segmentation yet.</MissingNote>;
  }
  return (
    <table className="w-full border-collapse text-sm">
      <thead>
        <tr className="border-b border-hairline text-left text-xs uppercase tracking-wide text-ink-muted">
          <th className="py-2 pr-4 font-medium">Segment</th>
          <th className="py-2 pr-4 text-right font-medium">Listings</th>
          <th className="py-2 pr-4 text-right font-medium">MAE</th>
          <th className="py-2 pr-4 text-right font-medium">Mean error</th>
          <th className="py-2 text-right font-medium">Direction</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([value, metrics]) => (
          <tr key={value} className="border-b border-hairline last:border-0">
            <td className="py-2 pr-4">{titleise(value)}</td>
            <td className="tabular py-2 pr-4 text-right">{num(metrics.n_observations, 0)}</td>
            <td className="tabular py-2 pr-4 text-right">{num(metrics.mae, 2)}</td>
            <td className="tabular py-2 pr-4 text-right">{num(metrics.mean_error, 2)}</td>
            <td className="tabular py-2 text-right">{share(metrics.directional_accuracy, 0)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
