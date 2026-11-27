# Data sources, their legal position, and their limits

This platform does not assume an API exists. Every adapter declares what it provides,
whether it is configured, and the terms that govern it. `GET /api/v1/sources` returns the
same information at runtime, and `GET /api/v1/sources/coverage` says which capabilities
currently have no working adapter.

## Summary

| Source | Status | Trust tier | How data gets in |
|---|---|---|---|
| Manual entry | always available | 0.60 | `POST /ingest/ipo` with a source block |
| CSV import | always available | 0.60 | `POST /ingest/csv` |
| RHP / DRHP PDF | always available | 0.95 / 0.80 | extract, review, confirm |
| Platform-derived | always available | 0.50 | computed from verified outcomes |
| NSE / BSE | **no usable API** | 1.00 if transcribed | manual entry from the official page |
| SEBI filings | no structured feed | 1.00 | document extraction |
| Exchange feed (licensed) | ships disabled | 0.80 | configure a redistributor |
| Market data (licensed) | ships disabled | 0.80 | configure a provider |
| Grey market premium | ships disabled | 0.25 | optional aggregator |

Trust tier drives the quality score on each provenance row. It is not a measure of whether
a figure is correct, only of how authoritative its source is.

---

## Why there is no exchange scraper

**NSE and BSE publish IPO master data, bid details and listing-day prices on their
websites, for human readers.** Neither offers a free public API for that information, and
both prohibit automated retrieval in their terms of use. NSE additionally rejects
non-browser clients.

So this platform does not fetch from them. There is no scraper to disable, no header
spoofing, and no cookie-priming step. The `exchange_feed` adapter is wired to a *licensed
redistributor* instead and ships with no endpoint configured.

That leaves three honest routes to exchange-grade data:

1. **Transcribe it.** Open the official page and `POST /ingest/ipo` with
   `source_type: exchange_nse` and the page URL. The value then carries a trust tier of
   1.00 and may be marked `verified`.
2. **License a feed.** Set `EXCHANGE_BASE_URL` and `EXCHANGE_API_KEY` to a provider you
   are entitled to use. Values arrive as `licensed_provider` (0.80), not as
   `exchange_nse`, because a redistributor is not the primary record.
3. **Bulk-load history.** `POST /ingest/csv` for the historical dataset the learning loop
   needs.

Listing outcomes have a further gate: `verified: true` is accepted **only** for
`exchange_nse` or `exchange_bse`. A provider-sourced result is stored unverified, shown for
reference, and excluded from training and from accuracy until an official record confirms
it. This is what stops the learning loop from training on a redistributor's error.

---

## Offer documents

SEBI filings and red herring prospectuses are PDFs. Their financial statements have no
stable table structure: column order varies, units differ per section
(`in lakhs`, `in crores`), and some pages are scanned images.

The `rhp_document` adapter therefore **never writes a figure on its own**:

1. `POST /ingest/document/extract` with the PDF. It scores pages for financial-statement
   keywords, reads the dense pages with PyMuPDF (falling back to pdfplumber where a page
   comes back empty), matches line labels against a keyword table, detects the reporting
   unit and the fiscal-year headers, and returns **candidates**, each with its page number,
   the raw line it came from, the detected unit and a heuristic confidence.
2. You review them.
3. `POST /ingest/document/confirm` with the subset you accept. Only those are persisted,
   and the provenance note records the pages they came from.

Warnings are explicit. If no reporting unit was found, the report says values are being
treated as absolute rupees and that this is likely wrong for an offer document. If no
fiscal-year header was detected, candidates carry no year and must be assigned one at
confirmation. A DRHP is recorded at a lower trust tier than a final RHP because its
figures can still change.

**OCR is not wired in.** A scanned prospectus will yield few or no candidates. That is
reported as empty extraction, never as zero values.

---

## Market data

Index levels, sector indices and India VIX are licensed data. The `market_data_feed`
adapter needs `MARKET_DATA_BASE_URL` and `MARKET_DATA_API_KEY`, and ships disabled.

One market input needs no feed at all. **The recent-IPO listing-gain regime** — the
average opening gain of mainboard issues that listed shortly before a date — is computed
from this platform's own verified outcomes in `sources/derived.py`, strictly before the
as-of date, so it can be used as a feature without leaking anything about the issue being
predicted. It is recorded with `source_type: derived` and a note naming the sample size
and window.

When no market snapshot exists at or before the analysis timestamp, the market block
reports `market_data` as missing and the regime as `unknown`. It is **not** treated as
neutral, because "we do not know the backdrop" and "the backdrop is average" are different
claims.

---

## Grey market premium

GMP is an unregulated over-the-counter quote with no authoritative source, no settlement
and no audit trail. It is handled accordingly:

- Stored in its own table with `is_unofficial` fixed to `true`.
- Written with `source_type: unofficial_gmp` (trust tier 0.25) and
  `verification_status: unverified`.
- **Zero evidence weight.** Unofficial data cannot raise the platform's confidence, so GMP
  never improves evidence completeness.
- Excluded from the core feature set. It enters only through a separately fitted
  two-variable calibration, and is applied to a prediction **only while that variant beats
  the score-only baseline on out-of-sample error**. `GET /models/gmp-contribution` reports
  the comparison, and every prediction states whether the overlay was applied and why not
  when it was not.
- Never presented as a predicted listing price. The `gmp_implied_price_inr` metric carries
  a note saying it is unofficial sentiment arithmetic.

Before enabling `GMP_BASE_URL`, check the aggregator's terms. The adapter is off by
default.

---

## Provider response contract

A configured provider must return the shapes below. The adapter does no provider-specific
parsing, so swapping providers is a configuration change and nothing downstream is
touched. If a response does not match, the adapter raises `source_unavailable` with the
contract reference — it never guesses at a mapping.

