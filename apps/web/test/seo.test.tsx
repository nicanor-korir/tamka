// @vitest-environment node
/** L-02: site metadata, robots.txt, sitemap.xml, the manifest, the icons and the social cards. */
import { existsSync, mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import AppleIcon from "@/app/apple-icon";
import { GET as iconRoute, generateStaticParams as iconParams } from "@/app/icons/[file]/route";
import { generateMetadata as rootMetadata, viewport } from "@/app/layout";
import manifest from "@/app/manifest";
import OpengraphImage, { contentType as ogType, size as ogSize } from "@/app/opengraph-image";
import QualityOg from "@/app/quality/opengraph-image";
import ReviewersOg from "@/app/reviewers/join/opengraph-image";
import robots from "@/app/robots";
import sitemap from "@/app/sitemap";
import TwitterImage from "@/app/twitter-image";
import { BRAND, BRAND_DARK_SURFACE, BRAND_TOKENS } from "@/lib/brand";
import { CARD_LANGUAGES } from "@/lib/brand-images";
import { jsonLdScript, landingJsonLd } from "@/lib/jsonld";
import { DEFAULT_SITE_URL, PRIVATE_PATHS, PUBLIC_PAGES, indexingAllowed, privateMetadata, publicMetadata, siteUrl } from "@/lib/seo";

// next/font only works inside the Next compiler.
vi.mock("next/font/google", () => {
  const font = () => ({ variable: "font", className: "font", style: {} });
  return { Bricolage_Grotesque: font, JetBrains_Mono: font, Source_Sans_3: font };
});

const APP = path.resolve(__dirname, "../app");

/** Width and height from a PNG's IHDR chunk. */
async function pngSize(res: Response): Promise<{ width: number; height: number; bytes: Buffer }> {
  const bytes = Buffer.from(await res.arrayBuffer());
  expect(bytes.subarray(1, 4).toString("ascii")).toBe("PNG");
  return { width: bytes.readUInt32BE(16), height: bytes.readUInt32BE(20), bytes };
}

/** L-02 renders for the owner: TAMKA_BRAND_RENDERS=<dir> writes each PNG there. */
function save(name: string, bytes: Buffer) {
  const dir = process.env.TAMKA_BRAND_RENDERS;
  if (!dir) return;
  mkdirSync(dir, { recursive: true });
  writeFileSync(path.join(dir, name), bytes);
}

afterEach(() => vi.unstubAllEnvs());

describe("site URL and indexing policy", () => {
  it("defaults to the staging origin and indexing on", () => {
    expect(siteUrl({})).toBe(DEFAULT_SITE_URL);
    expect(siteUrl({ SITE_URL: "https://tamka.example/some/path/" })).toBe("https://tamka.example");
    expect(siteUrl({ SITE_URL: "not a url" })).toBe(DEFAULT_SITE_URL);
    expect(siteUrl({ WEB_BASE_URL: "http://localhost:3000" })).toBe("http://localhost:3000");
    expect(siteUrl({ SITE_URL: "https://a.example", WEB_BASE_URL: "https://b.example" })).toBe("https://a.example");
    expect(indexingAllowed({})).toBe(true);
    expect(indexingAllowed({ SITE_INDEXING: "off" })).toBe(false);
    expect(indexingAllowed({ SITE_INDEXING: "OFF " })).toBe(false);
  });
});

describe("root metadata", () => {
  it("makes every URL absolute and sets the shared tags", () => {
    vi.stubEnv("SITE_URL", "https://tamka.example");
    const m = rootMetadata();
    expect(m.metadataBase?.toString()).toBe("https://tamka.example/");
    expect(m.title).toEqual({ default: "Tamka: speak Kenya's languages", template: "%s · Tamka" });
    expect(m.applicationName).toBe("Tamka");
    expect(m.openGraph).toEqual({ type: "website", siteName: "Tamka", locale: "en_KE" });
    expect(m.twitter).toMatchObject({ card: "summary_large_image" });
    expect(m.robots).toEqual({ index: true, follow: true });
    expect(viewport.themeColor).toEqual([
      { media: "(prefers-color-scheme: light)", color: BRAND.surface },
      { media: "(prefers-color-scheme: dark)", color: BRAND_DARK_SURFACE },
    ]);
  });

  it("says noindex everywhere when SITE_INDEXING=off", () => {
    vi.stubEnv("SITE_INDEXING", "off");
    expect(rootMetadata().robots).toEqual({ index: false, follow: false });
  });
});

describe("page metadata helpers", () => {
  it("public pages get a canonical link but never their own openGraph/twitter (that would drop og:image)", () => {
    const m = publicMetadata("/quality", "Model quality", "How well…");
    expect(m).toEqual({ title: "Model quality", description: "How well…", alternates: { canonical: "/quality" } });
    expect(privateMetadata("Learn").robots).toEqual({ index: false, follow: false });
  });
});

describe("robots.txt and sitemap.xml", () => {
  it("allows the public pages and image routes, disallows the app, links the sitemap", () => {
    vi.stubEnv("SITE_URL", "https://tamka.example");
    const r = robots();
    const rule = Array.isArray(r.rules) ? r.rules[0] : r.rules;
    expect(rule?.allow).toBe("/");
    const disallow = rule?.disallow as string[];
    for (const p of ["/admin", "/reviewer/", "/learn", "/lesson/", "/api/", "/settings"]) expect(disallow).toContain(p);
    expect(r.sitemap).toBe("https://tamka.example/sitemap.xml");
    // Nothing public (or a preview image) matches a disallow rule, as Google reads them.
    const blocked = (url: string) =>
      disallow.some((d) => (d.endsWith("$") ? url === d.slice(0, -1) : url.startsWith(d)));
    for (const p of [...PUBLIC_PAGES.map((x) => x.path), "/opengraph-image", "/twitter-image", "/icon.svg", "/apple-icon", "/manifest.webmanifest", "/icons/icon-512.png", "/quality/opengraph-image", "/reviewers/join/opengraph-image"]) {
      expect(blocked(p), p).toBe(false);
    }
    expect(blocked("/review")).toBe(true);
    expect(blocked("/reviewer")).toBe(true);
  });

  it("drops the sitemap line when indexing is off, but still lets preview bots in", () => {
    vi.stubEnv("SITE_INDEXING", "off");
    const r = robots();
    expect(r.sitemap).toBeUndefined();
    const rule = Array.isArray(r.rules) ? r.rules[0] : r.rules;
    expect(rule?.allow).toBe("/");
  });

  it("lists the public pages only, with absolute URLs", () => {
    vi.stubEnv("SITE_URL", "https://tamka.example");
    const urls = sitemap().map((e) => e.url);
    expect(urls).toEqual(["https://tamka.example/", "https://tamka.example/quality", "https://tamka.example/lexicon", "https://tamka.example/reviewers/join", "https://tamka.example/privacy", "https://tamka.example/terms"]);
  });
});

/** Every page.tsx under app/, as a route ("/learn/unit/[id]/guide"). */
function pages(dir = APP, route = ""): Array<{ route: string; source: string }> {
  const out: Array<{ route: string; source: string }> = [];
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) out.push(...pages(full, `${route}/${name}`));
    else if (name === "page.tsx") out.push({ route: route || "/", source: readFileSync(full, "utf8") });
  }
  return out;
}

