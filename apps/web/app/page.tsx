import { apiUrl } from "@/lib/config";

// Chunk 2 placeholder. Its job is to prove container-to-container wiring works
// before any feature depends on it — the real screens arrive in chunk 9.
export const dynamic = "force-dynamic";

type Health = { status: string; service: string; version: string };

async function fetchHealth(): Promise<Health | null> {
  try {
    const response = await fetch(apiUrl("/health"), { cache: "no-store" });
    if (!response.ok) return null;
    return (await response.json()) as Health;
  } catch {
    // A dead API must render as a degraded page, not an exception. Every screen
    // designs four states, and this is the error one (decision 0009).
    return null;
  }
}

export default async function Home() {
  const health = await fetchHealth();

  return (
    <div className="mx-auto max-w-2xl px-6 py-16">
      <h1 className="text-3xl font-semibold tracking-tight">Alma</h1>
      <p className="mt-2 text-slate-600">Lead management for immigration law.</p>

      <section className="mt-10 rounded-lg border border-slate-200 p-6">
        <h2 className="text-sm font-medium uppercase tracking-wide text-slate-500">
          API status
        </h2>
        {health ? (
          <p className="mt-2" data-testid="api-status">
            <span className="font-medium text-emerald-700">{health.status}</span>
            <span className="text-slate-500">
              {" "}
              — {health.service} v{health.version}
            </span>
          </p>
        ) : (
          <p className="mt-2 text-amber-700" data-testid="api-status">
            unavailable
          </p>
        )}
      </section>
    </div>
  );
}
