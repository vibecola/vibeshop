"use client";

import { findNameHolders } from "@/lib/admin-categories-logic";
import { pathOf, type AdminCategory, type CategorySuggestion } from "@/lib/admin-categories";

/**
 * Кто уже носит набранное имя.
 *
 * Один блок на обе формы, где имя вводят: обычную форму категории и «Создать
 * вместо предложенной». Двумя копиями это разъехалось бы на первой же правке
 * формулировки.
 *
 * Показывается по ходу ввода, а не после отказа. Отказ сервера называет только
 * само имя, и найти держателя по нему было нечем: ожидающее предложение чужой
 * компании в дереве не видно, а поиска по вкладке «Предложенные» нет. Именно
 * так в каталоге появились «клей», «наклейки» и «лепной декор» со строчной
 * буквы.
 *
 * Про надгробия объединения блок молчит: в браузер они не приезжают вовсе.
 */

type Props = {
  name: string;
  categories: AdminCategory[];
  suggestions: CategorySuggestion[];
  /** Своё же имя не конфликт: сама категория или отклоняемое предложение. */
  ignoreIds?: number[];
};

export function NameHolderNotice({ name, categories, suggestions, ignoreIds }: Props) {
  const holders = findNameHolders(name, categories, suggestions, ignoreIds);
  if (holders.length === 0) return null;

  return (
    <div className="flex flex-col gap-1.5 rounded-lg bg-amber-50 px-3 py-2.5 text-sm text-amber-900">
      <p className="flex items-start gap-1.5 font-semibold">
        <span className="material-symbols-outlined shrink-0 text-base">warning</span>
        Такое имя уже есть в каталоге
      </p>

      <ul className="flex flex-col gap-1 pl-6">
        {holders.map((holder) => (
          <li key={`${holder.kind}-${holder.id}`}>
            {holder.kind === "category" ? (
              <>
                Категория «{holder.name}»:{" "}
                {pathOf(categories, holder.id) || "корень каталога"}.
              </>
            ) : (
              <>
                Предложение «{holder.name}» ждёт проверки. Прислала{" "}
                {holder.company || "неизвестная компания"}
                {holder.createdAt
                  ? `, ${new Date(holder.createdAt).toLocaleDateString("ru-RU")}`
                  : ""}
                . Найдёте её во вкладке «Предложенные».
              </>
            )}
          </li>
        ))}
      </ul>

      <p className="pl-6 text-xs text-amber-800">
        Проверьте, не дубль ли это. Такое имя сервер не пропустит, регистр букв
        он не различает.
      </p>
    </div>
  );
}
