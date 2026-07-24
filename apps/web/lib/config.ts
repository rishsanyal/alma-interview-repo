/**
 * Where the API lives, which is not one answer.
 *
 * Server Components run inside the `web` container and reach the API over the
 * compose network as `api:8000`. The browser cannot resolve that hostname, so
 * client-side code has to use the port published on the host. Getting this
 * backwards produces the classic symptom: works when server-rendered, fails the
 * moment anything fetches from the client.
 */
export function apiBaseUrl(): string {
  const isServer = typeof window === "undefined";
  return isServer
    ? process.env.API_INTERNAL_URL ?? "http://api:8000"
    : process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
}

export function apiUrl(path: string): string {
  const base = apiBaseUrl().replace(/\/$/, "");
  return `${base}${path.startsWith("/") ? path : `/${path}`}`;
}
