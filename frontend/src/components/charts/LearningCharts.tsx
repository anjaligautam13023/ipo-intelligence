"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";

import { date, num, pct, share } from "@/lib/format";
import type { PredictedVsActualPoint, TrendPoint } from "@/lib/types";

import {
  ChartFrame,
  GRID,
  Legend,
  SERIES,
  SURFACE,
  SimpleTable,
  TooltipCard,
  axisProps,
} from "./chrome";

/**
 * Predicted against actual, with the line of perfect prediction as the reference.
 * One series: the diagonal is the benchmark, so colour carries no extra variable.
 */
export function PredictedVsActualChart({ points }: { points: PredictedVsActualPoint[] }) {
  if (!points.length) return null;
  const values = points.flatMap((p) => [p.predicted_gain_pct, p.actual_gain_pct]);
  const min = Math.floor(Math.min(...values, 0) / 10) * 10;
  const max = Math.ceil(Math.max(...values, 0) / 10) * 10;

  return (
    <ChartFrame
      title="Predicted against actual listing gain"
      description="Each point is one verified listing. Points on the dashed line were predicted exactly; above it the platform under-predicted, below it over-predicted."
      legend={<Legend items={[{ label: "Verified listing", color: SERIES[0] }]} />}
      tableView={
        <SimpleTable
          columns={["Company", "Listed", "Predicted", "Actual", "Error"]}
          rows={points.map((p) => [
            p.company_name ?? p.slug ?? String(p.ipo_id),
            date(p.listing_date),
            pct(p.predicted_gain_pct),
            pct(p.actual_gain_pct),
            `${num(p.error_pct_points, 2)} pp`,
          ])}
        />
      }
    >
      <div className="h-[320px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 8, right: 16, bottom: 28, left: 8 }}>
            <CartesianGrid stroke={GRID} />
            <XAxis
              type="number"
              dataKey="predicted_gain_pct"
              domain={[min, max]}
              {...axisProps}
              label={{
                value: "Predicted gain (%)",
                position: "insideBottom",
                offset: -16,
                fill: "var(--text-muted)",
                fontSize: 11,
              }}
            />
            <YAxis
              type="number"
              dataKey="actual_gain_pct"
              domain={[min, max]}
              width={56}
              {...axisProps}
              label={{
                value: "Actual gain (%)",
                angle: -90,
                position: "insideLeft",
                fill: "var(--text-muted)",
                fontSize: 11,
              }}
            />
            <ZAxis range={[70, 70]} />
            <ReferenceLine
              segment={[
                { x: min, y: min },
                { x: max, y: max },
              ]}
              stroke="var(--axis)"
              strokeDasharray="4 4"
              strokeWidth={2}
            />
            <Tooltip
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null;
                const point = payload[0].payload as PredictedVsActualPoint;
                return (
                  <TooltipCard
                    title={point.company_name ?? point.slug ?? `IPO ${point.ipo_id}`}
                    rows={[
                      { label: "Listed", value: date(point.listing_date) },
                      { label: "Predicted", value: pct(point.predicted_gain_pct), swatch: SERIES[0] },
                      { label: "Actual", value: pct(point.actual_gain_pct) },
                      { label: "Error", value: `${num(point.error_pct_points, 2)} pp` },
                      {
                        label: "Inside interval",
                        value: point.interval_covered === null ? "not measured" : point.interval_covered ? "yes" : "no",
                      },
                    ]}
                  />
                );
              }}
            />
            <Scatter data={points} isAnimationActive={false}>
              {points.map((point) => (
                <Cell
                  key={point.ipo_id}
                  fill={SERIES[0]}
                  stroke={SURFACE}
                  strokeWidth={2}
                />
              ))}
            </Scatter>
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    </ChartFrame>
  );
}

/** Mean absolute error over successive evaluations. One series, one axis. */
export function MaeTrendChart({ points }: { points: TrendPoint[] }) {
  const usable = points.filter((point) => point.mae !== null);
  if (usable.length < 2) return null;
  const data = usable.map((point) => ({
    label: date(point.evaluated_at),
    mae: point.mae,
    n: point.n_observations,
    model: point.model,
  }));

  return (
    <ChartFrame
      title="Mean absolute error over successive evaluations"
      description="Lower is better. Each point re-measures every scored prediction, so the series moves as verified outcomes accumulate."
      tableView={
        <SimpleTable
          columns={["Evaluated", "Model", "Observations", "MAE"]}
          rows={data.map((d) => [d.label, d.model ?? "", d.n, num(d.mae, 2)])}
        />
      }
    >
      <div className="h-[260px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 16, bottom: 4, left: 4 }}>
            <CartesianGrid vertical={false} stroke={GRID} />
            <XAxis dataKey="label" {...axisProps} />
            <YAxis
              width={48}
              {...axisProps}
              tickFormatter={(value: number) => `${value} pp`}
            />
            <Tooltip
              content={({ active, payload, label }) =>
                active && payload?.length ? (
                  <TooltipCard
                    title={String(label)}
                    rows={[
                      { label: "MAE", value: `${num(Number(payload[0].value), 2)} pp`, swatch: SERIES[0] },
                      { label: "Observations", value: String(payload[0].payload.n) },
                      { label: "Model", value: String(payload[0].payload.model ?? "") },
                    ]}
                  />
                ) : null
              }
            />
            <Line
              type="monotone"
              dataKey="mae"
              stroke={SERIES[0]}
              strokeWidth={2}
              dot={{ r: 4, fill: SERIES[0], stroke: SURFACE, strokeWidth: 2 }}
              activeDot={{ r: 6 }}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </ChartFrame>
  );
}

