import { HOME_HEADLINE, OG_ALT, OG_SIZE, socialCard } from "@/lib/brand-images";

// L-02: same card as opengraph-image.tsx, for twitter:image (summary_large_image).
export const alt = OG_ALT;
export const size = OG_SIZE;
export const contentType = "image/png";

export default function TwitterImage() {
  return socialCard({ headline: HOME_HEADLINE });
}
