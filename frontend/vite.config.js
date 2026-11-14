import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The Python backend runs on :8000. The dev server forwards /api (including the live event stream) to it.
export default defineConfig({
  base: "./",          // the build also works when the backend serves it under /map
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://localhost:8000", changeOrigin: true } },
  },
});
