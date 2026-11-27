"use client";

import { pct } from "@/lib/format";

import { ChartFrame, SimpleTable } from "./chrome";

export type ScenarioRange = {
  bearish: number;
  base: number;
  bullish: number;
  intervalLower: number | null;
  intervalUpper: number | null;
  nominalCoverage: number | null;
  calibrationN: number | null;
};

const WIDTH = 720;
const HEIGHT = 120;
const PAD = 48;

/**
 * A number line, not a bar chart: the quantity is one estimate with a measured
 * spread around it, so the mark is a band plus three labelled points.
 */
export function ScenarioRangeChart({ range }: { range: ScenarioRange }) {
  const values = [range.bearish, range.base, range.bullish, range.intervalLower, range.intervalUpper]
    .filter((value): value is number => value !== null && Number.isFinite(value));
  const rawMin = Math.min(...values, 0);
  const rawMax = Math.max(...values, 0);
  const span = Math.max(rawMax - rawMin, 1);
  const min = rawMin - span * 0.12;
  const max = rawMax + span * 0.12;

  const x = (value: number) => PAD + ((value - min) / (max - min)) * (WIDTH - PAD * 2);
  const mid = HEIGHT / 2;

  const points = [
    { key: "bearish", label: "Bearish", value: range.bearish, anchor: "start" as const },
    { key: "base", label: "Base", value: range.base, anchor: "middle" as const },
    { key: "bullish", label: "Bullish", value: range.bullish, anchor: "end" as const },
  ];

  return (
    <ChartFrame
      title="Scenario range for the listing gain"
      description={
        range.nominalCoverage && range.calibrationN
          ? `The shaded band is the ${Math.round(range.nominalCoverage * 100)}% empirical range of out-of-sample errors measured over ${range.calibrationN} verified outcomes. It is where the listing gain has historically landed for comparable evidence, not a probability of profit.`
          : "Scenario points come from the measured spread of past errors."
      }
      tableView={
        <SimpleTable
          columns={["Scenario", "Listing gain"]}
          rows={[
            ["Bearish", pct(range.bearish)],
            ["Base", pct(range.base)],
            ["Bullish", pct(range.bullish)],
            ["Interval lower", pct(range.intervalLower)],
            ["Interval upper", pct(range.intervalUpper)],
          ]}
        />
      }
    >
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        className="h-[120px] w-full"
        role="img"
        aria-label={`Listing gain scenarios from ${pct(range.bearish)} to ${pct(range.bullish)}, base case ${pct(range.base)}`}
      >
        {range.intervalLower !== null && range.intervalUpper !== null ? (
          <rect
            x={x(range.intervalLower)}
            y={mid - 14}
            width={Math.max(x(range.intervalUpper) - x(range.intervalLower), 2)}
            height={28}
            rx={4}
            fill="var(--series-1)"
            fillOpacity={0.14}
          >
            <title>
              {`Interval ${pct(range.intervalLower)} to ${pct(range.intervalUpper)}`}
            </title>
          </rect>
        ) : null}

        <line
          x1={PAD}
          x2={WIDTH - PAD}
          y1={mid}
          y2={mid}
          stroke="var(--axis)"
          strokeWidth={2}
        />

        {min < 0 && max > 0 ? (
          <g>
            <line
              x1={x(0)}
              x2={x(0)}
              y1={mid - 24}
              y2={mid + 24}
              stroke="var(--gridline)"
              strokeWidth={2}
            />
            <text
              x={x(0)}
              y={mid + 38}
              textAnchor="middle"
              fontSize={10}
              fill="var(--text-muted)"
            >
              0%
            </text>
          </g>
        ) : null}

        <line
          x1={x(range.bearish)}
          x2={x(range.bullish)}
          y1={mid}
          y2={mid}
          stroke="var(--series-1)"
          strokeWidth={2}
        />

        {points.map((point) => (
          <g key={point.key}>
            <circle
              cx={x(point.value)}
              cy={mid}
              r={point.key === "base" ? 7 : 5}
              fill={point.key === "base" ? "var(--series-1)" : "var(--surface-1)"}
              stroke="var(--series-1)"
              strokeWidth={2}
            >
              <title>{`${point.label}: ${pct(point.value)}`}</title>
            </circle>
            <text
              x={x(point.value)}
              y={mid - 24}
              textAnchor="middle"
              fontSize={11}
              fontWeight={point.key === "base" ? 600 : 400}
              fill="var(--text-primary)"
            >
              {pct(point.value)}
            </text>
            <text
              x={x(point.value)}
              y={mid + 30}
              textAnchor="middle"
              fontSize={10}
              fill="var(--text-secondary)"
            >
              {point.label}
            </text>
          </g>
        ))}
      </svg>
    </ChartFrame>
  );
}
