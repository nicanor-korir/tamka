import { OG_SIZE, REVIEWERS_CARD, socialCard } from "@/lib/brand-images";

// L-02: the /reviewers/join link-preview card.
export const alt = REVIEWERS_CARD.alt;
export const size = OG_SIZE;
export const contentType = "image/png";

export default function OpengraphImage() {
  return socialCard(REVIEWERS_CARD);
}
