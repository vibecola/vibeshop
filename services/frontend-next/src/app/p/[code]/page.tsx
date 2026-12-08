import type { Metadata } from "next";
import { permanentRedirect } from "next/navigation";

import { AppLinkInterstitial } from "@/components/applink/AppLinkInterstitial";
import { productPath } from "@/lib/public-url";
import { interstitialMetadata, loadPublicEntity } from "@/lib/shortlinks";

export const dynamic = "force-dynamic";

/**
 * Короткая ссылка товара `/p/{код}`.
 *
 * Обычно её перехватывает ОС и открывает приложение. Сюда доходят те, у кого
 * приложения нет, и десктоп, и им нужен сам товар. Он теперь целиком живёт на
 * сайте, поэтому найденный товар отвечает 308 на свою страницу
 * `/catalog/{слова}-{id}`. Превью в мессенджере от этого не пропадает:
 * превьюшники идут по редиректу и читают `og:*` уже со страницы товара.
 *
 * Нет товара, он скрыт или api-server молчит — остаётся общий интерстишл с
 * родовой карточкой и кодом 200, как было. Скрытый товар притворяется
 * отсутствующим: его имя и фото в чужом чате разворачивать нельзя.
 */

// Родовая карточка: найденный товар уходит переадресацией раньше, чем метаданные
// кто-то прочтёт, а второй запрос к api-server ради них не нужен.
export async function generateMetadata({
  params,
}: {
  params: Promise<{ code: string }>;
}): Promise<Metadata> {
  const { code } = await params;
  return interstitialMetadata("p", code);
}

export default async function ProductLinkPage({
  params,
}: {
  params: Promise<{ code: string }>;
}) {
  const { code } = await params;
  const product = await loadPublicEntity("products", code);
  if (product && typeof product.id === "number" && typeof product.name === "string" && product.name) {
    // Постоянная: пара «код — товар» не меняется. Новое название ей не мешает:
    // старые слова в адресе страница товара сама переадресует.
    permanentRedirect(productPath(product.id, product.name));
  }
  return <AppLinkInterstitial prefix="p" />;
}