### `GET {EXCHANGE_BASE_URL}/ipos?segment=mainboard`

```json
{
  "ipos": [
    {
      "company_name": "Example Issuer Limited",
      "symbol": "EXAMPLE",
      "isin": "INE000A01000",
      "sector": "Information Technology",
      "exchange": "NSE+BSE",
      "status": "open",
      "open_date": "2026-07-01",
      "close_date": "2026-07-03",
      "allotment_date": "2026-07-05",
      "listing_date": "2026-07-09",
      "price_band_lower": 456,
      "price_band_upper": 480,
      "issue_price": 480,
      "face_value": 10,
      "lot_size": 31,
      "reported_unit": "crore",
      "total_issue_size_inr": 1200,
      "fresh_issue_inr": 800,
      "ofs_inr": 400,
      "anchor_portion_inr": 360,
      "shares_outstanding_post_issue": 120000000,
      "promoter_holding_pre_pct": 78.4,
      "promoter_holding_post_pct": 61.2,
      "lead_managers": ["Example Capital"],
      "registrar": "Example Registrar Services",
      "objects_of_issue": ["Capital expenditure", "Repayment of borrowings"],
      "rhp_url": "https://…"
    }
  ]
}
```

Any child collection accepted by `POST /ingest/ipo` may be embedded in the same object:
`financials`, `subscriptions`, `peers`, `market_data`, `gmp_observations`, `risk_factors`.

`reported_unit` is honoured per object and per financial row, and money fields are
converted to absolute rupees on write.

### `GET {EXCHANGE_BASE_URL}/ipos/{slug}/subscription`

```json
{
  "subscriptions": [
    { "category": "qib", "observed_at": "2026-07-03T17:00:00Z", "day_index": 3,
      "is_final": true, "subscription_times": 42.6,
      "shares_offered": 10000000, "shares_bid_for": 426000000,
      "bid_amount_inr": 204480000000 }
  ]
}
```

Categories: `qib`, `nii`, `bnii`, `snii`, `retail`, `employee`, `shareholder`, `overall`.
`subscription_times` is derived from the share counts when omitted.

### `GET {EXCHANGE_BASE_URL}/ipos/{slug}/listing`

```json
{
  "listing_quotes": [
    { "exchange": "NSE", "listing_date": "2026-07-09", "open_price": 612,
      "day_high": 640, "day_low": 601, "close_price": 598,
      "volume": 18450000, "turnover_inr": 11200000000 }
  ]
}
```

Recorded **unverified**, with a note that it stays excluded from training until an official
exchange record confirms it.

### `GET {MARKET_DATA_BASE_URL}/market/snapshot`

```json
{
  "market_data": [
    { "as_of_date": "2026-07-03", "nifty50_close": 23140.5,
      "nifty50_return_1m_pct": 2.1, "nifty50_return_3m_pct": 5.4,
      "sensex_close": 76210.2, "sensex_return_1m_pct": 1.9,
      "sector_index_name": "Nifty IT", "sector_index_close": 38120.0,
      "sector_index_return_1m_pct": 3.2, "india_vix": 13.4,
      "nifty_drawdown_from_52w_high_pct": -1.8,
      "realized_volatility_20d_pct": 11.2 }
  ]
}
```

### `GET {GMP_BASE_URL}/gmp/{slug}`

```json
{
  "gmp_observations": [
    { "observed_at": "2026-07-03T20:00:00Z", "gmp_inr": 58,
      "kostak_inr": 900, "subject_to_sauda_inr": 1400,
      "source_name": "aggregator name", "source_url": "https://…" }
  ]
}
```

### Authentication and transport

`EXCHANGE_API_KEY` is sent in the header named by `EXCHANGE_API_KEY_HEADER`
(default `Authorization`). Redirects are not followed, the timeout is
`HTTP_TIMEOUT_SECONDS`, and a non-200 status raises `source_unavailable` with the status
and a truncated body in `detail`.

`ALLOW_NETWORK_ADAPTERS` must be `true` or every network adapter refuses to run, whatever
else is configured. `POST /sources/{adapter}/probe` reports whether a configured endpoint
actually answers — it states the failure rather than inferring success.

---

## Credentials

| Variable | Needed for | Notes |
|---|---|---|
| `ALLOW_NETWORK_ADAPTERS` | any network adapter | master switch, default `false` |
| `EXCHANGE_BASE_URL`, `EXCHANGE_API_KEY` | IPO master data, bids, listing quotes | from a licensed redistributor |
| `EXCHANGE_API_KEY_HEADER` | header name for the key | default `Authorization` |
| `MARKET_DATA_BASE_URL`, `MARKET_DATA_API_KEY` | index levels, volatility | licensed |
| `GMP_BASE_URL`, `GMP_API_KEY` | grey market premium | optional, unofficial |
| `HTTP_USER_AGENT` | outbound identification | keep it generic; do not put personal contact details here |

No secret is ever returned by the API. `GET /admin/config` reports only
`*_api_key_configured: true|false`, and nothing secret is exposed to the frontend — a
`NEXT_PUBLIC_` variable is visible in the browser, so only the API base URL lives there.

---

## Failure handling

An adapter that cannot retrieve data **raises**. It does not return a default, a stale
value, or a zero.

Every invocation writes a `data_collection_logs` row. On success the row is committed with
the caller's transaction. On failure the partial work is rolled back and a failure row is
committed on its own, so a failed fetch leaves a durable trace and never a half-ingested
record. `GET /sources/logs` shows both, and the Data sources page in the UI renders them.

Scheduled jobs report `skipped` with a reason when no configured adapter provides the
capability they need, naming the adapters that declare it and what to do instead.
