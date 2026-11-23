import type { NextConfig } from "next";

/** Where the API listens, as seen from the Next server (server-side only, never sent to the browser). */
const apiOrigin = (process.env.API_ORIGIN ?? "http://127.0.0.1:8000").replace(/\/$/, "");

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // @tamka/ui ships TypeScript source; Next compiles it.
  transpilePackages: ["@tamka/ui"],
  // M7-02 JS budget: import only the components a page uses from the @tamka/ui barrel.
  experimental: { optimizePackageImports: ["@tamka/ui"] },
  // Same-origin proxy: the browser calls /api/v1/..., so the session and CSRF cookies are
  // first-party and no CORS is needed.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiOrigin}/:path*` }];
  },
};

export default nextConfig;
