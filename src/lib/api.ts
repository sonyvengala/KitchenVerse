/**
 * Centralized API client for the Unified Cloud Kitchen Platform.
 * 
 * Handles:
 * - Authentication headers (JWT tokens)
 * - Authorization errors (401/403)
 * - Validation errors (422)
 * - Server errors (500)
 * - Loading states
 * - Token refresh
 */

const rawApiUrl = import.meta.env.VITE_API_URL;

export function resolveApiBaseUrl(
  envApiUrl: string | undefined = rawApiUrl,
  hasWindow: boolean = typeof window !== 'undefined'
): string {
  // 1. Preserve intentional explicit VITE_API_URL override
  if (envApiUrl !== undefined && String(envApiUrl).trim() !== '') {
    return String(envApiUrl).trim().replace(/\/+$/, '');
  }

  // 2. In browser runtime (local Vite dev proxy at /api or Vercel /api/:path* rewrite):
  // use same-origin ('') so requests avoid CORS preflights and third-party cookie restrictions.
  if (hasWindow) {
    return '';
  }

  // 3. Node/SSR fallback
  return 'http://localhost:8000';
}

const API_BASE_URL = resolveApiBaseUrl();

export type PortalKey = 'customer' | 'kitchen' | 'admin';

const PORTAL_TOKEN_KEYS: Record<PortalKey, string> = {
  customer: 'kitchenverse_token_customer',
  kitchen: 'kitchenverse_token_kitchen',
  admin: 'kitchenverse_token_admin',
};

const PORTAL_ROLE_MAP: Record<PortalKey, string> = {
  customer: 'CUSTOMER',
  kitchen: 'KITCHEN_OWNER',
  admin: 'ADMIN',
};

const TAB_PORTAL_KEY = 'kitchenverse_tab_portal';

export function portalFromRole(role?: string | null): PortalKey | null {
  if (!role) return null;
  const upper = role.trim().toUpperCase();
  if (upper === 'ADMIN') return 'admin';
  if (upper === 'KITCHEN_OWNER' || upper === 'KITCHEN') return 'kitchen';
  if (upper === 'CUSTOMER') return 'customer';
  return null;
}

export function resolvePortalForRoute(
  pathname: string = typeof window !== 'undefined' ? window.location.pathname : '/'
): PortalKey {
  const path = pathname || '/';
  if (path === '/admin' || path.startsWith('/admin/')) {
    return 'admin';
  }
  if (
    path === '/kitchen' ||
    path.startsWith('/kitchen/') ||
    path === '/kitchen-owner' ||
    path.startsWith('/kitchen-owner/')
  ) {
    return 'kitchen';
  }

  // On shared routes (/profile, /verify-email, /login, etc.), honor this tab's active portal if set
  const sharedPaths = ['/profile', '/verify-email', '/login', '/register', '/forgot-password', '/reset-password'];
  if (sharedPaths.some((prefix) => path === prefix || path.startsWith(`${prefix}/`))) {
    try {
      if (typeof sessionStorage !== 'undefined') {
        const tabPortal = sessionStorage.getItem(TAB_PORTAL_KEY) as PortalKey | null;
        if (tabPortal && tabPortal in PORTAL_TOKEN_KEYS) {
          return tabPortal;
        }
      }
    } catch {
      // ignore storage errors
    }
  }

  return 'customer';
}

export function resolvePortalForRequest(
  requestPath: string = '',
  pathname?: string
): PortalKey {
  const cleanReq = (requestPath || '').trim();
  const routePortal = resolvePortalForRoute(pathname);

  if (cleanReq.startsWith('/api/v1/admin') || cleanReq.startsWith('/admin/')) {
    return 'admin';
  }
  // Admin portal also fetches FSSAI license documents from /api/v1/kitchen/license/document/*
  if (cleanReq.startsWith('/api/v1/kitchen/license/document/') && routePortal === 'admin') {
    return 'admin';
  }
  if (cleanReq.startsWith('/api/v1/kitchen')) {
    return 'kitchen';
  }
  if (cleanReq.startsWith('/api/v1/customer')) {
    return 'customer';
  }

  return routePortal;
}

export function resolveMediaUrl(
  url?: string | null,
  baseUrl: string = API_BASE_URL
): string | null {
  if (!url || !url.trim()) return null;
  const trimmed = url.trim();
  if (/^(https?:|blob:|data:)/i.test(trimmed)) {
    return trimmed;
  }
  const cleanBase = (baseUrl || '').replace(/\/+$/, '');
  if (trimmed.startsWith('/')) {
    return cleanBase ? `${cleanBase}${trimmed}` : trimmed;
  }
  return cleanBase ? `${cleanBase}/${trimmed}` : `/${trimmed}`;
}

