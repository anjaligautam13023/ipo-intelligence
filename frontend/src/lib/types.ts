export type Metric = {
  key: string;
  label: string;
  value: number | null;
  unit: string;
  formula: string | null;
  inputs: Record<string, unknown>;
  available: boolean;
  note: string | null;
  source_refs: number[];
};

export type Finding = {
  key: string;
  title: string;
  detail: string;
  direction: "supporting" | "opposing" | "neutral";
  severity: string;
  metric_key: string | null;
  metric_value: number | null;
  evidence_kind: string;
  source_refs: number[];
};

export type AnalysisBlock = {
  name: string;
  metrics: Record<string, Metric>;
  findings: Finding[];
  missing: string[];
  completeness: number;
  extras: Record<string, any>;
};

export type EvidenceItem = {
  key: string;
  label: string;
  weight: number;
  available: boolean;
  critical: boolean;
  block: string | null;
  metric: string | null;
  note?: string;
};

export type AnalysisBundle = {
  ipo_id: number;
  as_of: string;
  blocks: Record<string, AnalysisBlock>;
  evidence_completeness: number;
  evidence_detail: EvidenceItem[];
  missing_critical: string[];
  missing_all: string[];
  supporting_factors: Finding[];
  opposing_factors: Finding[];
};

export type SignalResult = {
  key: string;
  label: string;
  source_metric: string;
  raw_value: number | null;
  score: number | null;
  weight_within_factor: number;
  mapping: string;
  rationale: string;
  available: boolean;
};

export type FactorResult = {
  key: string;
  label: string;
  description: string;
  configured_weight: number;
  effective_weight: number;
  score: number | null;
  weighted_contribution: number | null;
  coverage: number;
  missing_signals: string[];
  available: boolean;
  signals: SignalResult[];
};

export type ScoringResult = {
  weight_set: string;
  overall_score: number | null;
  confidence_multiplier: number;
  covered_weight: number;
  total_weight: number;
  factors: FactorResult[];
  notes: string[];
};

export type IpoSummary = {
  id: number;
  slug: string;
  company_name: string;
  symbol: string | null;
  sector: string | null;
  exchange: string;
  status: string;
  open_date: string | null;
  close_date: string | null;
  listing_date: string | null;
  price_band_lower: string | null;
  price_band_upper: string | null;
  issue_price: string | null;
  lot_size: number | null;
  total_issue_size_inr: string | null;
};

export type PredictionTeaser = {
  target: string;
  is_numeric: boolean;
  base_gain_pct: number | null;
  bearish_gain_pct: number | null;
  bullish_gain_pct: number | null;
  interval_lower_gain_pct: number | null;
  interval_upper_gain_pct: number | null;
  evidence_completeness: number | null;
  refusal_reason: string | null;
  model_version: string | null;
  prediction_timestamp: string | null;
};

export type ActualResult = {
  exchange: string;
  listing_date: string | null;
  listing_open_price: string | null;
  listing_close_price: string | null;
  actual_open_gain_pct: number | null;
  actual_close_gain_pct: number | null;
  is_verified: boolean;
  verified_at: string | null;
};

export type IpoDetail = IpoSummary & {
  isin: string | null;
  industry: string | null;
  allotment_date: string | null;
  face_value: string | null;
  fresh_issue_inr: string | null;
  ofs_inr: string | null;
  anchor_portion_inr: string | null;
  total_shares_offered: number | null;
  shares_outstanding_post_issue: number | null;
  pre_issue_market_cap_inr: string | null;
  post_issue_market_cap_inr: string | null;
  promoter_holding_pre_pct: number | null;
  promoter_holding_post_pct: number | null;
  lead_managers: string[] | null;
  registrar: string | null;
  objects_of_issue: string[] | null;
  rhp_url: string | null;
  drhp_url: string | null;
  notes: string | null;
  is_mainboard: boolean;
  predictions: PredictionTeaser[];
  actual_results: ActualResult[];
  source_count: number;
};

export type IpoListResponse = {
  total: number;
  limit: number;
  offset: number;
  items: IpoSummary[];
  status_counts: Record<string, number>;
};

export type SourceRow = {
  id: number;
  field_path: string;
  entity_table: string | null;
  value_text: string | null;
  value_numeric: number | null;
  source_type: string;
  source_name: string | null;
  source_url: string | null;
  document_page: number | null;
  retrieved_at: string | null;
  published_at: string | null;
  verification_status: string;
  confidence: number;
  is_official: boolean;
  notes: string | null;
};

export type Calibration = {
  target: string;
  available: boolean;
  mode: string;
  n_observations: number;
  intercept: number | null;
  slope: number | null;
  r_squared: number | null;
  historical_mean: number | null;
  historical_sd: number | null;
  residual_quantiles: Record<string, number>;
  interval_coverage: number;
  train_start: string | null;
  train_end: string | null;
  unavailable_reason: string | null;
  notes: string[];
  min_observations_required: number;
  model_label: string | null;
};

export type Scenario = {
  name: string;
  gain_pct: number;
  listing_price: string;
  gain_per_share_inr: string;
  gross_profit_per_lot_inr: string | null;
  net_profit_per_lot_inr: string | null;
  basis: string;
  assumptions: string[];
  evidence_quality: number;
  charge_breakdown: Record<string, any> | null;
};

