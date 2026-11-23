import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": fileURLToPath(new URL("./", import.meta.url)) } },
  test: {
    environment: "jsdom",
    include: ["test/**/*.test.{ts,tsx}"],
    // Whole-page jsdom renders take seconds when the machine is busy (the 5 s default flaked
    // on different tests each run); a real hang still fails.
    testTimeout: 15_000,
  },
});
