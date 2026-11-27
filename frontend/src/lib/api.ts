import type {
  AnalysisBundle,
  CapabilityCoverage,
  Calibration,
  Dashboard,
  IpoDetail,
  IpoListResponse,
  LearningSummary,
  ModelVersionRow,
  PredictedVsActualPoint,
  PredictionDetail,
  PredictionResponse,
  ScoringResult,
  SourceRow,
  SourcesResponse,
  TrainingRunRow,
  TrendPoint,
} from "@/lib/types";

const API_BASE =
  process.env.INTERNAL_API_BASE ??
  process.env.NEXT_PUBLIC_API_BASE ??
  "http://localhost:8000/api/v1";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly detail?: unknown,
  ) {
    super(message);
  }
}

/** The backend is the only source of numbers; a failure surfaces, never a stand-in value. */
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE}${path}`;
  let response: Response;
  try {
    response = await fetch(url, { cache: "no-store", ...init });
  } catch (cause) {
    throw new ApiError(
      `Cannot reach the analysis API at ${API_BASE}. Start the backend, or set NEXT_PUBLIC_API_BASE.`,
      0,
      cause,
    );
  }
  const text = await response.text();
  const body = text ? safeJson(text) : null;
  if (!response.ok) {
    const message =
      (body && typeof body === "object" && "message" in body
        ? String((body as Record<string, unknown>).message)
        : null) ?? `Request to ${path} failed with HTTP ${response.status}`;
    throw new ApiError(message, response.status, body);
  }
  return body as T;
}

function safeJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return { message: text.slice(0, 400) };
  }
}

export type ApiResult<T> = { ok: true; data: T } | { ok: false; error: string; status: number };

/** Wraps a call so a page can render a stated failure instead of crashing. */
export async function attempt<T>(promise: Promise<T>): Promise<ApiResult<T>> {
  try {
    return { ok: true, data: await promise };
  } catch (error) {
    if (error instanceof ApiError) {
      return { ok: false, error: error.message, status: error.status };
    }
    return { ok: false, error: String(error), status: 0 };
  }
}

export const api = {
  dashboard: (target?: string) =>
    request<Dashboard>(`/dashboard${target ? `?target=${target}` : ""}`),
  upcoming: () => request<Record<string, unknown>[]>("/dashboard/upcoming"),

  listIpos: (params: Record<string, string | undefined>) => {
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value) search.set(key, value);
    }
    const query = search.toString();
    return request<IpoListResponse>(`/ipos${query ? `?${query}` : ""}`);
  },
  sectors: () => request<string[]>("/ipos/sectors"),
  ipo: (slug: string) => request<IpoDetail>(`/ipos/${slug}`),
  analysis: (slug: string) =>
    request<{
      ipo: { id: number; slug: string; company_name: string };
      as_of: string;
      effective_price: number | null;
      analysis: AnalysisBundle;
      scoring: ScoringResult;
    }>(`/ipos/${slug}/analysis`),
  ipoSources: (slug: string) => request<SourceRow[]>(`/ipos/${slug}/sources`),
  gmp: (slug: string) => request<Record<string, any>>(`/ipos/${slug}/gmp`),

  latestPrediction: (slug: string, target: string) =>
    request<PredictionDetail>(`/predictions/${slug}/latest?target=${target}`),
  predictionHistory: (slug: string) => request<PredictionDetail[]>(`/predictions/${slug}`),
  createPrediction: (slug: string, target: string) =>
    request<PredictionResponse>(`/predictions/${slug}?include_analysis=true`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target }),
    }),
  explain: (id: number) => request<Record<string, any>>(`/predictions/by-id/${id}/explain`),

  calibration: (target: string) => request<Calibration>(`/models/calibration?target=${target}`),
  factors: () => request<Record<string, any>>("/models/factors"),
  modelVersions: () => request<ModelVersionRow[]>("/models"),
  trainingRuns: () => request<TrainingRunRow[]>("/models/runs"),
  dataset: () => request<Record<string, any>>("/models/dataset"),
  backtest: (target: string) => request<Record<string, any>>(`/models/backtest?target=${target}`),
  gmpContribution: (target: string) =>
    request<Record<string, any>>(`/models/gmp-contribution?target=${target}`),

  learningSummary: (target: string) => request<LearningSummary>(`/learning/summary?target=${target}`),
  predictedVsActual: (target: string) =>
    request<PredictedVsActualPoint[]>(`/learning/predicted-vs-actual?target=${target}`),
  trend: (target: string) => request<TrendPoint[]>(`/learning/trend?target=${target}`),
  pendingVerification: () => request<Record<string, any>[]>("/learning/pending-verification"),

  sources: () => request<SourcesResponse>("/sources"),
  coverage: () => request<CapabilityCoverage>("/sources/coverage"),
  collectionLogs: () => request<Record<string, any>[]>("/sources/logs?limit=40"),
  config: () => request<Record<string, any>>("/admin/config"),
};

export const DEFAULT_TARGET = "listing_open_gain_pct";
