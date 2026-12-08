import type { Metadata } from "next";
import { AppLinkInterstitial } from "@/components/applink/AppLinkInterstitial";
import {
  absolutePublicUrl,
  clamp,
  interstitialMetadata,
  loadPublicEntity,
} from "@/lib/shortlinks";

export const dynamic = "force-dynamic";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ code: string }>;
}): Promise<Metadata> {
  const { code } = await params;
  const company = await loadPublicEntity("companies", code);
  if (!company || !company.name) return interstitialMetadata("c", code);

  return interstitialMetadata("c", code, {
    title: String(company.name),
    description: clamp(company.description ?? company.about),
    image: absolutePublicUrl(company.logo ?? company.logo_thumbnail),
  });
}

export default function CompanyLinkPage() {
  return <AppLinkInterstitial prefix="c" />;
}
