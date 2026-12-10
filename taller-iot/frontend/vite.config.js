import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// El navegador habla solo con el frontend (puerto 5173); Vite reenvía /api y /ws al backend.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8000",
      "/ws": { target: "ws://localhost:8000", ws: true },
    },
  },
});
