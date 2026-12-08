import type { Metadata } from "next";
import { AppLinkInterstitial } from "@/components/applink/AppLinkInterstitial";
import { interstitialMetadata } from "@/lib/shortlinks";

// Интерстишл без карточки, в отличие от /a/: детальной ручки у видео нет,
// метаданные лежат только в Typesense, и ходить туда ради OG-тегов значило бы
// заводить здесь второй Typesense-клиент с ключом. Богатое превью (постер плюс
// заголовок) появится, когда/если это понадобится мессенджерам, — сейчас ссылку
// открывают, чтобы попасть в приложение.
export async function generateMetadata({
  params,
}: {
  params: Promise<{ code: string }>;
}): Promise<Metadata> {
  const { code } = await params;
  return interstitialMetadata("v", code);
}

export default function VideoLinkPage() {
  return <AppLinkInterstitial prefix="v" />;
}
