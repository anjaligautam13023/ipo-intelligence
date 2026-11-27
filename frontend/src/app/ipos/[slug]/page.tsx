import Link from "next/link";

import { FinancialTrendChart } from "@/components/charts/FinancialTrendChart";
import { SubscriptionChart } from "@/components/charts/SubscriptionChart";
import { ValuationComparisonChart } from "@/components/charts/ValuationComparisonChart";
import { MetricTable } from "@/components/MetricTable";
import {
  Badge,
  Card,
  ErrorNote,
  FindingList,
  KeyValue,
  MissingNote,
  Section,
  StatTile,
} from "@/components/ui";
import { api, attempt } from "@/lib/api";
import {
  ABSENT,
  date,
  dateTime,
  inr,
  inrCompact,
  multiple,
  num,
  pct,
  plainPct,
  share,
  titleise,
} from "@/lib/format";
import type { AnalysisBlock } from "@/lib/types";

export const dynamic = "force-dynamic";

const SECTIONS = [
  ["overview", "1. IPO overview"],
  ["financials", "2. Financial analysis"],
  ["subscription", "3. Subscription analysis"],
  ["valuation", "4. Valuation analysis"],
  ["peers", "5. Peer comparison"],
  ["market", "6. Market conditions"],
  ["gmp", "7. Grey market premium"],
  ["risk", "8. Risk analysis"],
  ["prediction", "9. Listing gain prediction"],
  ["evidence", "10. Evidence and sources"],
] as const;

