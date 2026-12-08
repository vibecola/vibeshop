import {
  collectUtm,
  googlePlayUrl,
  storeRedirect,
  trackClick,
} from "@/lib/appstore";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const utm = collectUtm(new URL(request.url));
  await trackClick(request, "android", utm);
  return storeRedirect(googlePlayUrl(utm));
}