export function normalizePastedImageUrl(raw: string): string {
  const trimmed = (raw || '').trim();
  if (!trimmed) return '';
  try {
    const parsed = new URL(trimmed);
    const host = parsed.hostname.toLowerCase();
    if (host.includes('google.') && parsed.pathname.replace(/\/+$/, '') === '/imgres') {
      const imgurl = parsed.searchParams.get('imgurl');
      if (imgurl) {
        const decoded = imgurl.trim();
        if (/^https?:\/\//i.test(decoded)) {
          return decoded;
        }
      }
    }
  } catch {
    // Preserve raw trimmed value for user editing if not yet a complete URL
  }
  return trimmed;
}

class ApiClientError extends Error {
  status: number;
  detail: string;
  errors?: string[];

  constructor(status: number, detail: string, errors?: string[]) {
    super(detail);
    this.name = 'ApiClientError';
    this.status = status;
    this.detail = detail;
    this.errors = errors;
  }
}

class ApiClient {
  private baseUrl: string;
  private accessToken: string | null = null;
  private refreshToken: string | null = null;
  private inFlightRequests: Map<string, Promise<any>> = new Map();
  private cache: Map<string, { data: any; expiry: number }> = new Map();
  private readonly DEFAULT_CACHE_TTL = 8000; // 8 seconds TTL for GET requests

  constructor(baseUrl: string = API_BASE_URL) {
    this.baseUrl = baseUrl;
    this.loadTokens();
  }

  /**
   * Get the current resolved API base URL.
   */
  getBaseUrl(): string {
    return this.baseUrl;
  }

  /**
   * Invalidate all or matching cache entries upon state mutation.
   */
  clearCache(pattern?: string): void {
    if (!pattern) {
      this.cache.clear();
      return;
    }
    for (const key of this.cache.keys()) {
      if (key.includes(pattern)) {
        this.cache.delete(key);
      }
    }
  }

  /**
   * Load tokens from namespaced portal storage (`kitchenverse_token_{customer|kitchen|admin}`).
   * Keeps sessionStorage tab-scoped overrides so 3 simultaneous portal tabs never log each other out.
   */
  private readTokenPayload(portal: PortalKey): { access_token?: string; refresh_token?: string; role?: string } | null {
    const key = PORTAL_TOKEN_KEYS[portal];
    const legacyRoleKey = `auth_tokens_${PORTAL_ROLE_MAP[portal]}`;
    try {
      let raw: string | null = null;
      if (typeof sessionStorage !== 'undefined') {
        raw = sessionStorage.getItem(key) || sessionStorage.getItem(legacyRoleKey);
      }
      if (!raw && typeof localStorage !== 'undefined') {
        raw = localStorage.getItem(key) || localStorage.getItem(legacyRoleKey);
      }
      // Only migrate generic legacy auth_tokens if its recorded role matches this portal
      if (!raw && typeof localStorage !== 'undefined') {
        const legacyGeneric = localStorage.getItem('auth_tokens');
        if (legacyGeneric) {
          const parsedLegacy = JSON.parse(legacyGeneric);
          if (portalFromRole(parsedLegacy?.role) === portal) {
            raw = legacyGeneric;
          }
        }
      }
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      return parsed && parsed.access_token ? parsed : null;
    } catch {
      return null;
    }
  }

  loadTokens(portal: PortalKey = resolvePortalForRoute()): void {
    const parsed = this.readTokenPayload(portal);
    if (parsed && parsed.access_token) {
      this.accessToken = parsed.access_token;
      this.refreshToken = parsed.refresh_token || null;
    } else {
      this.accessToken = null;
      this.refreshToken = null;
    }
  }

