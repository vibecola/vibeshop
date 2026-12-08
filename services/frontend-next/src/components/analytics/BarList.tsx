import { num, pct } from "@/lib/format";

/**
 * Список с полосками — разрез одного числа по значениям.
 *
 * Ширина полосы и процент рядом считаются ОТ ОДНОГО ЗНАМЕНАТЕЛЯ — от суммы
 * строк. Раньше ширина шла от максимума, а процент от суммы: верхняя строка
 * всегда была залита на всю ширину и подписана, например, «42%». Аналитик
 * прочитает это как «здесь своя шкала», а поставщик и дизайнер читают полосу на
 * всю ширину как «это всё» — и получают на экране противоречие с числом, к
 * которому полоса пририсована.
 *
 * Цена решения: там, где значений много, все полосы короткие. Это правда про
 * данные, а не про вёрстку, и порядок строк по убыванию отвечает «кто здесь
 * главный» и без длины.
 */

export type BarRow = {
  key: string;
  label: string;
  value: number;
  /**
   * Нажатие по строке. Задано — строка становится кнопкой и получает отклик на
   * наведение; не задано (обычный случай на аналитике) — это просто разрез, и
   * нажимать в нём не на что.
   *
   * Появилось для заказов площадки: там строка разреза это компания, и
   * следующий шаг после «кто принимает заказы» — «покажи только её». Отдельный
   * ряд кнопок под теми же названиями был второй копией того же списка.
   */
  onSelect?: () => void;
  /** Строка уже выбрана: её отбор стоит. */
  selected?: boolean;
  /**
   * Значок слева от подписи. Нужен ровно там, где значение разреза — чужой
   * логотип (iOS, Android): такого знака нет и не может быть в Material
   * Symbols, поэтому строку рисует не имя иконки, а готовый элемент.
   */
  icon?: React.ReactNode;
};

export function BarList({
  rows,
  empty = "За этот период событий не было.",
}: {
  rows: BarRow[];
  empty?: string;
}) {
  if (!rows.length) {
    return (
      <p className="text-[13px] leading-relaxed text-neutral-text-secondary">
        {empty}
      </p>
    );
  }

  // Знаменатель один на полосу и на процент. Минимум единица: пустой список сюда
  // не доходит, но делить на ноль всё равно нечем.
  const total = Math.max(
    rows.reduce((sum, row) => sum + row.value, 0),
    1,
  );

  return (
    <div className="flex flex-col gap-2.5">
      {rows.map((row) => {
        const body = (
          <>
            <div className="flex items-baseline justify-between gap-3">
              <span className="flex min-w-0 items-baseline gap-1.5 truncate text-[13.5px] font-bold text-neutral-text">
                {row.icon ? (
                  <span className="inline-flex size-[15px] shrink-0 translate-y-0.5 items-center justify-center text-neutral-text-secondary">
                    {row.icon}
                  </span>
                ) : null}
                <span className="truncate">{row.label}</span>
              </span>
              <span className="shrink-0 text-[13.5px] font-bold text-neutral-text-secondary">
                {num(row.value)} · {pct(row.value / total)}
              </span>
            </div>
            <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-[#f0f2f4]">
              <div
                className="h-full rounded-full bg-primary transition-[width] duration-drift"
                // Минимум 1.2%: доля вроде 0,3% иначе рисуется пустотой, и строка
                // выглядит отсутствующей, а не маленькой. То же правило, что у
                // шагов воронки.
                style={{ width: `${Math.max((row.value / total) * 100, 1.2)}%` }}
              />
            </div>
          </>
        );

        // Без обработчика строка остаётся тем, чем была: разрезом, в котором
        // нажимать не на что. Кнопка появляется только там, где за нажатием
        // правда что-то стоит.
        if (!row.onSelect) return <div key={row.key}>{body}</div>;

        return (
          <button
            key={row.key}
            type="button"
            aria-pressed={row.selected ?? false}
            onClick={row.onSelect}
            className={`-mx-2 w-[calc(100%+1rem)] rounded-lg px-2 py-1 text-left transition-colors ${
              row.selected ? "bg-primary/[0.06]" : "hover:bg-[#f9fafb]"
            }`}
          >
            {body}
          </button>
        );
      })}
    </div>
  );
}
