import { HOME_HEADLINE, OG_ALT, OG_SIZE, socialCard } from "@/lib/brand-images";

// L-02: the link-preview card for every page without its own (1200×630 PNG, drawn at build time).
export const alt = OG_ALT;
export const size = OG_SIZE;
export const contentType = "image/png";

export default function OpengraphImage() {
  return socialCard({ headline: HOME_HEADLINE });
}
