import { appIcon } from "@/lib/brand-images";

// L-02: the iOS home-screen icon (180×180). iOS rounds the corners itself, so it's full bleed.
export const size = { width: 180, height: 180 };
export const contentType = "image/png";

export default function AppleIcon() {
  return appIcon(180, { maskable: true });
}
