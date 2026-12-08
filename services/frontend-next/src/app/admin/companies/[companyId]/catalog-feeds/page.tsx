import { notFound, redirect } from "next/navigation";

/**
 * Самый старый админский адрес выгрузки по URL — редирект на импорт компании.
 *
 * Экран назывался «Выгрузка по URL» и жил на `/catalog-feeds`. Сначала его
 * переименовали в `/import-url`, потому что `catalog-feeds` и `catalog-import`
 * различались одним словом в списке из тридцати ссылок; затем сам экран уехал
 * на общий экран импорта (NEC-544), где источники, загрузка файлом и очередь
 * категорий стоят рядом.
 *
 * Оба старых адреса остаются живыми, а не отдают 404: они лежат в закладках у
 * поддержки и в переписке, отправленной до переезда. Ведут они в одно место —
 * второй перескок через `/import-url` добавил бы лишний ответ 307 и ничего
 * больше.
 *
 * Нечисловой id отсекается сразу, по той же причине, что и у соседей: компании
 * с таким номером быть не может.
 */
export default async function AdminCompanyCatalogFeedsPage({
  params,
}: {
  params: Promise<{ companyId: string }>;
}) {
  const { companyId } = await params;
  if (!/^\d+$/.test(companyId)) notFound();

  redirect(`/admin/companies/${companyId}/catalog-import`);
}
