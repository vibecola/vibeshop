import type { Metadata } from "next";
import { AppLinkInterstitial } from "@/components/applink/AppLinkInterstitial";
import { interstitialMetadata } from "@/lib/shortlinks";

// Родовая карточка: публичной детальной ручки у идей нет, брать название и
// обложку неоткуда.
export async function generateMetadata({
  params,
}: {
  params: Promise<{ code: string }>;
}): Promise<Metadata> {
  const { code } = await params;
  return interstitialMetadata("i", code);
}

export default function IdeaLinkPage() {
  return <AppLinkInterstitial prefix="i" />;
}
