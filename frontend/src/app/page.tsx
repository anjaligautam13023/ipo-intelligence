import Link from "next/link";

import { MaeTrendChart } from "@/components/charts/LearningCharts";
import { Card, ErrorNote, MissingNote, Section, StatTile } from "@/components/ui";
import { DEFAULT_TARGET, api, attempt } from "@/lib/api";
import { date, num, share, titleise } from "@/lib/format";

export const dynamic = "force-dynamic";

export default async function DashboardPage() {
  const [dashboard, trend, upcoming] = await Promise.all([
    attempt(api.dashboard(DEFAULT_TARGET)),
    attempt(api.trend(DEFAULT_TARGET)),
    attempt(api.upcoming()),
  ]);

  if (!dashboard.ok) {
    return <ErrorNote error={dashboard.error} status={dashboard.status} />;
  }

  const d = dashboard.data;
  const accuracyKnown = d.learning.evaluated_predictions > 0;

  return (
    <div className="space-y-8">
      <header>
        <h1 className="text-xl font-semibold tracking-tight">Mainboard IPO intelligence</h1>
        <p className="mt-1 max-w-3xl text-sm text-ink-secondary">
          Every figure on this platform carries a source and a timestamp. A listing-gain
          estimate is published only where verified historical outcomes support one, and the
          platform&apos;s own accuracy is measured against those outcomes rather than asserted.
        </p>
        <p className="mt-1 text-xs text-ink-muted">As of {date(d.as_of)}</p>
      </header>

      <Section title="Coverage" subtitle="Mainboard issues this platform is tracking.">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
          <StatTile label="Tracked" value={num(d.ipos.tracked_mainboard, 0)} />
          <StatTile label="Upcoming" value={num(d.ipos.upcoming, 0)} />
          <StatTile label="Open" value={num(d.ipos.open, 0)} />
          <StatTile label="Awaiting listing" value={num(d.ipos.awaiting_listing, 0)} />
          <StatTile label="Listed" value={num(d.ipos.listed, 0)} />
          <StatTile
            label="Listed in 90 days"
            value={num(d.ipos.recently_listed_90d, 0)}
          />
        </div>
      </Section>

      <Section
        title="Predictions"
        subtitle="A refusal is a first-class outcome: it means the evidence did not support a number."
      >
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <StatTile label="Predictions generated" value={num(d.predictions.total, 0)} />
          <StatTile label="With a numeric estimate" value={num(d.predictions.numeric, 0)} />
          <StatTile
            label="Refused for thin evidence"
            value={num(d.predictions.refused_for_insufficient_evidence, 0)}
            note={`A number is published only above ${share(d.data.min_evidence_completeness_for_prediction, 0)} evidence completeness.`}
          />
        </div>
      </Section>

      <Section
        title="Measured accuracy"
        subtitle={
          accuracyKnown
            ? `Scored against ${num(d.learning.evaluated_predictions, 0)} verified listing outcome(s) for the ${d.target.replace(/_/g, " ")} target.`
            : "The platform reports no accuracy until it has scored a prediction against a verified exchange outcome."
        }
      >
        {accuracyKnown ? (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <StatTile
              label="Mean absolute error"
              value={`${num(d.learning.mae, 2)} pp`}
              note="Average miss in percentage points"
            />
            <StatTile label="RMSE" value={`${num(d.learning.rmse, 2)} pp`} />
            <StatTile
              label="Mean error"
              value={`${num(d.learning.mean_error, 2)} pp`}
              note={
                (d.learning.mean_error ?? 0) > 0
                  ? "Positive means the platform under-predicts on average"
                  : "Negative means the platform over-predicts on average"
              }
            />
            <StatTile
              label="Directional accuracy"
              value={share(d.learning.directional_accuracy, 0)}
              note="Share of listings where the sign was right"
            />
            <StatTile
              label="Interval coverage"
              value={share(d.learning.interval_coverage, 0)}
              note={
                d.learning.interval_nominal_coverage
                  ? `Against a stated ${share(d.learning.interval_nominal_coverage, 0)}`
                  : null
              }
            />
          </div>
        ) : (
          <MissingNote>{d.learning.note}</MissingNote>
        )}
      </Section>

      {trend.ok ? <MaeTrendChart points={trend.data} /> : null}

      <Section title="Model in use">
        <Card className="space-y-3">
          <div className="grid grid-cols-1 gap-x-8 gap-y-2 sm:grid-cols-2">
            <Row label="Production model" value={d.model.production ?? "none promoted"} />
            <Row label="Kind" value={titleise(d.model.production_kind)} />
            <Row
              label="Calibration"
              value={
                d.model.calibration_available
                  ? `fitted on ${num(d.model.calibration_observations, 0)} verified outcome(s)`
                  : "unavailable"
              }
            />
            <Row
              label="Verified outcomes"
              value={`${num(d.learning.verified_listing_outcomes, 0)} of ${num(d.model.calibration_required, 0)} needed`}
            />
            <Row
              label="Training rows"
              value={`${num(d.learning.training_rows, 0)} of ${num(d.model.min_training_observations_for_ml, 0)} needed for machine learning`}
            />
            <Row label="Provenance rows" value={num(d.data.provenance_rows, 0)} />
          </div>
          {d.model.calibration_blocker ? (
            <MissingNote>{d.model.calibration_blocker}</MissingNote>
          ) : null}
        </Card>
      </Section>

      {upcoming.ok && upcoming.data.length ? (
        <Section title="Open and upcoming">
          <Card>
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-hairline text-left text-xs uppercase tracking-wide text-ink-muted">
                  <th className="py-2 pr-4 font-medium">Company</th>
                  <th className="py-2 pr-4 font-medium">Status</th>
                  <th className="py-2 pr-4 font-medium">Opens</th>
                  <th className="py-2 pr-4 font-medium">Closes</th>
                  <th className="py-2 font-medium">Price band</th>
                </tr>
              </thead>
              <tbody>
                {upcoming.data.map((row) => {
                  const band = (row.price_band as (number | null)[] | undefined) ?? [];
                  return (
                    <tr key={String(row.slug)} className="border-b border-hairline last:border-0">
                      <td className="py-2 pr-4">
                        <Link
                          href={`/ipos/${String(row.slug)}`}
                          className="text-series-1 underline decoration-dotted underline-offset-2"
                        >
                          {String(row.company_name)}
                        </Link>
                      </td>
                      <td className="py-2 pr-4 text-ink-secondary">{titleise(String(row.status))}</td>
                      <td className="tabular py-2 pr-4">{date(row.open_date as string)}</td>
                      <td className="tabular py-2 pr-4">{date(row.close_date as string)}</td>
                      <td className="tabular py-2">
                        {band[0] !== null && band[0] !== undefined
                          ? `₹${num(band[0], 0)} – ₹${num(band[1], 0)}`
                          : "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </Card>
        </Section>
      ) : null}

      <Section title="What this platform refuses to do">
        <Card>
          <ul className="list-disc space-y-1.5 pl-5 text-sm text-ink-secondary">
            <li>
              Publish a listing-gain number without a calibration fitted on verified
              outcomes. Below {num(d.model.calibration_required, 0)} outcomes it returns
              &ldquo;Insufficient verified evidence to generate a reliable listing gain
              estimate.&rdquo;
            </li>
            <li>Store a figure with no source, or fill a missing input with a default.</li>
            <li>
              Treat a grey market premium as exchange data, or use it in a prediction unless a
              backtest shows it lowers out-of-sample error.
            </li>
            <li>Train on an unverified outcome, or use any input dated after a prediction.</li>
            <li>Overwrite a prediction. Corrections create a new row that supersedes the old one.</li>
          </ul>
        </Card>
      </Section>
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-hairline py-1.5">
      <span className="text-sm text-ink-secondary">{label}</span>
      <span className="tabular text-sm font-medium">{value}</span>
    </div>
  );
}
