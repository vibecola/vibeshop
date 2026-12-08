import iphone320x568 from "@/images/pwa/apple-splash-640x1136.png";
import iphone375x667 from "@/images/pwa/apple-splash-750x1334.png";
import iphone375x812 from "@/images/pwa/apple-splash-1125x2436.png";
import iphone390x844 from "@/images/pwa/apple-splash-1170x2532.png";
import iphone393x852 from "@/images/pwa/apple-splash-1179x2556.png";
import iphone402x874 from "@/images/pwa/apple-splash-1206x2622.png";
import iphone414x736 from "@/images/pwa/apple-splash-1242x2208.png";
import iphone414x896At2x from "@/images/pwa/apple-splash-828x1792.png";
import iphone414x896At3x from "@/images/pwa/apple-splash-1242x2688.png";
import iphone428x926 from "@/images/pwa/apple-splash-1284x2778.png";
import iphone430x932 from "@/images/pwa/apple-splash-1290x2796.png";
import ipad768x1024 from "@/images/pwa/apple-splash-1536x2048.png";
import ipad820x1180 from "@/images/pwa/apple-splash-1640x2360.png";
import ipad834x1112 from "@/images/pwa/apple-splash-1668x2224.png";
import ipad834x1194 from "@/images/pwa/apple-splash-1668x2388.png";
import ipad1024x1366 from "@/images/pwa/apple-splash-2048x2732.png";

function portraitMedia(width: number, height: number, dpr: number): string {
  return `(device-width: ${width}px) and (device-height: ${height}px) and (-webkit-device-pixel-ratio: ${dpr}) and (orientation: portrait)`;
}

/**
 * Safari does not synthesize an iOS launch screen from manifest background
 * colors. It snapshots one of these exact-size PNGs when the site is added to
 * the Home Screen, then displays it before HTML or the service worker runs.
 */
export const IOS_STARTUP_IMAGES = [
  { image: iphone430x932, media: portraitMedia(430, 932, 3) },
  { image: iphone402x874, media: portraitMedia(402, 874, 3) },
  { image: iphone393x852, media: portraitMedia(393, 852, 3) },
  { image: iphone428x926, media: portraitMedia(428, 926, 3) },
  { image: iphone390x844, media: portraitMedia(390, 844, 3) },
  { image: iphone414x896At3x, media: portraitMedia(414, 896, 3) },
  { image: iphone414x896At2x, media: portraitMedia(414, 896, 2) },
  { image: iphone375x812, media: portraitMedia(375, 812, 3) },
  { image: iphone414x736, media: portraitMedia(414, 736, 3) },
  { image: iphone375x667, media: portraitMedia(375, 667, 2) },
  { image: iphone320x568, media: portraitMedia(320, 568, 2) },
  { image: ipad1024x1366, media: portraitMedia(1024, 1366, 2) },
  { image: ipad834x1194, media: portraitMedia(834, 1194, 2) },
  { image: ipad820x1180, media: portraitMedia(820, 1180, 2) },
  { image: ipad834x1112, media: portraitMedia(834, 1112, 2) },
  { image: ipad768x1024, media: portraitMedia(768, 1024, 2) },
] as const;
