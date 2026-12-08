import type { Metadata } from "next";
import { AppLinkInterstitial } from "@/components/applink/AppLinkInterstitial";
import {
  absolutePublicUrl,
  clamp,
  interstitialMetadata,
  loadPublicEntity,
} from "@/lib/shortlinks";

export const dynamic = "force-dynamic";

/**
 * Короткая ссылка услуги компании `/s/{код}`.
 *
 * Обычно её перехватывает ОС и открывает экран услуги в приложении. Сюда
 * доходят те, у кого приложения нет, и мессенджеры за превью: страницы услуги
 * на сайте нет, поэтому это интерстишл, а в OG — название, описание и первое
 * фото из `GET /api/company-services/{код}`. Черновик и услуга скрытой компании
 * отвечают там 404 — и превью остаётся родовым.
 */
export async function generateMetadata({
  params,
}: {
  params: Promise<{ code: string }>;
}): Promise<Metadata> {
  const { code } = await params;
  const service = await loadPublicEntity("company-services", code);
  if (!service || !service.name) return interstitialMetadata("s", code);

  const images = Array.isArray(service.images) ? service.images : [];
  const first = images[0] as { url?: unknown } | undefined;
  const company = service.company as { name?: unknown; logo_thumbnail?: unknown } | undefined;

  return interstitialMetadata("s", code, {
    title: company?.name ? `${service.name} — ${company.name}` : String(service.name),
    description: clamp(service.description),
    image: absolutePublicUrl(first?.url ?? company?.logo_thumbnail),
  });
}

export default function ServiceLinkPage() {
  return <AppLinkInterstitial prefix="s" />;
}
