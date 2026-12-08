"use client";

import type { FunnelStep } from "@/lib/analytics";
import { money, num, pct } from "@/lib/format";
import { Card } from "./Card";
import { useAnalyticsScope } from "./scope";

/**
 * Путь от показа товара до заказа.
 *
 * Ширина полосы — доля от ПРЕДЫДУЩЕГО шага, а не от первого. Воронка «в
 * масштабе» выглядит убедительнее, но отвечает на вопрос, который и так виден
 * числами; здесь важно другое — где именно теряют людей, а это доля перехода.
 * Поэтому первый шаг всегда полный, а остальные показывают свой процент.
 *
 * Прочерк вместо полосы, когда доли нет, — обязателен: нулевая полоса
 * читалась бы как «никто не дошёл», хотя означает «считать не из чего».
 */

/** Подписи под шагами. Сервер присылает короткие label'ы — что они значат, объясняем здесь. */
const NOTES: Record<string, string> = {
  card_impressions:
    "Сколько раз карточки ваших товаров попались людям на глаза. Это ещё не интерес, товар просто увидели.",
  views: "из тех, кто увидел, зашли внутрь карточки",
  add_to_cart: "из тех, кто открыл карточку, добавили товар в корзину",
  checkout_started: "из тех, кто положил в корзину, перешли к оформлению",
  // Шага «заказы» здесь нет: сервер его больше не присылает. Числа воронки
  // считаются по событиям приложения, а заказы лежат в своей таблице вместе с
  // вебом и правками менеджера — долей перехода это быть не может.
};

/** Ниже этой доли шаг подсвечивается: узкое место видно глазом, а не вычитанием. */
const WEAK_RATE = 0.05;

export function Funnel({
  steps,
  orders,
}: {
  steps: FunnelStep[];
  orders: { count: number; total_kopecks: number } | null | undefined;
}) {
  const { links } = useAnalyticsScope();

  return (
    <Card
      title="Путь до заказа"
      hint="Длина полосы показывает, сколько людей дошло с прошлого шага. Прочерк значит, что данных для процента пока мало."
    >
      <div className="mt-5 flex flex-col gap-3.5">
        {steps.map((step, index) => {
          const rate = step.rate_from_previous;
          const first = index === 0;
          // Минимум 1.2%, иначе доля вроде 0,3% рисуется пустотой и шаг
          // выглядит отсутствующим, а не маленьким.
          const width = first ? 100 : rate === null ? 0 : Math.max(rate * 100, 1.2);
          const weak = rate !== null && rate < WEAK_RATE;

          return (
            <div key={step.key}>
              <div className="flex items-baseline justify-between gap-3">
                <span className="text-sm font-bold text-neutral-text">
                  {step.label}
                </span>
                <span className="text-lg font-bold text-neutral-text">
                  {num(step.value)}
                </span>
              </div>
              <div className="mt-1.5 h-2.5 overflow-hidden rounded-full bg-[#f0f2f4]">
                <div
                  className={`h-full rounded-full transition-[width] duration-drift ${
                    first ? "bg-[#c7d3de]" : weak ? "bg-[#e5a13b]" : "bg-primary"
                  }`}
                  style={{ width: `${width}%` }}
                />
              </div>
              <p className="mt-1.5 text-[12.5px] leading-snug text-neutral-text-secondary">
                {first
                  ? NOTES[step.key]
                  : rate === null
                    ? "Считать не от чего: на прошлом шаге слишком мало событий."
                    : `${pct(rate)} ${NOTES[step.key] ?? ""}`}
              </p>
            </div>
          );
        })}
      </div>

      {steps.some(
        (step, index) =>
          index > 0 &&
          step.rate_from_previous !== null &&
          step.rate_from_previous < WEAK_RATE,
      ) ? (
        <p className="mt-4 text-[12.5px] leading-relaxed text-neutral-text-secondary">
          Оранжевым отмечены шаги, где до следующего доходит меньше пяти человек
          из ста. Обычно там и теряют больше всего.
        </p>
      ) : null}

      {/* Заказы отдельной строкой под воронкой, а не последним шагом: они
          приходят из таблицы заказов, а не из аналитики, и видят разное — здесь
          есть веб, отмены и правки менеджером, которых аналитика не видит.
          Раньше это же число стояло ещё и шагом воронки, и два одинаковых числа
          под разными подписями в трёх сантиметрах друг от друга читались как
          два разных показателя, которые почему-то совпали. */}
      <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-[#f0f2f4] pt-4">
        <div>
          <p className="text-sm font-bold text-neutral-text">
            Заказы за период: {num(orders?.count)} на {money(orders?.total_kopecks)}
          </p>
          <p className="mt-1 text-[12.5px] text-neutral-text-secondary">
            Считаем по вашим заказам, а не по действиям в приложении. Сюда
            попадают заказы с сайта, правки и отмены. Поэтому в шаги выше они
            не входят.
          </p>
        </div>
        {links.orders ? (
          <a
            href={links.orders}
            className="whitespace-nowrap text-[13px] font-bold text-primary hover:text-primary-dark"
          >
            Открыть заказы →
          </a>
        ) : null}
      </div>
    </Card>
  );
}
