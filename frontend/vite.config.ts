import tailwindcss from "@tailwindcss/vite";
import { tanstackStart } from "@tanstack/react-start/plugin/vite";
import viteReact from "@vitejs/plugin-react";
import { nitro } from "nitro/vite";
import { defineConfig, loadEnv } from "vite";
import tsConfigPaths from "vite-tsconfig-paths";

export default defineConfig(({ command, mode }) => {
  // The server routes read keys from process.env, so load .env files into it. Variables already set
  // in the shell win. Only VITE_* variables are ever exposed to the browser.
  for (const [key, value] of Object.entries(loadEnv(mode, process.cwd(), ""))) {
    process.env[key] ??= value;
  }

  return {
    // Dev server on this machine only. To expose it on purpose: npm run dev -- --host
    server: { host: "127.0.0.1", port: 8080 },
    resolve: {
      alias: { "@": `${process.cwd()}/src` },
      dedupe: [
        "react",
        "react-dom",
        "react/jsx-runtime",
        "react/jsx-dev-runtime",
        "@tanstack/react-query",
        "@tanstack/query-core",
      ],
    },
    css: { transformer: "lightningcss" },
    plugins: [
      tailwindcss(),
      tsConfigPaths({ projects: ["./tsconfig.json"] }),
      // src/server.ts wraps the server entry with an error page.
      tanstackStart({ server: { entry: "server" } }),
      // Production build only. The demo's classifier starts Python, so it needs a Node server.
      ...(command === "build" ? [nitro()] : []),
      viteReact(),
    ],
  };
});
