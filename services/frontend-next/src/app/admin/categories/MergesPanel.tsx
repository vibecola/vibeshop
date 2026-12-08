"use client";

import { num, plural } from "@/lib/format";
import type { CategoryMerge } from "@/lib/admin-categories";

/**
 * Объединённые категории: единственное место, где видно, что категория была.
 *
 * Объединение (и отклонение предложения с переносом товаров) удаляет источник
 * сразу, а для отката хранит его снимок в записи объединения (миграция 168).
 * Значит в дереве и во вкладке «Предложенные» от него не остаётся ничего, и
 * этот список — единственный след операции до тех пор, пока её не откатили.
 *
 * Число здесь — карточки товара, а не отдельные варианты: сервер считает
 * строки `category_merge_items`. Слово выбрано по тому, что он считает, а не по
 * тому, что привычнее.
 *
 * Откат может не пройти: пока объединение жило, имя источника могли занять.
 * Сервер отвечает 409 и называет держателя словами, а экран показывает его
 * текст как есть. Придумывать свою формулировку здесь было бы догадкой.
 *
 * Два предупреждения про папки поставщиков говорят об одном следствии в разное
 * время. `import_mappings_known: false` — сервер не знает, какие папки двигало
 * это объединение, и откат их не вернёт; видно до отката, потому что после него
 * товары уже уедут обратно ближайшим импортом. `import_mappings_pending` —
 * откат уже был, а папки остались на цели; это отдельный блок сверху, потому
 * что такие объединения откачены и в списке активных их нет по определению.
 *
 * Причину первого (объединение старше миграции 177 или недоступный тогда
 * импортёр) экран не называет: она разная, следствие одно, а человеку нужно
 * действие. Тем более что «сделано до миграции» рядом с сегодняшней датой
 * объединения читалось бы как ошибка экрана.
 *
 * В блоке сверху причину экран называет: `failed` — импортёр не ответил,
 * прочее — возвращать нечем. А вот что сделает кнопка, решает не текст, а
 * `import_mappings_can_retry`: у строки `failed` цель могла исчезнуть уже
 * после отката, и повтора не будет. Считает это сервер, тем же условием, по
 * которому сам развилку и проходит. Без кнопки блок копился бы: отметку
 * снимал только удачный автоматический возврат, а он уже не повторится.
 */

type Props = {
  /** `null` — ещё грузим. Пустой массив — объединений нет. */
  merges: CategoryMerge[] | null;
  /** Откаты, после которых папки поставщиков остались на целевой категории. */
  pendingFolders: CategoryMerge[];
  onResolveFolders: (merge: CategoryMerge) => void;
  /** id строки, по которой сейчас идёт запрос, либо `null`. */
  resolving: number | null;
  failed: boolean;
  onRetry: () => void;
  onRevert: (merge: CategoryMerge) => void;
};

function MergeRow({
  merge,
  onRevert,
  onResolveFolders,
  resolving = false,
}: {
  merge: CategoryMerge;
  onRevert?: (merge: CategoryMerge) => void;
  onResolveFolders?: (merge: CategoryMerge) => void;
  resolving?: boolean;
}) {
  const canRetry =
    merge.import_mappings_can_retry ?? merge.import_mappings_status === "failed";

  return (
    <div className="flex flex-wrap items-center gap-4 rounded-xl border border-gray-100 bg-white p-5 shadow-sm">
      <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-gray-100">
        <span className="material-symbols-outlined text-xl text-gray-400">link_off</span>
      </span>

      <div className="flex min-w-0 flex-1 flex-col gap-1">
        {/* Обе категории целиком, в несколько строк: обрезка на телефоне
            съедала ровно ту, куда перенесли товары. */}
        <p className="break-words text-sm font-semibold text-neutral-text">
          {merge.source_name || `Категория id ${merge.source_id}`}
          <span className="font-normal text-neutral-text-secondary">
            {" → "}
            {merge.target_name || `id ${merge.target_id}`}
          </span>
        </p>
        <p className="text-xs text-neutral-text-secondary">
          {merge.products_moved > 0
            ? plural(
                merge.products_moved,
                "карточка переехала",
                "карточки переехали",
                "карточек переехало",
              )
            : "Товаров не было"}
          {". "}
          {merge.performed_by}
          {merge.performed_at
            ? `, ${new Date(merge.performed_at).toLocaleDateString("ru-RU")}`
            : ""}
        </p>
        {merge.import_mappings_pending ? (
          <p className="text-xs text-amber-700">
            {merge.import_mappings_status === "failed"
              ? "Папки поставщиков остались на целевой категории: импортёр не ответил на откат."
              : canRetry
                ? "Папки поставщиков остались на целевой категории: объединение перенесло их уже после отката."
                : "Папки поставщиков остались на целевой категории, и вернуть их автоматически нельзя."}{" "}
            Пока они там, ближайший импорт снова уведёт туда товары.
          </p>
        ) : merge.import_mappings_known === false ? (
          <p className="text-xs text-amber-700">
            Папки поставщиков откат не вернёт: сервер не знает, какие из них двигало это
            объединение. После отката проверьте сопоставление папок вручную.
          </p>
        ) : null}
      </div>

      {onResolveFolders ? (
        // Надпись идёт от того, что кнопка правда сделает, и это решает сервер
        // (`import_mappings_can_retry`), а не статус строки: у `failed` цель
        // могла исчезнуть уже после отката, и тогда возврата не будет —
        // останется отметка, что человек разобрался сам. Пока поля нет
        // (api-server прошлой сборки, фронт поднимается раньше него), работает
        // прежнее правило по статусу: оно ошибается реже, чем «всегда нет».
        <button
          type="button"
          onClick={() => onResolveFolders(merge)}
          disabled={resolving}
          className="flex h-10 shrink-0 items-center gap-1.5 rounded-lg border border-amber-300 bg-white px-4 text-sm font-bold text-amber-800 transition-colors hover:bg-amber-50 disabled:cursor-not-allowed disabled:opacity-60"
        >
          <span className="material-symbols-outlined text-lg">
            {canRetry ? "refresh" : "done"}
          </span>
          {canRetry ? "Вернуть папки" : "Отметить решённым"}
        </button>
      ) : null}

      {onRevert ? (
        <button
          type="button"
          onClick={() => onRevert(merge)}
          className="flex h-10 shrink-0 items-center gap-1.5 rounded-lg border border-[#d1d5db] bg-white px-4 text-sm font-bold text-gray-700 transition-colors hover:bg-gray-50"
        >
          <span className="material-symbols-outlined text-lg">undo</span>
          Откатить
        </button>
      ) : null}
    </div>
  );
}

