import type {
  ApiErrorDetail,
  ApiErrorEnvelope,
  AuthTokensOut,
  RefreshResponse,
} from '@/api/types';

const REFRESH_STORAGE_KEY = 'fitmirror_refresh_session_v1';

export const API_BASE_URL: string = (
  import.meta.env.VITE_API_BASE_URL as string | undefined
)?.replace(/\/+$/, '') || '';

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly retryable: boolean;
  readonly details: ApiErrorDetail[];
  readonly retryAfterSeconds: number | null;

  constructor(params: {
    status: number;
    code: string;
    message: string;
    retryable?: boolean;
    details?: ApiErrorDetail[];
    retryAfterSeconds?: number | null;
  }) {
    super(params.message);
    this.name = 'ApiError';
    this.status = params.status;
    this.code = params.code;
    this.retryable = Boolean(params.retryable);
    this.details = params.details ?? [];
    this.retryAfterSeconds = params.retryAfterSeconds ?? null;
  }
}

let inMemoryAccessToken: string | null = null;
let inMemoryRefreshToken: string | null = null;
let singleFlightRefreshPromise: Promise<string | null> | null = null;
const sessionExpiredListeners = new Set<() => void>();

function loadStoredRefreshToken(): string | null {
  try {
    if (typeof window === 'undefined' || !window.sessionStorage) return null;
    return window.sessionStorage.getItem(REFRESH_STORAGE_KEY);
  } catch {
    return null;
  }
}

function persistRefreshToken(token: string | null): void {
  try {
    if (typeof window === 'undefined' || !window.sessionStorage) return;
    if (token) {
      window.sessionStorage.setItem(REFRESH_STORAGE_KEY, token);
    } else {
      window.sessionStorage.removeItem(REFRESH_STORAGE_KEY);
    }
  } catch {
    // Ignore storage restriction errors safely
  }
}

export function setAuthTokens(tokens: AuthTokensOut): void {
  inMemoryAccessToken = tokens.access_token;
  inMemoryRefreshToken = tokens.refresh_token;
  persistRefreshToken(tokens.refresh_token);
}

export function clearAuthTokens(): void {
  inMemoryAccessToken = null;
  inMemoryRefreshToken = null;
  persistRefreshToken(null);
}

export function getAccessToken(): string | null {
  return inMemoryAccessToken;
}

export function getRefreshToken(): string | null {
  if (!inMemoryRefreshToken) {
    inMemoryRefreshToken = loadStoredRefreshToken();
  }
  return inMemoryRefreshToken;
}

export function hasStoredSession(): boolean {
  return Boolean(inMemoryAccessToken || getRefreshToken());
}

export function onSessionExpired(listener: () => void): () => void {
  sessionExpiredListeners.add(listener);
  return () => {
    sessionExpiredListeners.delete(listener);
  };
}

function notifySessionExpired(): void {
  clearAuthTokens();
  for (const listener of sessionExpiredListeners) {
    try {
      listener();
    } catch {
      // Listener errors should never break auth cleanup
    }
  }
}

async function parseErrorResponse(res: Response): Promise<ApiError> {
  const retryHeader = res.headers.get('Retry-After');
  const parsedRetry = retryHeader ? Number.parseInt(retryHeader, 10) : Number.NaN;
  const retryAfterSeconds = Number.isFinite(parsedRetry) ? parsedRetry : null;

  try {
    const body = (await res.json()) as Partial<ApiErrorEnvelope> & {
      detail?: unknown;
    };
    if (body?.error && typeof body.error.code === 'string') {
      return new ApiError({
        status: res.status,
        code: body.error.code,
        message: body.error.message || `Request failed (${res.status}).`,
        retryable: body.error.retryable,
        details: body.error.details,
        retryAfterSeconds,
      });
    }
    if (typeof body?.detail === 'string') {
      return new ApiError({
        status: res.status,
        code: 'HTTP_ERROR',
        message: body.detail,
        retryAfterSeconds,
      });
    }
  } catch {
    // Fallback to HTTP status text when response body is non-JSON
  }

  return new ApiError({
    status: res.status,
    code: res.status === 503 ? 'SERVICE_UNAVAILABLE' : 'HTTP_ERROR',
    message: res.statusText || `Request failed with status ${res.status}.`,
    retryable: res.status === 429 || res.status >= 500,
    retryAfterSeconds,
  });
}

