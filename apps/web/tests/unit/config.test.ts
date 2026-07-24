import { afterEach, describe, expect, it, vi } from "vitest";

import { apiBaseUrl, apiUrl } from "@/lib/config";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("apiBaseUrl", () => {
  it("uses the internal container hostname when running on the server", () => {
    vi.stubEnv("API_INTERNAL_URL", "http://api:8000");

    expect(apiBaseUrl()).toBe("http://api:8000");
  });

  it("uses the host-published URL when running in the browser", () => {
    // The browser cannot resolve "api". Getting this backwards is the classic
    // "works server-rendered, breaks on the client" bug.
    vi.stubGlobal("window", {});
    vi.stubEnv("NEXT_PUBLIC_API_URL", "http://localhost:8000");

    expect(apiBaseUrl()).toBe("http://localhost:8000");
  });
});

describe("apiUrl", () => {
  it("joins without doubling or dropping the separator", () => {
    vi.stubEnv("API_INTERNAL_URL", "http://api:8000/");

    expect(apiUrl("/health")).toBe("http://api:8000/health");
    expect(apiUrl("health")).toBe("http://api:8000/health");
  });
});