  /**
   * Store tokens strictly under the matching portal namespace (`kitchenverse_token_{portal}`).
   * Never overwrites tokens belonging to other portals.
   */
  setTokens(accessToken: string, refreshToken: string, role?: string): void {
    if (!accessToken || accessToken === 'cookie-session' || accessToken === 'null' || accessToken === 'undefined') {
      return;
    }
    const portal = portalFromRole(role) || resolvePortalForRoute();
    const key = PORTAL_TOKEN_KEYS[portal];
    this.accessToken = accessToken;
    this.refreshToken = refreshToken;
    const payload = JSON.stringify({
      access_token: accessToken,
      refresh_token: refreshToken,
      role: role || PORTAL_ROLE_MAP[portal],
    });

    try {
      if (typeof sessionStorage !== 'undefined') {
        sessionStorage.setItem(key, payload);
        sessionStorage.setItem(TAB_PORTAL_KEY, portal);
      }
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(key, payload);
      }
    } catch {
      // Ignore private storage limitations
    }
  }

  /**
   * Clear stored tokens ONLY for the target portal/role — never touches sibling portal sessions.
   */
  clearTokens(roleOrPortal?: string, requestPath?: string): void {
    const targetPortal: PortalKey =
      (roleOrPortal && (roleOrPortal in PORTAL_TOKEN_KEYS ? (roleOrPortal as PortalKey) : portalFromRole(roleOrPortal))) ||
      (requestPath ? resolvePortalForRequest(requestPath) : resolvePortalForRoute());

    const key = PORTAL_TOKEN_KEYS[targetPortal];
    const legacyRoleKey = `auth_tokens_${PORTAL_ROLE_MAP[targetPortal]}`;

    if (resolvePortalForRoute() === targetPortal) {
      this.accessToken = null;
      this.refreshToken = null;
    }

    try {
      if (typeof sessionStorage !== 'undefined') {
        sessionStorage.removeItem(key);
        sessionStorage.removeItem(legacyRoleKey);
        sessionStorage.removeItem('auth_tokens');
      }
      if (typeof localStorage !== 'undefined') {
        localStorage.removeItem(key);
        localStorage.removeItem(legacyRoleKey);
        const generic = localStorage.getItem('auth_tokens');
        if (generic) {
          try {
            const parsed = JSON.parse(generic);
            if (portalFromRole(parsed?.role) === targetPortal) {
              localStorage.removeItem('auth_tokens');
            }
          } catch {
            localStorage.removeItem('auth_tokens');
          }
        }
      }
    } catch {
      // Ignore
    }
  }

  /**
   * Get the stored token for a specific portal without affecting other portals.
   */
  getAccessTokenForPortal(portal: PortalKey = resolvePortalForRoute()): string | null {
    const parsed = this.readTokenPayload(portal);
    return parsed?.access_token || null;
  }

  /**
   * Get the current access token for the active portal route.
   */
  getAccessToken(): string | null {
    const portal = resolvePortalForRoute();
    this.loadTokens(portal);
    return this.accessToken;
  }

  /**
   * Check if the current portal has an authenticated token.
   */
  isAuthenticated(portal: PortalKey = resolvePortalForRoute()): boolean {
    return !!this.getAccessTokenForPortal(portal);
  }

  /**
   * Build request headers with the exact portal token matching the endpoint/route.
   */
  private getHeaders(
    includeAuth: boolean = true,
    isFormData: boolean = false,
    requestPath: string = ''
  ): Record<string, string> {
    const headers: Record<string, string> = {};
    if (!isFormData) {
      headers['Content-Type'] = 'application/json';
    }
    if (includeAuth) {
      const targetPortal = resolvePortalForRequest(requestPath);
      const token = this.getAccessTokenForPortal(targetPortal);
      if (token && token !== 'cookie-session' && token !== 'null' && token !== 'undefined') {
        headers['Authorization'] = `Bearer ${token}`;
      }
    }
    return headers;
  }

  /**
   * Handle API response errors.
   */
  private async handleResponse(response: Response, requestPath: string = ''): Promise<any> {
    if (response.ok) {
      // Handle 204 No Content
      if (response.status === 204) {
        return null;
      }
      return response.json();
    }

    // Parse error response
    let errorData: any = null;
    const rawText = await response.text().catch(() => '');
    if (rawText) {
      try {
        errorData = JSON.parse(rawText);
      } catch {
        errorData = null;
      }
    }

    let errorMessage = '';
    let errorList: string[] | undefined = undefined;

    if (typeof errorData?.detail === 'string') {
      errorMessage = errorData.detail;
    } else if (Array.isArray(errorData?.detail)) {
      const items = errorData.detail.map((e: any) =>
        typeof e === 'string' ? e : (e.msg || e.message || JSON.stringify(e))
      );
      errorList = items;
      errorMessage = items.join(', ');
    } else if (errorData?.detail && typeof errorData.detail === 'object') {
      errorMessage = errorData.detail.msg || errorData.detail.message || JSON.stringify(errorData.detail);
    } else if (typeof errorData?.message === 'string') {
      errorMessage = errorData.message;
    }

    // Handle 401 - Unauthorized: clear ONLY the failing portal's token (never sibling portal sessions)
    if (response.status === 401) {
      const targetPortal = resolvePortalForRequest(requestPath || response.url);
      this.clearTokens(targetPortal, requestPath);
      const isAuthCheck = response.url.includes('/api/v1/auth/me');
      const authPaths = ['/login', '/register', '/forgot-password', '/reset-password'];
      const path = typeof window !== 'undefined' ? window.location.pathname : '';
      const onAuthPage = authPaths.some(p => path.includes(p));
      const isProtectedPage = (
        path.startsWith('/admin') ||
        path === '/kitchen' ||
        path.startsWith('/kitchen/') ||
        path.startsWith('/kitchen-owner') ||
        path.startsWith('/orders') ||
        path.startsWith('/checkout')
      );
      if (!onAuthPage && !isAuthCheck && isProtectedPage && typeof window !== 'undefined') {
        window.location.href = '/login';
      }
      throw new ApiClientError(401, errorMessage || 'Invalid email or password');
    }

    // Handle 403 - Forbidden
    if (response.status === 403) {
      throw new ApiClientError(403, errorMessage || 'Access denied. Your account may be inactive or not yet approved.');
    }

    // Handle 404 - Not found
    if (response.status === 404) {
      const isAuth = response.url.includes('/auth') || response.url.includes('/login');
      const notFoundMessage = isAuth
        ? 'Authentication service endpoint not found (404). Please ensure the backend server is running and API URL is configured correctly.'
        : 'Resource not found';
      throw new ApiClientError(404, errorMessage || notFoundMessage);
    }

    // Handle 422 - Validation errors
    if (response.status === 422) {
      throw new ApiClientError(422, errorMessage || 'Please check your input and try again', errorList);
    }

    // Handle 429 - Rate limit
    if (response.status === 429) {
      throw new ApiClientError(429, errorMessage || 'Too many requests. Please wait before trying again.');
    }

    // Handle 400 / 409 - Bad request / Conflict (e.g., duplicate email)
    if (response.status === 400 || response.status === 409) {
      throw new ApiClientError(response.status, errorMessage || 'Request could not be processed');
    }

    // Handle 500+ - Server/proxy error
    if (response.status >= 500) {
      // Empty body usually means Vite proxy couldn't reach the backend
      if (!rawText) {
        throw new ApiClientError(
          response.status,
          'Cannot connect to server. Please ensure the backend server is running.'
        );
      }
      throw new ApiClientError(response.status, errorMessage || 'Server error. Please try again later.');
    }

    // Generic error
    throw new ApiClientError(
      response.status,
      errorMessage || `Request failed with status ${response.status}`
    );
  }

  /**
   * Make a GET request with in-flight deduplication and short-lived caching.
   * @param path The endpoint path
   * @param includeAuth Whether to include Authorization header
   * @param useCache Whether to use/populate the memory cache (default: true)
   */
  async get<T = any>(path: string, includeAuth: boolean = true, useCache: boolean = true): Promise<T> {
    const portalScope = resolvePortalForRequest(path);
    const cacheKey = `${portalScope}:${includeAuth ? 'auth:' : 'noauth:'}${path}`;
    const now = Date.now();

    // 1. Check TTL cache
    if (useCache) {
      const cached = this.cache.get(cacheKey);
      if (cached && cached.expiry > now) {
        return cached.data as T;
      }
    }

    // 2. Check for in-flight request deduplication
    if (this.inFlightRequests.has(cacheKey)) {
      return this.inFlightRequests.get(cacheKey) as Promise<T>;
    }

    // 3. Dispatch network request
    const requestPromise = (async () => {
      try {
        const response = await fetch(`${this.baseUrl}${path}`, {
          method: 'GET',
          headers: this.getHeaders(includeAuth, false, path),
          credentials: 'include',
        });
        const data = await this.handleResponse(response, path);

        // Store in short-lived cache
        if (useCache) {
          this.cache.set(cacheKey, {
            data,
            expiry: Date.now() + this.DEFAULT_CACHE_TTL,
          });
        }
        return data as T;
      } catch (err: any) {
        if (err instanceof ApiClientError) throw err;
        throw new ApiClientError(0, err.message || 'Cannot connect to server. Please ensure the backend server is running.');
      } finally {
        this.inFlightRequests.delete(cacheKey);
      }
    })();

    this.inFlightRequests.set(cacheKey, requestPromise);
    return requestPromise;
  }

  /**
   * Make a POST request (invalidates cache).
   */
  async post<T = any>(path: string, body?: any, includeAuth: boolean = true): Promise<T> {
    this.clearCache();
    const isFormData = typeof FormData !== 'undefined' && body instanceof FormData;
    try {
      const response = await fetch(`${this.baseUrl}${path}`, {
        method: 'POST',
        headers: this.getHeaders(includeAuth, isFormData, path),
        body: isFormData ? body : (body !== undefined ? JSON.stringify(body) : undefined),
        credentials: 'include',
      });
      return await this.handleResponse(response, path);
    } catch (err: any) {
      if (err instanceof ApiClientError) throw err;
      throw new ApiClientError(0, err.message || 'Cannot connect to server. Please verify backend is running.');
    }
  }

  /**
   * Make a PUT request (invalidates cache).
   */
  async put<T = any>(path: string, body?: any, includeAuth: boolean = true): Promise<T> {
    this.clearCache();
    const isFormData = typeof FormData !== 'undefined' && body instanceof FormData;
    try {
      const response = await fetch(`${this.baseUrl}${path}`, {
        method: 'PUT',
        headers: this.getHeaders(includeAuth, isFormData, path),
        body: isFormData ? body : (body !== undefined ? JSON.stringify(body) : undefined),
        credentials: 'include',
      });
      return await this.handleResponse(response, path);
    } catch (err: any) {
      if (err instanceof ApiClientError) throw err;
      throw new ApiClientError(0, err.message || 'Cannot connect to server. Please verify backend is running.');
    }
  }

  /**
   * Make a PATCH request (invalidates cache).
   */
  async patch<T = any>(path: string, body?: any, includeAuth: boolean = true): Promise<T> {
    this.clearCache();
    const isFormData = typeof FormData !== 'undefined' && body instanceof FormData;
    try {
      const response = await fetch(`${this.baseUrl}${path}`, {
        method: 'PATCH',
        headers: this.getHeaders(includeAuth, isFormData, path),
        body: isFormData ? body : (body !== undefined ? JSON.stringify(body) : undefined),
        credentials: 'include',
      });
      return await this.handleResponse(response, path);
    } catch (err: any) {
      if (err instanceof ApiClientError) throw err;
      throw new ApiClientError(0, err.message || 'Cannot connect to server. Please verify backend is running.');
    }
  }

  /**
   * Fetch a protected binary asset (PDF, image, document) using the authenticated client.
   */
  async fetchBlob(
    path: string,
    includeAuth: boolean = true
  ): Promise<{ blob: Blob; contentType: string; filename?: string }> {
    try {
      const response = await fetch(`${this.baseUrl}${path}`, {
        method: 'GET',
        headers: this.getHeaders(includeAuth, true, path),
        credentials: 'include',
      });
      if (!response.ok) {
        await this.handleResponse(response, path);
      }
      const blob = await response.blob();
      const contentType = response.headers.get('Content-Type') || blob.type || 'application/octet-stream';
      const disp = response.headers.get('Content-Disposition') || '';
      const fnMatch = disp.match(/filename\*?=(?:UTF-8''|")?([^";\r\n]+)"?/i);
      const filename = fnMatch ? decodeURIComponent(fnMatch[1].trim()) : undefined;
      return { blob, contentType, filename };
    } catch (err: any) {
      if (err instanceof ApiClientError) throw err;
      throw new ApiClientError(0, err.message || 'Cannot connect to server. Please ensure the backend server is running.');
    }
  }

  /**
   * Make a DELETE request (invalidates cache).
   */
  async delete<T = any>(path: string, includeAuth: boolean = true): Promise<T> {
    this.clearCache();
    try {
      const response = await fetch(`${this.baseUrl}${path}`, {
        method: 'DELETE',
        headers: this.getHeaders(includeAuth, false, path),
        credentials: 'include',
      });
      return await this.handleResponse(response, path);
    } catch (err: any) {
      if (err instanceof ApiClientError) throw err;
      throw new ApiClientError(0, err.message || 'Cannot connect to server. Please verify backend is running.');
    }
  }
}

// Export singleton instance
export const apiClient = new ApiClient();
export { ApiClientError };
export default apiClient;
