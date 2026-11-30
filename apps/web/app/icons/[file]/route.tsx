import { appIcon } from "@/lib/brand-images";

/** L-02: the web manifest's PNG icons (app/manifest.ts), drawn once at build time. */
const ICONS = {
  "icon-192.png": { size: 192, maskable: false },
  "icon-512.png": { size: 512, maskable: false },
  "maskable-512.png": { size: 512, maskable: true },
} as const;

export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return Object.keys(ICONS).map((file) => ({ file }));
}

export async function GET(_req: Request, { params }: { params: Promise<{ file: string }> }) {
  const { file } = await params;
  const icon = ICONS[file as keyof typeof ICONS];
  if (!icon) return new Response("Not found", { status: 404 });
  return appIcon(icon.size, { maskable: icon.maskable });
}
