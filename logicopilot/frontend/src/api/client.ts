import axios, { type AxiosError, type InternalAxiosRequestConfig } from "axios";
import { notifySessionExpired } from "../auth/sessionExpiry";
import { hasWindowSession, refreshWindow, windowReady, windowToken } from "../auth/windowSession";

const baseURL = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

export const apiClient = axios.create({
  baseURL,
  withCredentials: true,
  headers: {
    // Cheap CSRF mitigation alongside SameSite=Lax cookies: a cross-site form POST
    // cannot set custom headers, so the backend can require this on mutating requests.
    "X-Requested-With": "XMLHttpRequest",
  },
});

// A Job Buddy window with a sign-in of its own (auth/windowSession.ts); nothing changes elsewhere.
apiClient.interceptors.request.use(async (config) => {
  if (!hasWindowSession()) return config;
  await windowReady;
  // Never empty: without its own token the window must be refused, not run as the browser's person.
  config.headers.set("X-Cargora-Window", windowToken() ?? "ended");
  return config;
});

interface RetryableConfig extends InternalAxiosRequestConfig {
  _retry?: boolean;
}

let refreshPromise: Promise<void> | null = null;

function isAuthEndpoint(url: string | undefined, path: string): boolean {
  return Boolean(url && url.includes(path));
}

apiClient.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const originalRequest = error.config as RetryableConfig | undefined;

    if (
      error.response?.status !== 401 ||
      !originalRequest ||
      originalRequest._retry ||
      isAuthEndpoint(originalRequest.url, "/auth/login") ||
      isAuthEndpoint(originalRequest.url, "/auth/refresh")
    ) {
      return Promise.reject(error);
    }

    originalRequest._retry = true;

    try {
      if (!refreshPromise) {
        refreshPromise = (hasWindowSession() ? refreshWindow() : apiClient.post("/auth/refresh")).then(
          () => undefined,
          (refreshError) => {
            throw refreshError;
          },
        );
      }
      await refreshPromise;
      return apiClient(originalRequest);
    } catch (refreshError) {
      // The refresh token itself was rejected - the session is genuinely gone, not just this
      // one request's bad luck. notifySessionExpired is deduped (see sessionExpiry.ts), so
      // several requests failing from the same dead session at once still only logs out and
      // redirects once.
      notifySessionExpired();
      return Promise.reject(refreshError);
    } finally {
      refreshPromise = null;
    }
  },
);

export default apiClient;
