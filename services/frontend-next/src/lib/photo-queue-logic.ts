/**
 * Подпись шага «фото» в карточке источника: качаем ли фото прогона сейчас или
 * он ждёт своей очереди.
 *
 * Воркер фото один на все компании и разбирает прогоны по порядку. 21 сентября
 * 2026 карточка Арлайта сутки показывала «Загружаем фото: 0 из 62 884», хотя к
 * прогону никто не прикасался — перед ним стояли чужие. «Загружаем» при нуле
 * читается как «сломалось».
 *
 * «В очереди» — когда ни одно фото прогона не качается (`running = 0`), а
 * ожидающие есть. То же честно и для начатого прогона, чей остаток выпал из
 * очереди и ждёт сверки с базой. Импортёр без этих счётчиков (старый ответ)
 * даёт прежнюю подпись: молчание не должно превращаться в «очередь».
 *
 * Отдельный файл без импортов — чтобы тест (`tests/photo-queue.test.mjs`)
 * грузил его в node напрямую.
 */

export type PhotoCounts = {
  total?: number;
  uploaded?: number;
  pending?: number;
  running?: number;
};

function format(value: unknown): string {
  return Number(value ?? 0).toLocaleString("ru-RU");
}

export function photoStage(tasks: PhotoCounts | null | undefined): string {
  const total = Number(tasks?.total ?? 0);
  if (!tasks || total <= 0) return "Загружаем фото";
  const uploaded = format(tasks.uploaded);
  const waiting =
    tasks.pending != null &&
    tasks.running != null &&
    Number(tasks.pending) > 0 &&
    Number(tasks.running) === 0;
  return waiting
    ? `Фото в очереди · ${uploaded} из ${format(total)}`
    : `Загружаем фото: ${uploaded} из ${format(total)}`;
}
