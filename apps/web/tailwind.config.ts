import type { Config } from "tailwindcss";

// One token set, two densities (decision 0009): the public route uses the
// generous end of the spacing scale, internal routes the compact end. Nothing
// enforces that split mechanically — it is a discipline, and it can drift.
export default {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {},
  },
  plugins: [],
} satisfies Config;
