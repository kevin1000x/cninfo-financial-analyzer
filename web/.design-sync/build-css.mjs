/*
 * Compiles .design-sync/ds.css through the repo's own vite + @tailwindcss/vite
 * pipeline into .design-sync/.cache/css/ds.css (+ fonts/), which config.json
 * points `cssEntry` at.
 *
 * Why this exists: the components are styled entirely by Tailwind utility
 * classes, which only exist after Tailwind compiles. src/index.css is a
 * SOURCE file (`@import "tailwindcss"`), so pointing cssEntry at it would ship
 * a stylesheet with tokens but no utilities - every preview unstyled. The
 * app's own dist/assets/*.css is compiled, but is scanned from src/ only, so
 * classes used exclusively in authored previews would be missing.
 *
 * Re-run this after authoring/editing .design-sync/previews/*.tsx, before
 * package-build.mjs. Deterministic: same sources in, same css out.
 */
import { resolve } from "node:path";
import { build } from "vite";
import tailwindcss from "@tailwindcss/vite";

const root = process.cwd();

await build({
  root,
  configFile: false,
  base: "./", // relative url() so the scraper resolves fonts next to the css
  publicDir: false,
  logLevel: "info",
  plugins: [tailwindcss()],
  build: {
    outDir: ".design-sync/.cache/css",
    emptyOutDir: true,
    assetsInlineLimit: 0, // keep woff2 as real files so they can be shipped
    rollupOptions: {
      input: resolve(root, ".design-sync/ds.css"),
      output: {
        assetFileNames: (info) => {
          const name = info.name ?? info.names?.[0] ?? "";
          return name.endsWith(".css") ? "ds.css" : "fonts/[name][extname]";
        },
      },
    },
  },
});
