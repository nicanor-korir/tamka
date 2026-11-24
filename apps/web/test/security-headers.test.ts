/** S-01: the security headers every page and API response gets (next.config.ts). */
import { describe, expect, it } from "vitest";
import nextConfig, { securityHeaders } from "@/next.config";

const byKey = (dev: boolean) => Object.fromEntries(securityHeaders(dev).map((h) => [h.key, h.value]));

describe("security headers", () => {
  it("apply to every route", async () => {
    const rules = await nextConfig.headers!();
    expect(rules).toHaveLength(1);
    expect(rules[0]?.source).toBe("/:path*");
    expect(nextConfig.poweredByHeader).toBe(false);
  });

  it("forbid framing, plugins and <base> hijacking for real (enforced)", () => {
    const h = byKey(false);
    const csp = h["Content-Security-Policy"];
    for (const directive of ["frame-ancestors 'none'", "object-src 'none'", "base-uri 'self'", "form-action 'self'"]) {
      expect(csp).toContain(directive);
    }
    // The enforced policy restricts nothing the app loads (no script-src, media-src…).
    expect(csp).not.toContain("script-src");
    expect(h["X-Frame-Options"]).toBe("DENY");
    expect(h["X-Content-Type-Options"]).toBe("nosniff");
    expect(h["Referrer-Policy"]).toBe("strict-origin-when-cross-origin");
  });

  it("let this site use the microphone (Speak, the reviewer recorder) and nothing else", () => {
    const policy = byKey(false)["Permissions-Policy"];
    expect(policy).toContain("microphone=(self)");
    expect(policy).toContain("camera=()");
    expect(policy).toContain("geolocation=()");
  });

  it("report what the full policy would block; eval only for `next dev`", () => {
    const prod = byKey(false)["Content-Security-Policy-Report-Only"];
    expect(prod).toContain("default-src 'self'");
    expect(prod).toContain("media-src 'self' blob: https:");
    expect(prod).not.toContain("unsafe-eval");
    expect(byKey(true)["Content-Security-Policy-Report-Only"]).toContain("'unsafe-eval'");
  });
});
