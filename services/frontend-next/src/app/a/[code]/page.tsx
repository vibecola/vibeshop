import type { Metadata } from "next";
import { notFound, permanentRedirect } from "next/navigation";

import { AppLinkInterstitial } from "@/components/applink/AppLinkInterstitial";
import { articlePath } from "@/lib/public-url";
import { interstitialMetadata, loadArticle } from "@/lib/shortlinks";

export const dynamic = "force-dynamic";

/**
 * Короткая ссылка статьи `/a/{код}`.
 *
 * Обычно её перехватывает ОС и открывает приложение. Сюда доходят те, у кого
 * приложения нет, и десктоп. Им нужна сама статья, а она теперь целиком живёт
 * на сайте, поэтому найденная статья отвечает 308 на свою страницу
 * `/articles/{слова}-{id}`. Отдельного экрана-превью больше нет: он обещал
 * «полный текст в приложении» ровно тогда, когда текст был в соседней вкладке.
 *
 * Превью в мессенджере от этого не пропадает. Превьюшники идут по редиректу и
 * читают `og:*` уже со страницы статьи, где они полнее, чем были здесь.
 *
 * Исходов по-прежнему три, а не два:
 * - 404 от API: статьи нет, и ответ тоже 404 (`not-found.tsx` рядом);
 * - таймаут или 5xx: «мы не знаем». Номера статьи без ответа сервера не узнать
 *   (код декодирует api-server), поэтому остаётся общий интерстишл с кодом 200,
 *   а не 404, который выкинул бы живой адрес;
 * - статья найдена: переадресация.
 */

// Метаданные нужны только интерстишлу и 404: найденная статья уходит
// переадресацией раньше, чем их кто-то прочтёт. Своего запроса к API здесь нет
// намеренно: ручка статьи прибавляет счётчик просмотров на каждый вызов, и
// второй вызов на тот же переход удвоил бы его.
export async function generateMetadata({
  params,
}: {
  params: Promise<{ code: string }>;
}): Promise<Metadata> {
  const { code } = await params;
  return interstitialMetadata("a", code);
}

export default async function ArticleLinkPage({
  params,
}: {
  params: Promise<{ code: string }>;
}) {
  const { code } = await params;
  const loaded = await loadArticle(code);

  if (loaded.state === "missing") notFound();
  if (loaded.state === "found") {
    const { id, title } = loaded.article;
    if (typeof id === "number" && typeof title === "string" && title) {
      // Постоянная: пара «код — статья» не меняется. Смена заголовка ей не
      // мешает: старые слова в адресе страница статьи сама переадресует.
      permanentRedirect(articlePath(id, title));
    }
  }
  return <AppLinkInterstitial prefix="a" />;
}
