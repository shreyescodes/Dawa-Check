/**
 * Strictly typed HTTP client for the DawaCheck `/v1` API.
 *
 * Types are generated from `tests/golden/openapi.json` via `make api-client`
 * (`openapi-typescript`) into `./schema.d.ts`. Monetary values stay strings so
 * JavaScript floats never touch rupee amounts.
 */

import type { components, paths } from "./schema";

export type ProblemDetail = components["schemas"]["ProblemDetailSchema"];
export type SearchHit = components["schemas"]["SearchHitSchema"];
export type SearchResponse = components["schemas"]["SearchResponse"];
export type FormulationDetail = components["schemas"]["FormulationDetailResponse"];
export type FormulationProducts = components["schemas"]["FormulationProductsResponse"];
export type ProductSummary = components["schemas"]["ProductSummarySchema"];
export type ProductDetail = components["schemas"]["ProductDetailResponse"];
export type AlternativeItem = components["schemas"]["AlternativeItemSchema"];
export type ProductAlternatives = components["schemas"]["ProductAlternativesResponse"];
export type AnalysisRequest = components["schemas"]["AnalysisRequest"];
export type AnalysisItemRequest = components["schemas"]["AnalysisItemRequest"];
export type AnalysisResponse = components["schemas"]["AnalysisResponse"];
export type FreshnessResponse = components["schemas"]["FreshnessResponse"];
export type StoreItem = components["schemas"]["StoreItemSchema"];
export type StoresNearbyResponse = components["schemas"]["StoresNearbyResponse"];
export type PincodeStoresResponse = components["schemas"]["PincodeStoresResponse"];
export type StoresSearchResponse = components["schemas"]["StoresSearchResponse"];
export type ExtractedMedicine = components["schemas"]["ExtractedMedicineSchema"];
export type PrescriptionCandidate = components["schemas"]["PrescriptionCandidateSchema"];
export type PrescriptionLine = components["schemas"]["PrescriptionLineSchema"];
export type PrescriptionParseResponse = components["schemas"]["PrescriptionParseResponse"];

export type SearchQuery = paths["/v1/search"]["get"]["parameters"]["query"];
export type NearbyStoresQuery = paths["/v1/stores/nearby"]["get"]["parameters"]["query"];
export type PincodeStoresQuery = {
  radius_km?: number;
  limit?: number;
  cursor?: string | null;
};
export type StoreSearchQuery = paths["/v1/stores/search"]["get"]["parameters"]["query"];
export type PaginationQuery = {
  limit?: number;
  cursor?: string | null;
};

export class ApiError extends Error {
  readonly status: number;
  readonly problem: ProblemDetail | null;

  constructor(status: number, problem: ProblemDetail | null) {
    super(problem?.detail ?? problem?.title ?? `API request failed (${status})`);
    this.name = "ApiError";
    this.status = status;
    this.problem = problem;
  }
}

export interface ApiClientOptions {
  baseUrl?: string;
  fetchImpl?: typeof fetch;
}

const DEFAULT_BASE_URL = "http://localhost:8010";

function resolveBaseUrl(override?: string): string {
  const raw = override ?? process.env.API_BASE_URL ?? DEFAULT_BASE_URL;
  return raw.replace(/\/+$/, "");
}

