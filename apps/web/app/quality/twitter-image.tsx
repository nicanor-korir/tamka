import { OG_SIZE, QUALITY_CARD, socialCard } from "@/lib/brand-images";

// L-02: the /quality card for twitter:image.
export const alt = QUALITY_CARD.alt;
export const size = OG_SIZE;
export const contentType = "image/png";

export default function TwitterImage() {
  return socialCard(QUALITY_CARD);
}
