import { defineConfig } from "vitest/config";

export default defineConfig({
  // The MCP view imports the project mark from the Python package; allow that path.
  server: { fs: { allow: ["../.."] } },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["./src/test/setup.ts"],
  },
});
