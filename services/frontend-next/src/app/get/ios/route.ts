import {
  APP_STORE_URL,
  collectUtm,
  storeRedirect,
  trackClick,
} from "@/lib/appstore";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const utm = collectUtm(new URL(request.url));
  await trackClick(request, "ios", utm);
  return storeRedirect(APP_STORE_URL);
}
