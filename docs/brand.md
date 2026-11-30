# Brand, icons, link previews and SEO (L-02)

The visual system is `docs/08-DESIGN-SYSTEM.md`. This page covers what a browser, a phone home screen,
a link preview or a search engine sees. Source drawings and colour notes: `design/brand/README.md`.

## The mark

Three rounded bars rising left to right (a voice getting louder; *tamka* is Kiswahili for "to
pronounce"), in **murram**, beside the lower-case wordmark "tamka". In the app it's
`components/Logo.tsx` (CSS variables). Static copies are in `design/brand/`.

## What the web app serves

All drawn from code with Next's file conventions and `next/og` (no image tooling, no font download,
no client JS). Colours come from `apps/web/lib/brand.ts`, the light-theme token values;
`test/seo.test.tsx` fails if they drift from `design/tokens.json`.

| URL | File | What |
| --- | --- | --- |
| `/icon.svg` | `app/icon.svg` | Favicon: white mark on a murram tile |
| `/favicon.ico` | `app/favicon.ico` | 16 + 32 px fallback. Regenerate with `node scripts/make-favicon.mjs` (from `apps/web`) |
| `/apple-icon` | `app/apple-icon.tsx` | 180×180 home-screen icon (full bleed; iOS rounds it) |
| `/manifest.webmanifest` | `app/manifest.ts` | Name, short name, `surface` background/theme colour, start URL `/learn` |
| `/icons/icon-192.png`, `/icons/icon-512.png`, `/icons/maskable-512.png` | `app/icons/[file]/route.tsx` | The manifest's PNG icons (maskable keeps the mark in the central safe zone) |
| `/opengraph-image`, `/twitter-image` | `app/opengraph-image.tsx`, `app/twitter-image.tsx` | 1200×630 card: mark, "Speak Kenya's languages the way people really talk.", the languages pill, "Checked by native speakers" |
| `/quality/opengraph-image` (+ twitter) | `app/quality/…` | Card for the model-quality page ("How the AI is checked") |
| `/reviewers/join/opengraph-image` (+ twitter) | `app/reviewers/join/…` | Card for reviewer sign-up |
| `/robots.txt` | `app/robots.ts` | See below |
| `/sitemap.xml` | `app/sitemap.ts` | Public pages only (`PUBLIC_PAGES` in `lib/seo.ts`) |

The cards' language pill ("Kiswahili · Nandi · Gĩkũyũ (Kikuyu) · Luo", `CARD_LANGUAGES` in
`lib/brand-images.tsx`) is **marketing copy by owner decision (2026-11-30)**: it names the languages
Tamka is for, including ones not live yet, with no "(beta)". The site's own titles, descriptions and
landing copy still say only what is live (from `GET /v1/languages`). The default `next/og` font
(Geist) renders ĩ and ũ; check the PNG if the text changes.

## Page metadata

- The root layout (`app/layout.tsx`) sets `metadataBase`, the title template `%s · Tamka`, the
  default title and description, `applicationName`, keywords, `openGraph` (website, site name
  Tamka, `en_KE`), `twitter: summary_large_image`, `robots` and the light/dark `theme-color`.
- **Public pages** (`/`, `/quality`, `/lexicon`, `/reviewers/join`, `/privacy`, `/terms`) use
  `publicMetadata(path, title, description)`: their own title and description and a canonical link.
  They must not set `openGraph` or `twitter` themselves: Next replaces the parent's object rather
  than merging it, so the page would lose its og:image. Next copies the page's title and
  description into og:/twitter: tags.
- **Every other page** uses `privateMetadata(title)`: `noindex, nofollow`. `test/seo.test.tsx`
  walks `app/**/page.tsx` and fails if a page is neither.
- The landing page adds JSON-LD (`lib/jsonld.ts`): Organization/EducationalOrganization, WebSite,
  and one Course per language available now (from `GET /v1/languages`). No ratings, prices, social
  profiles or other facts the app doesn't have.

## Settings and indexing policy

| Env (web, server-side, read at request time) | Default | Effect |
| --- | --- | --- |
| `SITE_URL` | `WEB_BASE_URL`, else `https://tamka.nicanor.xyz` | Origin for og:image, canonical links, robots.txt, sitemap.xml |
| `SITE_INDEXING` | `on` | `off`: every page says `noindex, nofollow` and robots.txt has no sitemap line |

- **Staging is indexable** (A75, owner 2026-11-30: tamka.nicanor.xyz is the public site for now).
  Caddy sends `X-Robots-Tag: noindex, nofollow` only on `/api/*` and the media host, not on pages;
  `deploy/staging/init-env.sh` writes `SITE_INDEXING=on` and the staging deploy rewrites that line
  into the server's `.env` on every run. The deploy's smoke test checks there's no `X-Robots-Tag` on
  `/`, robots.txt says `Sitemap: https://tamka.nicanor.xyz/sitemap.xml`, and the sitemap lists the
  public pages. To be found faster: Google Search Console → add the property
  `https://tamka.nicanor.xyz` (or the `nicanor.xyz` domain, DNS TXT verification) → Sitemaps →
  submit `https://tamka.nicanor.xyz/sitemap.xml` → URL inspection → Request indexing for `/`.
- **Production** is indexable (`deploy/production/compose.yml` sets `SITE_URL` from `SITE_HOST` and
  `SITE_INDEXING=on`; `preflight.sh` fails if an `X-Robots-Tag` is sent, or if robots.txt or the
  sitemap don't carry absolute `https://<site>` URLs).
- **Link previews work in both modes.** Preview bots (Slack, WhatsApp, LinkedIn, X, a portfolio's
  unfurler) read og:/twitter: tags whatever `noindex` says. Some honour robots.txt, so robots.txt never
  disallows the public pages or the image routes; it only disallows the learner app, the desks,
  sign-in and `/api/`. Nothing in front of the web app (there is no Next middleware; Caddy only
  blocks `/metrics`) requires a session for these routes.

To check a preview after a deploy: open the page's og:image URL directly, then paste the page URL
into the platform's own card validator (they cache, so add `?v=2` to force a refetch).