export type PredictionDetail = {
  id: number;
  ipo_id: number;
  target: string;
  prediction_timestamp: string;
  is_numeric: boolean;
  refusal_reason: string | null;
  issue_price_used: string | null;
  lot_size_used: number | null;
  base_listing_price: string | null;
  base_gain_pct: number | null;
  bearish_listing_price: string | null;
  bearish_gain_pct: number | null;
  bullish_listing_price: string | null;
  bullish_gain_pct: number | null;
  interval_lower_gain_pct: number | null;
  interval_upper_gain_pct: number | null;
  interval_nominal_coverage: number | null;
  interval_method: string | null;
  interval_calibration_n: number | null;
  gain_per_share_inr: string | null;
  gross_profit_per_lot_inr: string | null;
  net_profit_per_lot_inr: string | null;
  overall_score: number | null;
  evidence_completeness: number | null;
  gmp_used: boolean;
  gmp_contribution_pct_points: number | null;
  model_version: string | null;
  model_kind: string | null;
  factor_breakdown: FactorResult[] | null;
  formula_trace: Record<string, any>[] | null;
  supporting_factors: Finding[] | null;
  opposing_factors: Finding[] | null;
  missing_information: string[] | null;
  assumptions: Record<string, any> | null;
  charge_assumptions: Record<string, any> | null;
};

export type PredictionResponse = {
  produced: boolean;
  message: string | null;
  refusal_reason: string | null;
  prediction: PredictionDetail | null;
  computation: Record<string, any> | null;
  evidence_completeness: number;
  missing_critical: string[];
  calibration: Calibration;
  analysis: AnalysisBundle | null;
};

export type Dashboard = {
  as_of: string;
  target: string;
  ipos: {
    tracked_mainboard: number;
    upcoming: number;
    open: number;
    closed: number;
    awaiting_listing: number;
    listed: number;
    recently_listed_90d: number;
    by_status: Record<string, number>;
  };
  predictions: {
    total: number;
    numeric: number;
    refused_for_insufficient_evidence: number;
  };
  learning: {
    verified_listing_outcomes: number;
    training_rows: number;
    evaluated_predictions: number;
    mae: number | null;
    rmse: number | null;
    mean_error: number | null;
    directional_accuracy: number | null;
    interval_coverage: number | null;
    interval_nominal_coverage: number | null;
    note: string | null;
  };
  model: {
    production: string | null;
    production_kind: string | null;
    calibration_available: boolean;
    calibration_observations: number;
    calibration_required: number;
    calibration_blocker: string | null;
    min_training_observations_for_ml: number;
  };
  data: {
    provenance_rows: number;
    min_evidence_completeness_for_prediction: number;
  };
};

export type PredictedVsActualPoint = {
  ipo_id: number;
  slug: string | null;
  company_name: string | null;
  listing_date: string | null;
  predicted_gain_pct: number;
  actual_gain_pct: number;
  error_pct_points: number;
  direction_correct: boolean | null;
  interval_covered: boolean | null;
  scenario_bracketed: boolean | null;
  model: string | null;
  segments: Record<string, string> | null;
};

export type MetricSummary = {
  n_observations: number;
  mae: number | null;
  rmse: number | null;
  mean_error: number | null;
  median_absolute_error: number | null;
  directional_accuracy: number | null;
  scenario_classification_accuracy: number | null;
  interval_coverage: number | null;
  interval_nominal_coverage: number | null;
  r2: number | null;
};

export type LearningSummary = {
  target: string;
  overall: MetricSummary;
  attribution_counts: Record<string, number>;
  segments: Record<string, Record<string, MetricSummary>>;
};

export type TrendPoint = {
  evaluated_at: string;
  model: string | null;
  model_kind: string | null;
  segment_value: string | null;
  n_observations: number;
  mae: number | null;
  rmse: number | null;
  mean_error: number | null;
  directional_accuracy: number | null;
  interval_coverage: number | null;
  interval_nominal_coverage: number | null;
};

export type AdapterDescription = {
  name: string;
  source_type: string;
  capabilities: string[];
  requires_credentials: boolean;
  configured: boolean;
  trust_tier: number;
  terms_note: string;
  documentation_url: string | null;
  configuration_help: string;
};

export type SourcesResponse = {
  adapters: AdapterDescription[];
  trust_tiers: Record<string, number>;
  note: string;
};

export type CapabilityCoverage = Record<
  string,
  {
    configured_adapters: string[];
    declared_adapters: string[];
    available: boolean;
    note: string | null;
  }
>;

export type ModelVersionRow = {
  id: number;
  name: string;
  version: string;
  kind: string;
  target: string;
  stage: string;
  description: string | null;
  factor_weight_set: string | null;
  promoted_at: string | null;
  retired_at: string | null;
  promotion_reason: string | null;
  replaced_version_id: number | null;
};

export type TrainingRunRow = {
  id: number;
  model_version_id: number | null;
  target: string;
  kind: string;
  started_at: string;
  finished_at: string | null;
  status: string;
  n_train: number | null;
  n_validation: number | null;
  n_test: number | null;
  test_mae: number | null;
  baseline_test_mae: number | null;
  scoring_model_test_mae: number | null;
  feature_importance: Record<string, number> | null;
  leakage_checks: Record<string, any> | null;
  dataset_fingerprint: string | null;
};
