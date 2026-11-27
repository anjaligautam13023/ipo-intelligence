import { Badge, Card, ErrorNote, MissingNote, Section } from "@/components/ui";
import { api, attempt } from "@/lib/api";
import { ABSENT, dateTime, num, titleise } from "@/lib/format";

export const dynamic = "force-dynamic";

export default async function SourcesPage() {
  const [sources, coverage, logs, config] = await Promise.all([
    attempt(api.sources()),
    attempt(api.coverage()),
    attempt(api.collectionLogs()),
    attempt(api.config()),
  ]);

  if (!sources.ok) return <ErrorNote error={sources.error} status={sources.status} />;

  return (
    <div className="space-y-8">
      <header className="space-y-2">
        <h1 className="text-xl font-semibold tracking-tight">Data sources and their limits</h1>
        <p className="max-w-3xl text-sm text-ink-secondary">{sources.data.note}</p>
      </header>

      <Section
        title="Adapters"
        subtitle="Each adapter declares what it provides, whether it is configured, and the terms that govern it. An unconfigured adapter raises an error rather than returning a value."
      >
        <div className="space-y-3">
          {sources.data.adapters.map((adapter) => (
            <Card key={adapter.name} className="space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-semibold">{titleise(adapter.name)}</h3>
                <Badge tone={adapter.configured ? "good" : "warning"}>
                  {adapter.configured ? "configured" : "not configured"}
                </Badge>
                <Badge tone="neutral" title="Trust tier of this source type, 0 to 1">
                  {titleise(adapter.source_type)} · trust {num(adapter.trust_tier, 2)}
                </Badge>
                {adapter.requires_credentials ? (
                  <Badge tone="neutral">needs credentials</Badge>
                ) : null}
              </div>
              <p className="text-sm text-ink-secondary">{adapter.terms_note}</p>
              <p className="text-xs text-ink-muted">{adapter.configuration_help}</p>
              <div className="flex flex-wrap gap-1.5">
                {adapter.capabilities.map((capability) => (
                  <span
                    key={capability}
                    className="rounded border border-hairline px-2 py-0.5 text-xs text-ink-secondary"
                  >
                    {titleise(capability)}
                  </span>
                ))}
              </div>
            </Card>
          ))}
        </div>
      </Section>

      <Section
        title="Capability coverage"
        subtitle="What the platform can currently collect automatically, and what must be supplied by hand."
      >
        {coverage.ok ? (
          <Card className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-hairline text-left text-xs uppercase tracking-wide text-ink-muted">
                  <th className="py-2 pr-4 font-medium">Capability</th>
                  <th className="py-2 pr-4 font-medium">Status</th>
                  <th className="py-2 pr-4 font-medium">Configured adapters</th>
                  <th className="py-2 font-medium">If unavailable</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(coverage.data).map(([capability, detail]) => (
                  <tr key={capability} className="border-b border-hairline align-top last:border-0">
                    <td className="py-2 pr-4">{titleise(capability)}</td>
                    <td className="py-2 pr-4">
                      <Badge tone={detail.available ? "good" : "warning"}>
                        {detail.available ? "available" : "unavailable"}
                      </Badge>
                    </td>
                    <td className="py-2 pr-4 text-xs text-ink-secondary">
                      {detail.configured_adapters.length
                        ? detail.configured_adapters.join(", ")
                        : ABSENT}
                    </td>
                    <td className="py-2 text-xs text-ink-secondary">{detail.note ?? ABSENT}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        ) : null}
      </Section>

      <Section
        title="Known limitations"
        subtitle="Stated plainly, because they bound what any figure on this platform can mean."
      >
        <Card>
          <ul className="list-disc space-y-2 pl-5 text-sm text-ink-secondary">
            <li>
              <strong className="text-ink">No exchange API.</strong> NSE and BSE publish IPO
              master data, bid details and listing prices for human readers. Neither offers a
              free public API for them, and their terms of use do not permit automated
              retrieval. This platform therefore does not fetch from them. Configure a
              licensed redistributor, or enter the figures from the official page.
            </li>
            <li>
              <strong className="text-ink">Offer documents are not machine-indexed.</strong>{" "}
              SEBI filings and red herring prospectuses are PDFs with no stable table
              structure. The document adapter extracts candidates with page references and
              refuses to write anything until an operator confirms the selection.
            </li>
            <li>
              <strong className="text-ink">Grey market premium has no authoritative source.</strong>{" "}
              It is an unregulated over-the-counter quote. It is stored as unofficial, carries
              zero evidence weight, and enters a prediction only while a backtest shows it
              lowers out-of-sample error.
            </li>
            <li>
              <strong className="text-ink">Index data is licensed.</strong> Index levels and
              volatility come from a provider the operator must be entitled to use. The
              recent-IPO listing-gain regime, by contrast, is computed from this platform&apos;s
              own verified outcomes and needs no external feed.
            </li>
            <li>
              <strong className="text-ink">Charge and tax rates are assumptions.</strong>{" "}
              Transaction costs and the capital-gains rate used in net-profit figures change
              with budgets and exchange circulars. They are configurable, dated, and shown with
              every prediction.
            </li>
            <li>
              <strong className="text-ink">Accuracy needs history.</strong> Until enough
              verified listing outcomes accumulate, the platform publishes no listing-gain
              number and reports no accuracy. That is the intended behaviour, not a defect.
            </li>
          </ul>
        </Card>
      </Section>

      {config.ok ? (
        <Section title="Operating configuration" subtitle="Non-secret settings that govern what the platform will and will not do.">
          <Card className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <tbody>
                <ConfigRow label="Environment" value={String(config.data.environment)} />
                <ConfigRow
                  label="Minimum evidence completeness for a number"
                  value={`${num(Number(config.data.min_evidence_completeness) * 100, 0)}%`}
                />
                <ConfigRow
                  label="Verified outcomes needed before machine learning"
                  value={num(config.data.min_training_observations, 0)}
                />
                <ConfigRow
                  label="Improvement a model must show to be promoted"
                  value={`${num(config.data.ml_promotion_min_mae_gain, 2)} pp of MAE`}
                />
                <ConfigRow
                  label="Network adapters"
                  value={config.data.allow_network_adapters ? "enabled" : "disabled"}
                />
                <ConfigRow
                  label="Scheduler"
                  value={config.data.enable_scheduler ? "running" : "disabled, jobs run on demand"}
                />
              </tbody>
            </table>
          </Card>
        </Section>
      ) : null}

      <Section
        title="Recent collection attempts"
        subtitle="Failures are recorded here rather than disappearing. A failed fetch never becomes a value."
      >
        {logs.ok && logs.data.length ? (
          <Card className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-hairline text-left text-xs uppercase tracking-wide text-ink-muted">
                  <th className="py-2 pr-4 font-medium">Job</th>
                  <th className="py-2 pr-4 font-medium">Adapter</th>
                  <th className="py-2 pr-4 font-medium">Status</th>
                  <th className="py-2 pr-4 text-right font-medium">Created / Updated / Skipped</th>
                  <th className="py-2 pr-4 font-medium">Started</th>
                  <th className="py-2 font-medium">Message</th>
                </tr>
              </thead>
              <tbody>
                {logs.data.map((log) => (
                  <tr key={String(log.id)} className="border-b border-hairline align-top last:border-0">
                    <td className="py-2 pr-4 font-mono text-xs">{String(log.job_name)}</td>
                    <td className="py-2 pr-4 text-xs text-ink-secondary">
                      {String(log.adapter ?? ABSENT)}
                    </td>
                    <td className="py-2 pr-4">
                      <Badge
                        tone={
                          log.status === "success"
                            ? "good"
                            : log.status === "failed"
                              ? "critical"
                              : "warning"
                        }
                      >
                        {titleise(String(log.status))}
                      </Badge>
                    </td>
                    <td className="tabular py-2 pr-4 text-right text-xs">
                      {String(log.records_created)} / {String(log.records_updated)} /{" "}
                      {String(log.records_skipped)}
                    </td>
                    <td className="py-2 pr-4 text-xs">{dateTime(log.started_at as string)}</td>
                    <td className="py-2 text-xs text-ink-secondary">
                      {log.error_type ? (
                        <span className="font-mono">{String(log.error_type)}: </span>
                      ) : null}
                      {String(log.message ?? "")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        ) : (
          <MissingNote>No collection attempt has been logged yet.</MissingNote>
        )}
      </Section>
    </div>
  );
}

function ConfigRow({ label, value }: { label: string; value: string }) {
  return (
    <tr className="border-b border-hairline last:border-0">
      <th scope="row" className="py-2 pr-4 text-left font-normal text-ink-secondary">
        {label}
      </th>
      <td className="tabular py-2 text-right font-medium">{value}</td>
    </tr>
  );
}
