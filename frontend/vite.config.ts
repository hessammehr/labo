import { execFileSync } from "node:child_process";
import { cpSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// The PDF worker imports its own runtime by relative URL. Keep that tree intact.
const revision =
  process.env.MOLSKETCH_REV ||
  execFileSync("git", ["-C", "../molsketch-cljs", "rev-parse", "HEAD"]).toString().trim();
const pdfPath = `assets/molsketch-${revision}/pdf`;

export default defineConfig(({ command }) => ({
  plugins: [
    react(),
    tailwindcss(),
    {
      name: "molsketch-pdf",
      apply: "build",
      writeBundle({ dir }) {
        cpSync("node_modules/molsketch-cljs/pdf", resolve(dir!, pdfPath), { recursive: true, dereference: true });
      },
    },
  ],
  define: { "import.meta.env.MOLSKETCH_PDF_WORKER": JSON.stringify(`/${pdfPath}/worker.mjs`) },
  optimizeDeps: { exclude: ["molsketch-cljs"] },
  resolve: {
    dedupe: ["react", "react-dom"],
    alias: command === "serve" && process.env.MOLSKETCH_DIR
      ? { "molsketch-cljs": resolve(process.env.MOLSKETCH_DIR, "target/react") }
      : undefined,
  },
  server: {
    allowedHosts: true,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
}));
