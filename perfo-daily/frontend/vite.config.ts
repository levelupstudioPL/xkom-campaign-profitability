import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// base "./" — ten sam build działa w przeglądarce (serwowany przez FastAPI) i w Electronie (file://)
export default defineConfig({
  plugins: [react()],
  base: "./",
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } },
  },
  build: { outDir: "dist", emptyOutDir: true },
});