export default async function IpoPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const [detail, analysisResult, sources] = await Promise.all([
    attempt(api.ipo(slug)),
    attempt(api.analysis(slug)),
    attempt(api.ipoSources(slug)),
  ]);

  if (!detail.ok) return <ErrorNote error={detail.error} status={detail.status} />;
  if (!analysisResult.ok) return <ErrorNote error={analysisResult.error} status={analysisResult.status} />;

  const ipo = detail.data;
  const { analysis, scoring, effective_price: effectivePrice, as_of: asOf } = analysisResult.data;
  const blocks = analysis.blocks;
  const openPrediction = ipo.predictions.find((p) => p.target === "listing_open_gain_pct");
  const verified = ipo.actual_results.find((r) => r.is_verified);

  return (
    <div className="space-y-8">
      <header className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-xl font-semibold tracking-tight">{ipo.company_name}</h1>
          <Badge tone={ipo.status === "open" ? "info" : "neutral"}>{titleise(ipo.status)}</Badge>
          <Badge tone="neutral">{ipo.exchange}</Badge>
          {ipo.symbol ? <Badge tone="neutral">{ipo.symbol}</Badge> : null}
        </div>
        <p className="text-sm text-ink-secondary">
          Analysis computed as of {dateTime(asOf)} using only inputs dated on or before that
          moment. Evidence completeness {share(analysis.evidence_completeness, 0)}.
        </p>
        {ipo.notes ? (
          <MissingNote>{ipo.notes}</MissingNote>
        ) : null}
        <nav className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
          {SECTIONS.map(([id, label]) => (
            <a key={id} href={`#${id}`} className="text-series-1 hover:underline">
              {label}
            </a>
          ))}
        </nav>
      </header>

      <Section
        id="overview"
        title="1. IPO overview"
        aside={
          <Link
            href={`/ipos/${slug}/prediction`}
            className="rounded border border-series-1 px-3 py-1.5 text-sm text-series-1"
          >
            Open the prediction page
          </Link>
        }
      >
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <StatTile
              label="Price used for arithmetic"
              value={inr(effectivePrice)}
              note={
                ipo.issue_price
                  ? "Fixed issue price"
                  : "Upper end of the band, the conservative choice for gain arithmetic"
              }
            />
            <StatTile label="Lot size" value={ipo.lot_size ? num(ipo.lot_size, 0) : ABSENT} />
            <StatTile label="Issue size" value={inrCompact(ipo.total_issue_size_inr)} />
            <StatTile
              label="Post-issue market cap"
              value={inrCompact(
                blocks.valuation?.metrics?.post_issue_market_cap_inr?.value ??
                  ipo.post_issue_market_cap_inr,
              )}
            />
          </div>

          <Card>
            <KeyValue
              rows={[
                { label: "Opens", value: date(ipo.open_date) },
                { label: "Closes", value: date(ipo.close_date) },
                { label: "Allotment", value: date(ipo.allotment_date) },
                { label: "Lists", value: date(ipo.listing_date) },
                {
                  label: "Price band",
                  value: ipo.price_band_lower
                    ? `${inr(ipo.price_band_lower, 0)} – ${inr(ipo.price_band_upper, 0)}`
                    : ABSENT,
                },
                { label: "Face value", value: inr(ipo.face_value, 0) },
                { label: "Fresh issue", value: inrCompact(ipo.fresh_issue_inr) },
                { label: "Offer for sale", value: inrCompact(ipo.ofs_inr) },
                { label: "Anchor portion", value: inrCompact(ipo.anchor_portion_inr) },
                {
                  label: "Shares outstanding post issue",
                  value: ipo.shares_outstanding_post_issue
                    ? num(ipo.shares_outstanding_post_issue, 0)
                    : ABSENT,
                },
                {
                  label: "Promoter holding before",
                  value: plainPct(ipo.promoter_holding_pre_pct),
                },
                {
                  label: "Promoter holding after",
                  value: plainPct(ipo.promoter_holding_post_pct),
                },
                { label: "Registrar", value: ipo.registrar ?? ABSENT },
                {
                  label: "Lead managers",
                  value: ipo.lead_managers?.length ? ipo.lead_managers.join(", ") : ABSENT,
                },
                { label: "Sector", value: ipo.sector ?? ABSENT },
              ]}
            />
            {ipo.objects_of_issue?.length ? (
              <div className="mt-4">
                <h3 className="text-xs uppercase tracking-wide text-ink-muted">
                  Use of fresh issue proceeds
                </h3>
                <ul className="mt-1 list-disc pl-5 text-sm text-ink-secondary">
                  {ipo.objects_of_issue.map((object) => (
                    <li key={String(object)}>{String(object)}</li>
                  ))}
                </ul>
              </div>
            ) : (
              <p className="mt-4 text-sm text-ink-muted">
                Objects of the issue have not been ingested.
              </p>
            )}
            {ipo.rhp_url ? (
              <p className="mt-3 text-xs">
                <a
                  href={ipo.rhp_url}
                  className="text-series-1 underline decoration-dotted underline-offset-2"
                  rel="noreferrer noopener"
                  target="_blank"
                >
                  Red herring prospectus
                </a>
              </p>
            ) : null}
          </Card>

          {verified ? (
            <Card>
              <h3 className="text-sm font-semibold">Verified listing outcome</h3>
              <p className="mt-1 text-xs text-ink-muted">
                Actual result from {verified.exchange}, verified {dateTime(verified.verified_at)}.
                This is an outcome, not an estimate.
              </p>
              <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4">
                <StatTile label="Opened at" value={inr(verified.listing_open_price)} />
                <StatTile
                  label="Opening gain"
                  value={pct(verified.actual_open_gain_pct)}
                  tone={(verified.actual_open_gain_pct ?? 0) >= 0 ? "good" : "critical"}
                />
                <StatTile label="Closed at" value={inr(verified.listing_close_price)} />
                <StatTile
                  label="Closing gain"
                  value={pct(verified.actual_close_gain_pct)}
                  tone={(verified.actual_close_gain_pct ?? 0) >= 0 ? "good" : "critical"}
                />
              </div>
            </Card>
          ) : null}

          {ipo.actual_results.some((r) => !r.is_verified) ? (
            <MissingNote>
              An unverified listing outcome is on file. It is shown for reference only and is
              excluded from training and from model evaluation until an official exchange
              record confirms it.
            </MissingNote>
          ) : null}
        </div>
      </Section>

      <Section
        id="financials"
        title="2. Financial analysis"
        subtitle={blockSubtitle(blocks.financials, "No financial statements have been ingested.")}
      >
        <div className="space-y-4">
          {financialSeries(blocks.financials).length ? (
            <FinancialTrendChart data={financialSeries(blocks.financials)} />
          ) : null}
          <Card>
            <MetricTable
              metrics={blocks.financials?.metrics ?? {}}
              keys={[
                "revenue_latest",
                "pat_latest",
                "revenue_growth_pct",
                "revenue_cagr_pct",
                "pat_growth_pct",
                "pat_cagr_pct",
                "ebitda_growth_pct",
                "ebitda_margin_pct",
                "pat_margin_pct",
                "pat_margin_change_pct_points",
                "eps_latest",
                "roe_pct",
                "roce_pct",
                "debt_to_equity",
                "current_ratio",
                "operating_cash_flow",
                "free_cash_flow",
                "ocf_to_pat",
                "exceptional_share_of_pat",
                "contingent_liabilities_to_equity",
                "related_party_to_revenue",
                "top_customer_revenue_share_pct",
                "top5_customer_revenue_share_pct",
                "largest_segment_revenue_share_pct",
              ]}
            />
          </Card>
          <Card>
            <h3 className="mb-2 text-sm font-semibold">What the financials show</h3>
            <FindingList
              findings={blocks.financials?.findings ?? []}
              emptyMessage="No financial observation crossed a configured threshold."
            />
          </Card>
        </div>
      </Section>

      <Section
        id="subscription"
        title="3. Subscription analysis"
        subtitle={blockSubtitle(
          blocks.subscription,
          "No subscription readings are available yet. For an upcoming issue that is expected, not a data failure.",
        )}
      >
        <div className="space-y-4">
          {subscriptionSeries(blocks.subscription).length ? (
            <SubscriptionChart data={subscriptionSeries(blocks.subscription)} />
          ) : null}
          <Card>
            <MetricTable
              metrics={blocks.subscription?.metrics ?? {}}
              keys={[
                "qib_subscription_times",
                "nii_subscription_times",
                "bnii_subscription_times",
                "snii_subscription_times",
                "retail_subscription_times",
                "employee_subscription_times",
                "shareholder_subscription_times",
                "overall_subscription_final_times",
                "overall_subscription_day1_times",
                "subscription_acceleration",
                "institutional_to_retail_ratio",
                "nii_to_retail_ratio",
                "qib_share_of_bid_value_pct",
                "category_dispersion",
                "demand_quality_index",
              ]}
            />
          </Card>
          <Card>
            <h3 className="mb-2 text-sm font-semibold">What the book shows</h3>
            <FindingList
              findings={blocks.subscription?.findings ?? []}
              emptyMessage="No subscription observation crossed a configured threshold."
            />
          </Card>
        </div>
      </Section>

      <Section
        id="valuation"
        title="4. Valuation analysis"
        subtitle={
          blocks.valuation?.extras?.verdict
            ? `Verdict: ${titleise(String(blocks.valuation.extras.verdict))}. ${String(blocks.valuation.extras.verdict_reason ?? "")}`
            : "No valuation could be computed."
        }
      >
        <div className="space-y-4">
          {valuationSeries(blocks.valuation).length >= 2 ? (
            <ValuationComparisonChart
              title="Issue pricing against the peer median"
              description="Post-issue P/E on the latest reported profit, against the median of comparables that passed the comparability gate."
              data={valuationSeries(blocks.valuation)}
            />
          ) : null}
          <Card>
            <MetricTable
              metrics={blocks.valuation?.metrics ?? {}}
              keys={[
                "post_issue_market_cap_inr",
                "pre_issue_market_cap_inr",
                "eps_post_issue",
                "post_issue_pe",
                "pre_issue_pe",
                "book_value_per_share_post_issue",
                "price_to_book",
                "enterprise_value_inr",
                "ev_to_ebitda",
                "peer_median_pe",
                "peer_median_pb",
                "peer_median_ev_ebitda",
                "premium_to_peer_pe_pct",
                "premium_to_peer_pb_pct",
                "implied_fair_price_low",
                "implied_fair_price_mid",
                "implied_fair_price_high",
                "upside_to_peer_median_pct",
              ]}
            />
          </Card>
          <AssumptionList
            title="Valuation assumptions"
            assumptions={blocks.valuation?.extras?.assumptions as Record<string, string> | undefined}
          />
          <FormulaTrace trace={blocks.valuation?.extras?.formula_trace as any[] | undefined} />
        </div>
      </Section>

      <Section
        id="peers"
        title="5. Peer comparison"
        subtitle="A comparable counts towards the median only with a recorded business and financial rationale and a comparability score above the gate."
      >
        <PeerTable block={blocks.valuation} />
      </Section>

      <Section
        id="market"
        title="6. Market conditions"
        subtitle={
          blocks.market?.extras?.market_regime
            ? `Regime at the analysis timestamp: ${titleise(String(blocks.market.extras.market_regime))}. ${String(blocks.market.extras.market_regime_reason ?? "")}`
            : "No market snapshot on or before the analysis timestamp. Conditions are treated as unknown, not neutral."
        }
      >
        <div className="space-y-4">
          <Card>
            <MetricTable
              metrics={blocks.market?.metrics ?? {}}
              keys={[
                "nifty50_return_1m_pct",
                "nifty50_return_3m_pct",
                "sensex_return_1m_pct",
                "sector_index_return_1m_pct",
                "india_vix",
                "nifty_drawdown_from_52w_high_pct",
                "realized_volatility_20d_pct",
                "trailing_ipo_avg_listing_gain_pct",
              ]}
            />
          </Card>
          <Card>
            <h3 className="mb-2 text-sm font-semibold">Market observations</h3>
            <FindingList
              findings={blocks.market?.findings ?? []}
              emptyMessage="Market indicators sat inside their normal ranges."
            />
          </Card>
        </div>
      </Section>

      <Section id="gmp" title="7. Grey market premium">
        <GmpPanel block={blocks.gmp} />
      </Section>

      <Section
        id="risk"
        title="8. Risk analysis"
        subtitle="Each risk is labelled by where it comes from: a document disclosure, or an observation this platform derived from the data it holds."
      >
        <div className="space-y-4">
          <Card>
            <MetricTable
              metrics={blocks.risk?.metrics ?? {}}
              keys={["risk_load", "high_severity_risk_count", "sourced_risk_share"]}
            />
          </Card>
          <RiskTable block={blocks.risk} />
        </div>
      </Section>

      <Section
        id="prediction"
        title="9. Listing gain prediction"
        aside={
          <Link
            href={`/ipos/${slug}/prediction`}
            className="rounded border border-series-1 px-3 py-1.5 text-sm text-series-1"
          >
            Full prediction and workings
          </Link>
        }
      >
        {openPrediction ? (
          openPrediction.is_numeric ? (
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <StatTile label="Bearish" value={pct(openPrediction.bearish_gain_pct)} />
              <StatTile
                label="Base"
                value={pct(openPrediction.base_gain_pct)}
                note={`Model ${openPrediction.model_version ?? ABSENT}`}
              />
              <StatTile label="Bullish" value={pct(openPrediction.bullish_gain_pct)} />
              <StatTile
                label="Interval"
                value={
                  openPrediction.interval_lower_gain_pct !== null
                    ? `${pct(openPrediction.interval_lower_gain_pct)} to ${pct(openPrediction.interval_upper_gain_pct)}`
                    : ABSENT
                }
                note="Empirical range of past out-of-sample errors"
              />
            </div>
          ) : (
            <MissingNote>
              <strong>Insufficient verified evidence to generate a reliable listing gain
              estimate.</strong>{" "}
              {openPrediction.refusal_reason}
            </MissingNote>
          )
        ) : (
          <MissingNote>
            No prediction has been generated for this issue yet. Open the prediction page to
            generate one; it will be refused if the evidence does not support a number.
          </MissingNote>
        )}
      </Section>

      <Section
        id="evidence"
        title="10. Evidence and sources"
        subtitle={`Evidence completeness ${share(analysis.evidence_completeness, 0)}. Scoring confidence multiplier ${share(scoring.confidence_multiplier, 0)}.`}
      >
        <div className="space-y-4">
          <Card>
            <h3 className="mb-2 text-sm font-semibold">What the platform has, and what it lacks</h3>
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-hairline text-left text-xs uppercase tracking-wide text-ink-muted">
                  <th className="py-2 pr-4 font-medium">Input</th>
                  <th className="py-2 pr-4 text-right font-medium">Weight</th>
                  <th className="py-2 pr-4 font-medium">Available</th>
                  <th className="py-2 font-medium">Notes</th>
                </tr>
              </thead>
              <tbody>
                {analysis.evidence_detail.map((item) => (
                  <tr key={item.key} className="border-b border-hairline last:border-0">
                    <td className="py-2 pr-4">{item.label}</td>
                    <td className="tabular py-2 pr-4 text-right">{num(item.weight, 1)}</td>
                    <td className="py-2 pr-4">
                      {item.available ? (
                        <Badge tone="good">present</Badge>
                      ) : item.critical ? (
                        <Badge tone="critical">missing, critical</Badge>
                      ) : (
                        <Badge tone="warning">missing</Badge>
                      )}
                    </td>
                    <td className="py-2 text-xs text-ink-secondary">
                      {item.note ?? (item.metric ? `from ${item.block}.${item.metric}` : "")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>

          <Card>
            <h3 className="mb-2 text-sm font-semibold">
              Provenance ({ipo.source_count} recorded field{ipo.source_count === 1 ? "" : "s"})
            </h3>
            {sources.ok && sources.data.length ? (
              <div className="max-h-[420px] overflow-y-auto">
                <table className="w-full border-collapse text-xs">
                  <thead className="sticky top-0 bg-surface">
                    <tr className="border-b border-hairline text-left uppercase tracking-wide text-ink-muted">
                      <th className="py-2 pr-3 font-medium">Field</th>
                      <th className="py-2 pr-3 font-medium">Source</th>
                      <th className="py-2 pr-3 font-medium">Status</th>
                      <th className="py-2 pr-3 text-right font-medium">Quality</th>
                      <th className="py-2 font-medium">Retrieved</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sources.data.map((row) => (
                      <tr key={row.id} className="border-b border-hairline last:border-0">
                        <td className="py-1.5 pr-3 font-mono text-[11px]">{row.field_path}</td>
                        <td className="py-1.5 pr-3">
                          {row.source_url ? (
                            <a
                              href={row.source_url}
                              target="_blank"
                              rel="noreferrer noopener"
                              className="text-series-1 underline decoration-dotted underline-offset-2"
                            >
                              {row.source_name ?? titleise(row.source_type)}
                            </a>
                          ) : (
                            row.source_name ?? titleise(row.source_type)
                          )}
                          <span className="ml-1 text-ink-muted">
                            ({titleise(row.source_type)}
                            {row.document_page ? `, p.${row.document_page}` : ""})
                          </span>
                        </td>
                        <td className="py-1.5 pr-3">
                          <Badge
                            tone={
                              row.verification_status === "verified"
                                ? "good"
                                : row.verification_status === "unverified"
                                  ? "warning"
                                  : "neutral"
                            }
                          >
                            {titleise(row.verification_status)}
                          </Badge>
                        </td>
                        <td className="tabular py-1.5 pr-3 text-right">{num(row.confidence, 2)}</td>
                        <td className="py-1.5">{dateTime(row.retrieved_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <MissingNote>No provenance rows are recorded for this issue.</MissingNote>
            )}
          </Card>

          {analysis.missing_all.length ? (
            <Card>
              <h3 className="mb-2 text-sm font-semibold">Unavailable metrics</h3>
              <p className="text-xs text-ink-secondary">
                These were not computed because an input was missing. None of them was
                substituted with a default.
              </p>
              <ul className="mt-2 flex flex-wrap gap-2">
                {analysis.missing_all.map((key) => (
                  <li key={key} className="rounded border border-hairline px-2 py-0.5 text-xs text-ink-secondary">
                    {key}
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
        </div>
      </Section>
    </div>
  );
}

function blockSubtitle(block: AnalysisBlock | undefined, fallback: string): string {
  if (!block || !Object.keys(block.metrics).length) {
    return String(block?.extras?.reason ?? fallback);
  }
  return `${Math.round(block.completeness * 100)}% of this section's metrics could be computed from the data on file.`;
}

function financialSeries(block: AnalysisBlock | undefined) {
  const years = (block?.extras?.fiscal_years as string[] | undefined) ?? [];
  if (years.length === 0) return [];
  const revenue = block?.metrics?.revenue_latest?.value ?? null;
  const pat = block?.metrics?.pat_latest?.value ?? null;
  const prior = block?.metrics?.revenue_growth_pct;
  if (revenue === null && pat === null) return [];
  const latestYear = years[years.length - 1];
  const priorRevenue =
    revenue !== null && prior?.inputs?.revenue_prior ? Number(prior.inputs.revenue_prior) : null;
  const priorPat = block?.metrics?.pat_growth_pct?.inputs?.pat_prior
    ? Number(block.metrics.pat_growth_pct.inputs.pat_prior)
    : null;
  const rows = [];
  if (years.length > 1 && (priorRevenue !== null || priorPat !== null)) {
    rows.push({ fiscalYear: years[years.length - 2], revenue: priorRevenue, pat: priorPat });
  }
  rows.push({ fiscalYear: latestYear, revenue, pat });
  return rows;
}

function subscriptionSeries(block: AnalysisBlock | undefined) {
  const labels: Record<string, string> = {
    qib_subscription_times: "QIB",
    nii_subscription_times: "NII",
    bnii_subscription_times: "NII (bids above 10 lakh)",
    snii_subscription_times: "NII (bids 2 to 10 lakh)",
    retail_subscription_times: "Retail",
    employee_subscription_times: "Employee",
    shareholder_subscription_times: "Shareholder",
    overall_subscription_final_times: "Overall",
  };
  return Object.entries(labels)
    .map(([key, label]) => ({ category: label, times: block?.metrics?.[key]?.value ?? null }))
    .filter((row): row is { category: string; times: number } => row.times !== null);
}

function valuationSeries(block: AnalysisBlock | undefined) {
  const issue = block?.metrics?.post_issue_pe?.value ?? null;
  const peer = block?.metrics?.peer_median_pe?.value ?? null;
  const rows = [];
  if (issue !== null) rows.push({ label: "This issue, post-issue P/E", value: issue });
  if (peer !== null) rows.push({ label: "Peer median P/E", value: peer });
  return rows;
}

function AssumptionList({
  title,
  assumptions,
}: {
  title: string;
  assumptions: Record<string, string> | undefined;
}) {
  const entries = Object.entries(assumptions ?? {});
  if (!entries.length) return null;
  return (
    <Card>
      <h3 className="mb-2 text-sm font-semibold">{title}</h3>
      <dl className="space-y-2 text-sm">
        {entries.map(([key, value]) => (
          <div key={key}>
            <dt className="font-mono text-[11px] text-ink-muted">{key}</dt>
            <dd className="text-ink-secondary">{String(value)}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

function FormulaTrace({ trace }: { trace: any[] | undefined }) {
  if (!trace?.length) return null;
  return (
    <Card>
      <h3 className="mb-2 text-sm font-semibold">Calculation trace</h3>
      <ol className="space-y-2 text-sm">
        {trace.map((step, index) => (
          <li key={`${step.step}-${index}`} className="border-b border-hairline pb-2 last:border-0">
            <div className="font-mono text-xs text-ink">{String(step.step)}</div>
            <div className="font-mono text-xs text-ink-secondary">{String(step.expression)}</div>
            <div className="mt-0.5 text-xs text-ink-muted">
              {Object.entries(step.values ?? {})
                .map(([key, value]) => `${key} = ${formatTraceValue(value)}`)
                .join(" · ")}
            </div>
            <div className="tabular mt-0.5 text-xs">
              = {typeof step.result === "object" ? JSON.stringify(step.result) : String(step.result)}
            </div>
          </li>
        ))}
      </ol>
    </Card>
  );
}

function formatTraceValue(value: unknown): string {
  if (typeof value === "number") {
    const abs = Math.abs(value);
    if (abs >= 1e7) return `${(value / 1e7).toFixed(2)} cr`;
    return value.toLocaleString("en-IN", { maximumFractionDigits: 4 });
  }
  return String(value);
}

function PeerTable({ block }: { block: AnalysisBlock | undefined }) {
  const used = (block?.extras?.peers_used as any[] | undefined) ?? [];
  const excluded = (block?.extras?.peers_excluded as any[] | undefined) ?? [];
  if (!used.length && !excluded.length) {
    return <MissingNote>No comparable companies have been ingested for this issue.</MissingNote>;
  }
  return (
    <div className="space-y-4">
      <Card>
        <h3 className="mb-2 text-sm font-semibold">
          Comparables used ({used.length})
        </h3>
        {used.length ? (
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-hairline text-left text-xs uppercase tracking-wide text-ink-muted">
                <th className="py-2 pr-4 font-medium">Company</th>
                <th className="py-2 pr-4 text-right font-medium">P/E</th>
                <th className="py-2 pr-4 text-right font-medium">P/B</th>
                <th className="py-2 pr-4 text-right font-medium">EV/EBITDA</th>
                <th className="py-2 pr-4 text-right font-medium">Comparability</th>
                <th className="py-2 font-medium">Why it is comparable</th>
              </tr>
            </thead>
            <tbody>
              {used.map((peer) => (
                <tr key={String(peer.name)} className="border-b border-hairline last:border-0">
                  <td className="py-2 pr-4">{String(peer.name)}</td>
                  <td className="tabular py-2 pr-4 text-right">{multiple(peer.pe)}</td>
                  <td className="tabular py-2 pr-4 text-right">{multiple(peer.price_to_book)}</td>
                  <td className="tabular py-2 pr-4 text-right">{multiple(peer.ev_to_ebitda)}</td>
                  <td className="tabular py-2 pr-4 text-right">{num(peer.comparability_score, 2)}</td>
                  <td className="py-2 text-xs text-ink-secondary">
                    {peer.comparability_rationale ?? ABSENT}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <MissingNote>
            No comparable passed the gate, so no peer median was computed and the valuation
            verdict is undetermined.
          </MissingNote>
        )}
      </Card>
      {excluded.length ? (
        <Card>
          <h3 className="mb-2 text-sm font-semibold">Excluded comparables ({excluded.length})</h3>
          <ul className="space-y-1 text-sm text-ink-secondary">
            {excluded.map((peer) => (
              <li key={String(peer.name)}>
                <span className="text-ink">{String(peer.name)}</span>
                {" — "}
                {String(peer.reason)}
              </li>
            ))}
          </ul>
        </Card>
      ) : null}
    </div>
  );
}

function GmpPanel({ block }: { block: AnalysisBlock | undefined }) {
  const series = (block?.extras?.series as any[] | undefined) ?? [];
  if (!series.length) {
    return (
      <MissingNote>
        No grey market premium observations are recorded. The core model does not require
        them, and they carry zero evidence weight.
      </MissingNote>
    );
  }
  return (
    <div className="space-y-4">
      <Card className="border-status-serious/40">
        <p className="text-sm text-ink-secondary">{String(block?.extras?.disclaimer ?? "")}</p>
      </Card>
      <Card>
        <MetricTable
          metrics={block?.metrics ?? {}}
          keys={[
            "gmp_latest_inr",
            "gmp_latest_pct",
            "gmp_mean_pct",
            "gmp_trend_pct_points",
            "gmp_volatility_pct_points",
            "gmp_coefficient_of_variation",
            "gmp_implied_price_inr",
          ]}
        />
      </Card>
      <Card>
        <h3 className="mb-2 text-sm font-semibold">Observation history (unofficial)</h3>
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr className="border-b border-hairline text-left text-xs uppercase tracking-wide text-ink-muted">
              <th className="py-2 pr-4 font-medium">Observed</th>
              <th className="py-2 pr-4 text-right font-medium">Premium</th>
              <th className="py-2 pr-4 text-right font-medium">As % of issue price</th>
              <th className="py-2 font-medium">Source</th>
            </tr>
          </thead>
          <tbody>
            {series.map((row, index) => (
              <tr key={index} className="border-b border-hairline last:border-0">
                <td className="tabular py-2 pr-4">{dateTime(row.observed_at)}</td>
                <td className="tabular py-2 pr-4 text-right">{inr(row.gmp_inr)}</td>
                <td className="tabular py-2 pr-4 text-right">{plainPct(row.gmp_pct)}</td>
                <td className="py-2 text-xs text-ink-secondary">
                  {row.source_name ?? ABSENT}
                  <Badge tone="warning">unofficial</Badge>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

function RiskTable({ block }: { block: AnalysisBlock | undefined }) {
  const items = (block?.extras?.items as any[] | undefined) ?? [];
  if (!items.length) {
    return (
      <MissingNote>
        No risk factors are on file. Offer-document risk disclosures have not been ingested,
        so legal, regulatory and promoter-background risks are unassessed.
      </MissingNote>
    );
  }
  return (
    <Card>
      <table className="w-full border-collapse text-sm">
        <thead>
          <tr className="border-b border-hairline text-left text-xs uppercase tracking-wide text-ink-muted">
            <th className="py-2 pr-4 font-medium">Risk</th>
            <th className="py-2 pr-4 font-medium">Category</th>
            <th className="py-2 pr-4 font-medium">Severity</th>
            <th className="py-2 pr-4 font-medium">Evidence</th>
            <th className="py-2 font-medium">Metric</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item, index) => (
            <tr key={`${item.title}-${index}`} className="border-b border-hairline align-top last:border-0">
              <td className="py-2 pr-4">
                <span className="font-medium">{String(item.title)}</span>
                {item.description ? (
                  <span className="mt-0.5 block text-xs text-ink-secondary">
                    {String(item.description)}
                  </span>
                ) : null}
              </td>
              <td className="py-2 pr-4 text-ink-secondary">{titleise(String(item.category))}</td>
              <td className="py-2 pr-4">
                <Badge
                  tone={
                    item.severity === "high"
                      ? "critical"
                      : item.severity === "medium"
                        ? "warning"
                        : "neutral"
                  }
                >
                  {titleise(String(item.severity))}
                </Badge>
              </td>
              <td className="py-2 pr-4">
                <Badge tone="neutral">
                  {item.evidence_kind === "sourced" ? "Sourced" : "Analytical observation"}
                </Badge>
              </td>
              <td className="tabular py-2 text-xs text-ink-secondary">
                {item.metric_name ? `${item.metric_name} = ${num(item.metric_value, 2)}` : ABSENT}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}
