import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { VitePWA } from "vite-plugin-pwa";

// No @types/node in this project -- this file is the only place needing
// process.env, so a minimal local ambient declaration beats adding a
// dependency for one line.
declare const process: { env: Record<string, string | undefined> };

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    VitePWA({
      registerType: "prompt",
      includeAssets: ["icon-192.png", "icon-512.png", "apple-touch-icon.png"],
      manifest: {
        name: "Shoebill Feed",
        short_name: "Shoebill",
        description: "Self-hosted news aggregator with LLM-powered categorization",
        theme_color: "#4f46e5",
        background_color: "#000000",
        display: "standalone",
        start_url: "/",
        icons: [
          {
            src: "/icon-192.png",
            sizes: "192x192",
            type: "image/png",
          },
          {
            src: "/icon-512.png",
            sizes: "512x512",
            type: "image/png",
            purpose: "any",
          },
          {
            src: "/icon-512.png",
            sizes: "512x512",
            type: "image/png",
            purpose: "maskable",
          },
        ],
      },
      workbox: {
        importScripts: ["/push-sw.js"],
        // Default 2 MiB precache cap, which the main bundle used to exceed
        // because it eagerly imported all 20+ i18n locale files. Those are
        // separate chunks now (see i18n/index.ts), which brought the bundle
        // back under the default -- the raise is kept as headroom rather
        // than reverted, since tripping this cap fails the build outright
        // rather than warning, and that is a bad thing to rediscover from a
        // routine commit that happens to cross the line.
        //
        // Every locale chunk is still precached, so the set of languages
        // available offline is unchanged by the split; what the split buys
        // is first paint, which no longer waits on 20 unused translations.
        maximumFileSizeToCacheInBytes: 4 * 1024 * 1024,
        runtimeCaching: [
          {
            // Auth state must always reflect the live session/cookie — never serve
            // a stale cached /auth/me or /auth/login response.
            urlPattern: /^\/api\/auth\//,
            handler: "NetworkOnly",
          },
          {
            // Cache API responses with NetworkFirst — serve stale feed if offline
            urlPattern: /^\/api\//,
            handler: "NetworkFirst",
            options: {
              cacheName: "api-cache",
              expiration: { maxEntries: 200, maxAgeSeconds: 60 * 60 * 24 },
              networkTimeoutSeconds: 5,
            },
          },
        ],
      },
    }),
  ],
  server: {
    // Vite 6 rejects requests whose Host header isn't localhost/127.0.0.1 by
    // default (DNS-rebinding protection) -- fatal behind a reverse proxy
    // terminating a real domain. Opt in per-deployment via env var rather
    // than hardcoding a domain here, since this file is shared by everyone
    // running the dev stack.
    allowedHosts: process.env.VITE_ALLOWED_HOSTS
      ? process.env.VITE_ALLOWED_HOSTS.split(",").map((h: string) => h.trim())
      : undefined,
    proxy: {
      "/api": {
        target: "http://backend:8000",
        changeOrigin: true,
      },
    },
  },
});