export function MergesPanel({
  merges,
  pendingFolders,
  onResolveFolders,
  resolving,
  failed,
  onRetry,
  onRevert,
}: Props) {
  // Блок с застрявшими папками строится до всех ранних возвратов и живёт рядом
  // с ними. Списки грузятся независимо ровно затем, чтобы сбой одного не уносил
  // другой, и прятать единственный след неудачного возврата за ошибкой
  // соседнего запроса нельзя.
  const pending =
    pendingFolders.length === 0 ? null : (
      <div className="flex flex-col gap-3">
        <p className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm leading-relaxed text-amber-900">
          Эти объединения откачены, но папки поставщиков остались на целевой категории.
          Пока они там, ближайший импорт снова уведёт туда товары. Кнопка вернёт папки, а
          там, где вернуть их нечем, — снимет предупреждение после ручной правки.
        </p>
        {pendingFolders.map((merge) => (
          <MergeRow
            key={`pending-${merge.id}`}
            merge={merge}
            onResolveFolders={onResolveFolders}
            resolving={resolving !== null}
          />
        ))}
      </div>
    );

  if (failed) {
    return (
      <div className="flex flex-col gap-6">
        {pending}
        <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
        <span className="material-symbols-outlined text-5xl text-red-400">error_outline</span>
        <div className="flex flex-col gap-1">
          <p className="font-semibold text-neutral-text">Не удалось загрузить объединения</p>
          <p className="text-sm text-neutral-text-secondary">
            Это не значит, что их нет. Попробуйте ещё раз.
          </p>
        </div>
        <button
          type="button"
          onClick={onRetry}
          className="flex items-center gap-2 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
        >
          <span className="material-symbols-outlined text-lg">refresh</span>
          Повторить
        </button>
        </div>
      </div>
    );
  }

  if (merges === null) {
    return (
      <div className="flex flex-col gap-6">
        {pending}
        <div className="flex flex-col gap-3">
          {Array.from({ length: 3 }, (_, index) => (
            <div
              key={index}
              className="flex animate-pulse items-center gap-4 rounded-xl border border-gray-100 bg-white p-5 shadow-sm"
            >
              <div className="size-10 shrink-0 rounded-lg bg-gray-200" />
              <div className="flex-1 space-y-2">
                <div className="h-4 w-1/3 rounded bg-gray-200" />
                <div className="h-3 w-1/4 rounded bg-gray-200" />
              </div>
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (merges.length === 0) {
    return (
      <div className="flex flex-col gap-6">
        {pending}
        <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
          <span className="material-symbols-outlined text-5xl text-gray-300">history</span>
          <div className="flex flex-col gap-1">
            <p className="font-semibold text-neutral-text">Объединённых категорий нет</p>
            <p className="text-sm text-neutral-text-secondary">
              Здесь появятся категории, объединённые с другими. В дереве их уже нет.
            </p>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-6">
      {pending}

      <div className="flex flex-col gap-3">
        <p className="rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-3 text-sm leading-relaxed text-amber-900">
          Этих категорий в каталоге больше нет, а их товары переехали в другие разделы.
          Откат вернёт и категорию, и товары.
        </p>

        {merges.map((merge) => (
          <MergeRow key={merge.id} merge={merge} onRevert={onRevert} />
        ))}

        <p className="px-1 text-xs text-neutral-text-secondary">
          Всего объединений: {num(merges.length)}.
        </p>
      </div>
    </div>
  );
}