/**
 * Single-flight refresh rotation guarantee: concurrent 401/restore callers await
 * the exact same in-flight `/auth/refresh` promise so a single-use refresh token is
 * never submitted twice concurrently (preventing false replay revocation).
 */
export async function refreshAccessTokenSingleFlight(): Promise<string | null> {
  if (singleFlightRefreshPromise) {
    return singleFlightRefreshPromise;
  }

  const refreshToken = getRefreshToken();
  if (!refreshToken) {
    return null;
  }

  singleFlightRefreshPromise = (async () => {
    try {
      const res = await fetch(`${API_BASE_URL}/api/v1/auth/refresh`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });

      if (!res.ok) {
        if (res.status === 401 || res.status === 403 || res.status === 422) {
          notifySessionExpired();
        }
        return null;
      }

      const data = (await res.json()) as RefreshResponse;
      setAuthTokens(data.tokens);
      return data.tokens.access_token;
    } catch {
      return null;
    } finally {
      singleFlightRefreshPromise = null;
    }
  })();

  return singleFlightRefreshPromise;
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE';
  body?: unknown;
  headers?: Record<string, string>;
  auth?: boolean;
  retryOnAuthFailure?: boolean;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const {
    method = 'GET',
    body,
    headers = {},
    auth = true,
    retryOnAuthFailure = true,
  } = options;

  let accessToken = inMemoryAccessToken;
  if (auth && !accessToken && getRefreshToken()) {
    accessToken = await refreshAccessTokenSingleFlight();
  }

  const buildHeaders = (token: string | null): Record<string, string> => {
    const merged: Record<string, string> = { ...headers };
    if (body !== undefined && !merged['Content-Type']) {
      merged['Content-Type'] = 'application/json';
    }
    if (auth && token) {
      merged.Authorization = `Bearer ${token}`;
    }
    return merged;
  };

  const url = `${API_BASE_URL}${path}`;
  let res: Response;
  try {
    res = await fetch(url, {
      method,
      headers: buildHeaders(accessToken),
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError({
      status: 0,
      code: 'NETWORK_ERROR',
      message: 'Unable to reach FitMirror API server. Verify backend availability.',
      retryable: true,
    });
  }

    if (auth && res.status === 401 && retryOnAuthFailure && getRefreshToken()) {
      const rotatedToken = await refreshAccessTokenSingleFlight();
      if (rotatedToken) {
        try {
          res = await fetch(url, {
            method,
            headers: buildHeaders(rotatedToken),
            body: body !== undefined ? JSON.stringify(body) : undefined,
          });
        } catch {
          throw new ApiError({
            status: 0,
            code: 'NETWORK_ERROR',
            message: 'Network error while retrying authenticated request.',
            retryable: true,
          });
        }
      } else if (!hasStoredSession()) {
        // Refresh already notified session expiration and cleared tokens cleanly.
        throw await parseErrorResponse(res);
      }
    }

  if (!res.ok) {
    const err = await parseErrorResponse(res);
    if (auth && res.status === 401) {
      notifySessionExpired();
    }
    throw err;
  }

  if (res.status === 204) {
    return undefined as T;
  }

  return (await res.json()) as T;
}

export function __resetClientAuthForTests(): void {
  inMemoryAccessToken = null;
  inMemoryRefreshToken = null;
  singleFlightRefreshPromise = null;
  sessionExpiredListeners.clear();
  persistRefreshToken(null);
}
