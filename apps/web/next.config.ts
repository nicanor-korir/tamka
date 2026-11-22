import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // @tamka/ui ships TypeScript source; Next compiles it.
  transpilePackages: ["@tamka/ui"],
};

export default nextConfig;