function buildQuery(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

async function requestJson<T>(
  url: string,
  init: RequestInit,
  fetchImpl: typeof fetch,
): Promise<T> {
  const response = await fetchImpl(url, {
    ...init,
    headers: {
      Accept: "application/json, application/problem+json",
      ...init.headers,
    },
  });

  if (!response.ok) {
    let problem: ProblemDetail | null = null;
    try {
      problem = (await response.json()) as ProblemDetail;
    } catch {
      problem = null;
    }
    throw new ApiError(response.status, problem);
  }

  return (await response.json()) as T;
}

export function createApiClient(options: ApiClientOptions = {}) {
  const base = resolveBaseUrl(options.baseUrl);
  const fetchImpl = options.fetchImpl ?? fetch;

  return {
    searchMedicines(query: SearchQuery, init?: RequestInit): Promise<SearchResponse> {
      const qs = buildQuery({
        q: query.q,
        limit: query.limit,
        cursor: query.cursor,
      });
      return requestJson<SearchResponse>(`${base}/v1/search${qs}`, { method: "GET", ...init }, fetchImpl);
    },

    getFormulation(formulationId: number, init?: RequestInit): Promise<FormulationDetail> {
      return requestJson<FormulationDetail>(
        `${base}/v1/formulations/${formulationId}`,
        { method: "GET", ...init },
        fetchImpl,
      );
    },

    getFormulationProducts(
      formulationId: number,
      query: PaginationQuery = {},
      init?: RequestInit,
    ): Promise<FormulationProducts> {
      const qs = buildQuery({ limit: query.limit, cursor: query.cursor });
      return requestJson<FormulationProducts>(
        `${base}/v1/formulations/${formulationId}/products${qs}`,
        { method: "GET", ...init },
        fetchImpl,
      );
    },

    getProduct(productId: number, init?: RequestInit): Promise<ProductDetail> {
      return requestJson<ProductDetail>(
        `${base}/v1/products/${productId}`,
        { method: "GET", ...init },
        fetchImpl,
      );
    },

    getProductAlternatives(
      productId: number,
      query: PaginationQuery = {},
      init?: RequestInit,
    ): Promise<ProductAlternatives> {
      const qs = buildQuery({ limit: query.limit, cursor: query.cursor });
      return requestJson<ProductAlternatives>(
        `${base}/v1/products/${productId}/alternatives${qs}`,
        { method: "GET", ...init },
        fetchImpl,
      );
    },

    analyseMedicines(body: AnalysisRequest, init?: RequestInit): Promise<AnalysisResponse> {
      return requestJson<AnalysisResponse>(
        `${base}/v1/analysis`,
        {
          method: "POST",
          ...init,
          headers: {
            "Content-Type": "application/json",
            ...init?.headers,
          },
          body: JSON.stringify(body),
        },
        fetchImpl,
      );
    },

    getFreshness(init?: RequestInit): Promise<FreshnessResponse> {
      return requestJson<FreshnessResponse>(
        `${base}/v1/meta/freshness`,
        { method: "GET", ...init },
        fetchImpl,
      );
    },

    findNearbyStores(
      query: NearbyStoresQuery,
      init?: RequestInit,
    ): Promise<StoresNearbyResponse> {
      const qs = buildQuery({
        lat: query.lat,
        lng: query.lng,
        radius_km: query.radius_km,
        limit: query.limit,
        cursor: query.cursor,
      });
      return requestJson<StoresNearbyResponse>(
        `${base}/v1/stores/nearby${qs}`,
        { method: "GET", ...init },
        fetchImpl,
      );
    },

    findStoresByPincode(
      pin: string,
      query: PincodeStoresQuery = {},
      init?: RequestInit,
    ): Promise<PincodeStoresResponse> {
      const qs = buildQuery({
        radius_km: query.radius_km,
        limit: query.limit,
        cursor: query.cursor,
      });
      return requestJson<PincodeStoresResponse>(
        `${base}/v1/stores/by-pincode/${encodeURIComponent(pin)}${qs}`,
        { method: "GET", ...init },
        fetchImpl,
      );
    },

    searchStores(query: StoreSearchQuery, init?: RequestInit): Promise<StoresSearchResponse> {
      const qs = buildQuery({
        q: query.q,
        limit: query.limit,
        cursor: query.cursor,
      });
      return requestJson<StoresSearchResponse>(
        `${base}/v1/stores/search${qs}`,
        { method: "GET", ...init },
        fetchImpl,
      );
    },

    parsePrescription(
      image: Blob,
      turnstileToken: string,
      init?: RequestInit,
    ): Promise<PrescriptionParseResponse> {
      const form = new FormData();
      form.append("image", image, "prescription.jpg");
      form.append("turnstile_token", turnstileToken);
      return requestJson<PrescriptionParseResponse>(
        `${base}/v1/prescriptions/parse`,
        {
          method: "POST",
          ...init,
          body: form,
        },
        fetchImpl,
      );
    },
  };
}
