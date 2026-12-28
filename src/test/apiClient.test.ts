import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  __resetClientAuthForTests,
  ApiError,
  apiRequest,
  getAccessToken,
  getRefreshToken,
  onSessionExpired,
  setAuthTokens,
} from '@/api/client';
import { uploadFileToPresignedS3 } from '@/api/endpoints';

describe('API client single-flight refresh and direct S3 upload', () => {
  afterEach(() => {
    __resetClientAuthForTests();
    vi.restoreAllMocks();
  });

  it('deduplicates concurrent 401 refreshes into a single /auth/refresh request', async () => {
    setAuthTokens({
      access_token: 'expired-jwt',
      refresh_token: 'refresh-token-1',
      token_type: 'bearer',
      expires_in: 900,
    });

    let refreshCalls = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/api/v1/auth/refresh')) {
        refreshCalls += 1;
        await new Promise((resolve) => setTimeout(resolve, 15));
        return new Response(
          JSON.stringify({
            tokens: {
              access_token: 'fresh-jwt-2',
              refresh_token: 'refresh-token-2',
              token_type: 'bearer',
              expires_in: 900,
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      const authHeader = (init?.headers as Record<string, string>)?.Authorization;
      if (authHeader === 'Bearer expired-jwt') {
        return new Response(
          JSON.stringify({ error: { code: 'AUTH_TOKEN_EXPIRED', message: 'Expired' } }),
          { status: 401, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (authHeader === 'Bearer fresh-jwt-2') {
        return new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }

      return new Response('Unauthorized', { status: 401 });
    });
    vi.stubGlobal('fetch', fetchMock);

    const [r1, r2, r3] = await Promise.all([
      apiRequest<{ ok: boolean }>('/api/v1/users/me'),
      apiRequest<{ ok: boolean }>('/api/v1/profiles'),
      apiRequest<{ ok: boolean }>('/api/v1/garments'),
    ]);

    expect(r1.ok).toBe(true);
    expect(r2.ok).toBe(true);
    expect(r3.ok).toBe(true);
    expect(refreshCalls).toBe(1);
    expect(getAccessToken()).toBe('fresh-jwt-2');
    expect(getRefreshToken()).toBe('refresh-token-2');
  });

  it('notifies session expiration cleanly when refresh token is revoked (401)', async () => {
    setAuthTokens({
      access_token: 'expired-jwt',
      refresh_token: 'revoked-refresh',
      token_type: 'bearer',
      expires_in: 900,
    });

    const expiredSpy = vi.fn();
    onSessionExpired(expiredSpy);

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/api/v1/auth/refresh')) {
        return new Response(
          JSON.stringify({ error: { code: 'AUTH_TOKEN_REVOKED', message: 'Revoked' } }),
          { status: 401, headers: { 'Content-Type': 'application/json' } }
        );
      }
      return new Response(
        JSON.stringify({ error: { code: 'AUTH_TOKEN_EXPIRED', message: 'Expired' } }),
        { status: 401, headers: { 'Content-Type': 'application/json' } }
      );
    });
    vi.stubGlobal('fetch', fetchMock);

    await expect(apiRequest('/api/v1/users/me')).rejects.toBeInstanceOf(ApiError);
    expect(expiredSpy).toHaveBeenCalledTimes(1);
    expect(getAccessToken()).toBeNull();
    expect(getRefreshToken()).toBeNull();
  });

  it('uploads directly to presigned S3 URL without setting forbidden Content-Length header', async () => {
    const fetchMock = vi.fn(
      async (_input: RequestInfo | URL, _init?: RequestInit) => new Response(null, { status: 200 })
    );
    vi.stubGlobal('fetch', fetchMock);

    const blob = new Blob(['test-jpeg-bytes'], { type: 'image/jpeg' });
    await uploadFileToPresignedS3(
      'https://s3.local/staging/test',
      {
        'Content-Type': 'image/jpeg',
        'Content-Length': '15',
        'x-amz-checksum-sha256': 'abc==',
      },
      blob
    );

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [, init] = fetchMock.mock.calls[0];
    const sentHeaders = (init?.headers ?? {}) as Record<string, string>;
    expect(sentHeaders['Content-Type']).toBe('image/jpeg');
    expect(sentHeaders['x-amz-checksum-sha256']).toBe('abc==');
    expect(sentHeaders['Content-Length']).toBeUndefined();
    expect(sentHeaders['content-length']).toBeUndefined();
  });
});
