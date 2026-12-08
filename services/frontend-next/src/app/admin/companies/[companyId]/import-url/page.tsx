import { notFound, redirect } from "next/navigation";

/**
 * Старый админский адрес «Выгрузка по URL» — редирект на импорт компании.
 *
 * Экран назывался так, потому что рядом жил `/catalog-import` (загрузка
 * файлом), и в списке ссылок их путали. Теперь путать нечего: и источники, и
 * загрузка файлом, и очередь категорий — на одном экране
 * `/admin/companies/{id}/catalog-import`, том же, что видит компания (NEC-544).
 *
 * Адрес остаётся живым, а не отдаёт 404: он лежит в закладках у поддержки и в
 * переписке, отправленной до переезда. Заодно это сняло с половины FastAPI
 * последнюю страницу импорта и вместе с ней `catalog-feeds.js`.
 *
 * Нечисловой id отсекается сразу, по той же причине, что и в карточке компании.
 */
export default async function AdminCompanyImportUrlPage({
  params,
}: {
  params: Promise<{ companyId: string }>;
}) {
  const { companyId } = await params;
  if (!/^\d+$/.test(companyId)) notFound();

  redirect(`/admin/companies/${companyId}/catalog-import`);
}
