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
  const specialist = await loadPublicEntity("specialists", code);
  if (!specialist || !specialist.full_name) return interstitialMetadata("e", code);

  // Если специалист не заполнил «о себе», описание собираем из специализаций —
  // это ровно то, что видно на его карточке под именем.
  let description = clamp(specialist.about);
  if (!description) {
    const names = (
      Array.isArray(specialist.specializations) ? specialist.specializations : []
    )
      .map((s) => (s as { name?: string })?.name)
      .filter(Boolean);
    description = names.length ? clamp(names.join(", ")) : null;
  }

  return interstitialMetadata("e", code, {
    title: String(specialist.full_name),
    description,
    image: absolutePublicUrl(specialist.avatar ?? specialist.avatar_thumbnail),
  });
}

export default function ExpertLinkPage() {
  return <AppLinkInterstitial prefix="e" />;
}