describe("every page says whether it is public", () => {
  const publicPaths = new Set<string>(PUBLIC_PAGES.map((p) => p.path));

  it("public pages have a canonical link and their own description; the rest are noindex", () => {
    const all = pages();
    expect(all.length).toBeGreaterThan(20);
    for (const { route, source } of all) {
      if (publicPaths.has(route)) expect(source, route).toMatch(/publicMetadata\(\s*"\/[^"]*"/);
      else expect(source, `${route} must use privateMetadata (or be added to PUBLIC_PAGES)`).toContain("privateMetadata(");
      // The layout's template adds "· Tamka".
      expect(source, route).not.toMatch(/title: "[^"]*· Tamka"/);
    }
    expect(readFileSync(path.join(APP, "not-found.tsx"), "utf8")).toContain("privateMetadata(");
  });

  it("each private page sits under a robots.txt disallow or is noindex", () => {
    // Spot check: the learner app, desks and admin.
    for (const p of ["/learn", "/admin", "/reviewer/", "/settings", "/save", "/start"]) expect(PRIVATE_PATHS).toContain(p);
  });
});

describe("manifest and icons", () => {
  it("names the app, uses the brand colours and lists 192, 512 and maskable PNGs", () => {
    const m = manifest();
    expect(m.name).toContain("Tamka");
    expect(m.short_name).toBe("Tamka");
    expect(m.theme_color).toBe(BRAND.surface);
    expect(m.background_color).toBe(BRAND.surface);
    const icons = m.icons ?? [];
    expect(icons.map((i) => [i.src, i.sizes, i.purpose])).toEqual(
      expect.arrayContaining([
        ["/icons/icon-192.png", "192x192", "any"],
        ["/icons/icon-512.png", "512x512", "any"],
        ["/icons/maskable-512.png", "512x512", "maskable"],
      ]),
    );
    expect(iconParams().map((p) => p.file).sort()).toEqual(["icon-192.png", "icon-512.png", "maskable-512.png"]);
  });

  it("draws the manifest PNGs at their sizes", async () => {
    for (const file of ["icon-192.png", "icon-512.png", "maskable-512.png"]) {
      const res = await iconRoute(new Request(`http://x/icons/${file}`), { params: Promise.resolve({ file }) });
      expect(res.headers.get("content-type")).toBe("image/png");
      const { width, height, bytes } = await pngSize(res);
      const n = Number(file.match(/\d+/)?.[0]);
      expect([width, height]).toEqual([n, n]);
      save(file, bytes);
    }
    const missing = await iconRoute(new Request("http://x/icons/nope.png"), { params: Promise.resolve({ file: "nope.png" }) });
    expect(missing.status).toBe(404);
  });

  it("has the apple icon (180), icon.svg and a favicon.ico", async () => {
    const { width, height, bytes } = await pngSize(AppleIcon());
    expect([width, height]).toEqual([180, 180]);
    save("apple-icon.png", bytes);
    const svg = readFileSync(path.join(APP, "icon.svg"), "utf8");
    expect(svg).toContain(BRAND.murram);
    const ico = readFileSync(path.join(APP, "favicon.ico"));
    expect(ico.readUInt16LE(2)).toBe(1); // ICO type
    expect(ico.readUInt16LE(4)).toBeGreaterThanOrEqual(1);
    save("favicon.ico", ico);
    expect(existsSync(path.resolve(__dirname, "../scripts/make-favicon.mjs"))).toBe(true);
  });
});

describe("social cards", () => {
  it("list the marketing languages (owner, 2026-11-30) in NFC, without (beta)", () => {
    expect(CARD_LANGUAGES).toBe("Kiswahili · Nandi · Gĩkũyũ (Kikuyu) · Luo".normalize("NFC"));
    expect(CARD_LANGUAGES).toBe(CARD_LANGUAGES.normalize("NFC"));
    expect(CARD_LANGUAGES).not.toContain("beta");
  });

  it("are 1200×630 PNGs", async () => {
    expect(ogSize).toEqual({ width: 1200, height: 630 });
    expect(ogType).toBe("image/png");
    const cards = { "og-home.png": OpengraphImage(), "twitter-home.png": TwitterImage(), "og-quality.png": QualityOg(), "og-reviewers.png": ReviewersOg() };
    for (const [name, res] of Object.entries(cards)) {
      expect(res.headers.get("content-type")).toBe("image/png");
      const { width, height, bytes } = await pngSize(res);
      expect([width, height], name).toEqual([1200, 630]);
      save(name, bytes);
    }
  });
});

describe("brand colours", () => {
  it("match the light-theme tokens in design/tokens.json", () => {
    const tokens = JSON.parse(readFileSync(path.resolve(__dirname, "../../../design/tokens.json"), "utf8")) as {
      color: { tokens: Array<{ name: string; value: { light: string; dark: string } }> };
    };
    const byName = new Map(tokens.color.tokens.map((t) => [t.name, t.value]));
    for (const [key, token] of Object.entries(BRAND_TOKENS)) {
      expect(BRAND[key as keyof typeof BRAND], key).toBe(byName.get(token)?.light);
    }
    expect(BRAND_DARK_SURFACE).toBe(byName.get("surface")?.dark);
  });
});

describe("landing JSON-LD", () => {
  it("describes the organisation, the site and one course per available language, nothing invented", () => {
    const data = landingJsonLd("https://tamka.example", [
      { code: "sw", name: "Kiswahili", status: "core", color_token: "lang-swahili" },
      { code: "kln-nandi", name: "Nandi", status: "beta", color_token: "lang-nandi" },
    ]);
    const graph = data["@graph"] as Array<Record<string, unknown>>;
    expect(graph.map((n) => n["@type"])).toEqual([["Organization", "EducationalOrganization"], "WebSite", "Course", "Course"]);
    expect(graph.map((n) => n.name)).toEqual(["Tamka", "Tamka", "Kiswahili", "Nandi (beta)"]);
    const json = JSON.stringify(data);
    for (const invented of ["aggregateRating", "review", "offers", "sameAs", "foundingDate"]) expect(json).not.toContain(invented);
    expect(jsonLdScript({ a: "</script>" })).not.toContain("</script>");
  });
});