/** Signed error distribution, so a systematic bias is visible rather than averaged away. */
export function ErrorDistributionChart({ points }: { points: PredictedVsActualPoint[] }) {
  if (points.length < 4) return null;
  const errors = points.map((point) => point.error_pct_points);
  const min = Math.floor(Math.min(...errors) / 10) * 10;
  const max = Math.ceil(Math.max(...errors) / 10) * 10;
  const buckets: { label: string; count: number; start: number }[] = [];
  for (let start = min; start < max; start += 10) {
    buckets.push({
      label: `${start} to ${start + 10}`,
      start,
      count: errors.filter((error) => error >= start && error < start + 10).length,
    });
  }

  return (
    <ChartFrame
      title="Distribution of prediction error"
      description="Actual gain minus predicted gain, in percentage points. A distribution centred away from zero means a systematic bias, not noise."
      tableView={
        <SimpleTable
          columns={["Error range (pp)", "Listings"]}
          rows={buckets.map((bucket) => [bucket.label, bucket.count])}
        />
      }
    >
      <div className="h-[240px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={buckets} margin={{ top: 8, right: 16, bottom: 4, left: 4 }}>
            <CartesianGrid vertical={false} stroke={GRID} />
            <XAxis dataKey="label" {...axisProps} interval={0} angle={-20} textAnchor="end" height={48} />
            <YAxis width={36} {...axisProps} allowDecimals={false} />
            <ReferenceLine x="0 to 10" stroke="var(--axis)" strokeWidth={2} />
            <Tooltip
              cursor={{ fill: GRID, fillOpacity: 0.35 }}
              content={({ active, payload, label }) =>
                active && payload?.length ? (
                  <TooltipCard
                    title={`Error ${String(label)} pp`}
                    rows={[
                      {
                        label: "Listings",
                        value: String(payload[0].value),
                        swatch: SERIES[0],
                      },
                    ]}
                  />
                ) : null
              }
            />
            <Bar
              dataKey="count"
              radius={[4, 4, 0, 0]}
              barSize={28}
              isAnimationActive={false}
              stroke={SURFACE}
              strokeWidth={2}
            >
              {buckets.map((bucket) => (
                <Cell key={bucket.label} fill={SERIES[0]} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </ChartFrame>
  );
}

/**
 * Gap, in percentage points, between observed and nominal interval coverage at which
 * the interval is called mis-calibrated rather than merely noisy.
 */
const COVERAGE_GAP_FLAG_POINTS = 10;

/** Coverage against the interval's own nominal level: the calibration check. */
export function CoverageChart({
  observed,
  nominal,
}: {
  observed: number | null;
  nominal: number | null;
}) {
  if (observed === null || nominal === null) return null;
  const data = [
    { label: "Observed coverage", value: observed * 100 },
    { label: "Nominal coverage", value: nominal * 100 },
  ];
  const gapPoints = (observed - nominal) * 100;
  const flagged = Math.abs(gapPoints) > COVERAGE_GAP_FLAG_POINTS;
  return (
    <ChartFrame
      title="Prediction interval calibration"
      description="How often the actual gain fell inside the stated interval, against how often it should have. A gap means the interval is too narrow or too wide."
      tableView={
        <SimpleTable
          columns={["Measure", "Value"]}
          rows={data.map((d) => [d.label, share(d.value / 100, 1)])}
        />
      }
    >
      <div className="h-[150px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart
            data={data}
            layout="vertical"
            margin={{ top: 4, right: 56, bottom: 4, left: 4 }}
            barCategoryGap={12}
          >
            <CartesianGrid horizontal={false} stroke={GRID} />
            <XAxis
              type="number"
              domain={[0, 100]}
              {...axisProps}
              tickFormatter={(value: number) => `${value}%`}
            />
            <YAxis type="category" dataKey="label" width={150} {...axisProps} />
            <Tooltip
              cursor={{ fill: GRID, fillOpacity: 0.35 }}
              content={({ active, payload }) =>
                active && payload?.length ? (
                  <TooltipCard
                    title={String(payload[0].payload.label)}
                    rows={[
                      {
                        label: "Share",
                        value: share(Number(payload[0].value) / 100, 1),
                        swatch: SERIES[0],
                      },
                    ]}
                  />
                ) : null
              }
            />
            <Bar dataKey="value" radius={[0, 4, 4, 0]} barSize={16} isAnimationActive={false}>
              {data.map((entry) => (
                <Cell key={entry.label} fill={SERIES[0]} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
      {flagged ? (
        <p
          className="mt-2 border-l-2 pl-2 text-xs text-ink-secondary"
          style={{ borderColor: "var(--status-warning)" }}
        >
          Observed coverage is {share(Math.abs(gapPoints) / 100, 1)}{" "}
          {gapPoints < 0 ? "below" : "above"} the stated level, a gap wider than{" "}
          {COVERAGE_GAP_FLAG_POINTS} percentage points. The interval is{" "}
          {gapPoints < 0 ? "too narrow" : "wider than it needs to be"} on this sample, so
          treat its stated level as unverified.
        </p>
      ) : null}
    </ChartFrame>
  );
}
