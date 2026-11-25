import path from "node:path";
import type { NextConfig } from "next";

/** Where the API listens, as seen from the Next server (server-side only, never sent to the browser). */
const apiOrigin = (process.env.API_ORIGIN ?? "http://127.0.0.1:8000").replace(/\/$/, "");

/** M7-04: the Docker image (apps/web/Dockerfile) builds a standalone server; CI and dev don't. */
const standalone = process.env.NEXT_OUTPUT === "standalone";

/**
 * S-01 (docs/security/2026-11-24-audit.md; docs/11 → Security headers). Set here so every
 * deployment gets them, whatever proxy is in front (Caddy repeats some with the same values).
 *
 * - Enforced CSP: only what can't break the app. No framing (clickjacking), no plugins, no
 *   <base> hijacking, forms post only to this site.
 * - Report-only CSP: the full policy, so the browser console shows what a strict policy would
 *   block before it is enforced. Next streams inline scripts (and the theme and service-worker
 *   boot scripts and M7-03's error beacon are inline), so scripts need 'unsafe-inline' until
 *   nonces are wired in. The beacon posts to this site (/api/v1/client-errors, `connect-src
 *   'self'`). Audio is on the media host (signed URLs, `https:`), and Speak plays `blob:` takes.
 */
export function securityHeaders(dev = process.env.NODE_ENV !== "production"): Array<{ key: string; value: string }> {
  const enforced = ["frame-ancestors 'none'", "object-src 'none'", "base-uri 'self'", "form-action 'self'"];
  const reportOnly = [
    "default-src 'self'",
    `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    "media-src 'self' blob: https:",
    "connect-src 'self' https:",
    "worker-src 'self'",
    "manifest-src 'self'",
    "frame-src 'none'",
    ...enforced,
  ];
  return [
    { key: "Content-Security-Policy", value: enforced.join("; ") },
    { key: "Content-Security-Policy-Report-Only", value: reportOnly.join("; ") },
    { key: "X-Frame-Options", value: "DENY" },
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    // Reviewers record and learners use Speak (this site only); nothing uses the rest.
    { key: "Permissions-Policy", value: "microphone=(self), camera=(), geolocation=(), payment=(), usb=()" },
    { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  ];
}

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Don't advertise the framework (S-01).
  poweredByHeader: false,
  ...(standalone ? { output: "standalone", outputFileTracingRoot: path.join(process.cwd(), "../..") } : {}),
  // @tamka/ui ships TypeScript source; Next compiles it.
  transpilePackages: ["@tamka/ui"],
  // M7-02 JS budget: import only the components a page uses from the @tamka/ui barrel.
  // R-11: the same-origin proxy waits up to 3 minutes (default 30 s) for the API, so an admin's
  // "Import studio recordings" (100+ takes, each transcoded by ffmpeg) can finish.
  experimental: { optimizePackageImports: ["@tamka/ui"], proxyTimeout: 180_000 },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders() }];
  },
  // Same-origin proxy: the browser calls /api/v1/..., so the session and CSRF cookies are
  // first-party and no CORS is needed.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiOrigin}/:path*` }];
  },
};

export default nextConfig;
