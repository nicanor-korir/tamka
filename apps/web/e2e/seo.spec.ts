/**
 * L-02: what a link preview, a browser and a crawler read from the served pages: absolute
 * og:image, twitter card, canonical, icons, manifest, robots.txt, sitemap.xml and the card PNG.
 */
import { expect, test } from "@playwright/test";

const meta = (name: string) => `meta[property="${name}"], meta[name="${name}"]`;

function pngSize(body: Buffer): [number, number] {
  expect(body.subarray(1, 4).toString("ascii")).toBe("PNG");
  return [body.readUInt32BE(16), body.readUInt32BE(20)];
}

test.describe("L-02 SEO and link previews", () => {
  test("the landing page has a full link-preview card, icons, manifest, canonical and JSON-LD", async ({ page, request }) => {
    await page.goto("/");
    await expect(page).toHaveTitle("Tamka: speak Kenya's languages");
    const content = (sel: string) => page.locator(sel).first().getAttribute("content");

    const ogImage = await content(meta("og:image"));
    expect(ogImage).toMatch(/^https?:\/\/[^/]+\/opengraph-image(\?|$)/);
    expect(await content(meta("og:image:width"))).toBe("1200");
    expect(await content(meta("og:image:height"))).toBe("630");
    expect(await content(meta("og:title"))).toBe("Tamka: speak Kenya's languages");
    expect(await content(meta("og:site_name"))).toBe("Tamka");
    expect(await content(meta("og:type"))).toBe("website");
    expect(await content(meta("twitter:card"))).toBe("summary_large_image");
    expect(await content(meta("twitter:image"))).toMatch(/^https?:\/\/[^/]+\/twitter-image(\?|$)/);
    expect(await content(meta("description"))).toMatch(/checked by native speakers/);
    expect(await page.locator('link[rel="canonical"]').getAttribute("href")).toMatch(/^https?:\/\/[^/]+\/?$/);
    await expect(page.locator('link[rel="icon"][href*="icon.svg"]')).toHaveCount(1);
    await expect(page.locator('link[rel="icon"][href*="favicon.ico"]')).toHaveCount(1);
    await expect(page.locator('link[rel="apple-touch-icon"]')).toHaveCount(1);
    await expect(page.locator('link[rel="manifest"]')).toHaveAttribute("href", /manifest\.webmanifest/);
    await expect(page.locator(meta("theme-color"))).toHaveCount(2);

    const ld = JSON.parse((await page.locator('script[type="application/ld+json"]').textContent()) ?? "{}");
    const types = (ld["@graph"] as Array<{ "@type": unknown }>).map((n) => n["@type"]);
    expect(types).toContainEqual(["Organization", "EducationalOrganization"]);
    expect(types).toContain("WebSite");
    expect(types).toContain("Course");

    // The card itself: a 1200×630 PNG, served to anyone (no session).
    const og = await request.get(new URL(ogImage!).pathname + new URL(ogImage!).search);
    expect(og.status()).toBe(200);
    expect(og.headers()["content-type"]).toBe("image/png");
    expect(pngSize(await og.body())).toEqual([1200, 630]);
  });

  test("public pages have their own title, description, card and canonical; app pages are noindex", async ({ page }) => {
    await page.goto("/quality");
    await expect(page).toHaveTitle("Model quality · Tamka");
    expect(await page.locator(meta("og:title")).first().getAttribute("content")).toBe("Model quality · Tamka");
    expect(await page.locator('link[rel="canonical"]').getAttribute("href")).toMatch(/\/quality$/);
    expect(await page.locator(meta("og:image")).first().getAttribute("content")).toMatch(/\/quality\/opengraph-image/);

    await page.goto("/reviewers/join");
    await expect(page).toHaveTitle("Become a reviewer · Tamka");
    expect(await page.locator(meta("og:image")).first().getAttribute("content")).toMatch(/\/reviewers\/join\/opengraph-image/);

    // A page that inherits the root card (no card of its own) still has it.
    await page.goto("/privacy");
    expect(await page.locator(meta("og:image")).first().getAttribute("content")).toMatch(/^https?:\/\/[^/]+\/opengraph-image/);
    expect(await page.locator('link[rel="canonical"]').getAttribute("href")).toMatch(/\/privacy$/);

    await page.goto("/learn");
    expect(await page.locator(meta("robots")).first().getAttribute("content")).toMatch(/noindex/);
  });

  test("robots.txt, sitemap.xml, the manifest and the icons are public", async ({ request }) => {
    const robots = await (await request.get("/robots.txt")).text();
    expect(robots).toContain("User-Agent: *");
    expect(robots).toContain("Allow: /");
    expect(robots).toContain("Disallow: /admin");
    expect(robots).toContain("Disallow: /learn");
    expect(robots).not.toMatch(/^Disallow: \/$/m);

    const sitemap = await (await request.get("/sitemap.xml")).text();
    expect(sitemap).toMatch(/<loc>https?:\/\/[^<]+\/quality<\/loc>/);
    expect(sitemap).not.toContain("/learn");
    expect(sitemap).not.toContain("/admin");

    const manifest = await (await request.get("/manifest.webmanifest")).json();
    expect(manifest.short_name).toBe("Tamka");
    for (const [path, size] of [["/icons/icon-192.png", 192], ["/icons/icon-512.png", 512], ["/icons/maskable-512.png", 512], ["/apple-icon", 180]] as const) {
      const res = await request.get(path);
      expect(res.status(), path).toBe(200);
      expect(pngSize(await res.body()), path).toEqual([size, size]);
    }
    expect((await request.get("/icon.svg")).headers()["content-type"]).toContain("image/svg+xml");
    expect((await request.get("/favicon.ico")).status()).toBe(200);
  });
});
