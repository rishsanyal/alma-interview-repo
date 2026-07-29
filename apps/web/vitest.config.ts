import { resolve } from "node:path";
import { defineConfig } from "vitest/config";

export default defineConfig({
  // Component tests render JSX without an explicit `import React`, relying
  // on the automatic runtime (same as Next.js). Vitest's esbuild transform
  // defaults to the classic runtime, which throws "React is not defined".
  esbuild: {
    jsx: "automatic",
  },
  test: {
    environment: "node",
    include: ["tests/**/*.test.ts", "tests/**/*.test.tsx"],
    setupFiles: ["tests/setup.ts"],
  },
  resolve: {
    alias: { "@": resolve(__dirname, ".") },
  },
});
