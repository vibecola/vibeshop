import type { Position, RetentionCurve } from "@/lib/analytics";
import { DASH, num, pct } from "@/lib/format";
import { Card } from "./Card";
import { RetentionCurveChart } from "./RetentionCurveChart";

/**
 * Мелкие блоки страниц отдельного объекта: плитки чисел, сравнение со средним
 * по остальным объектам, средняя позиция и кривая удержания.
 *
 * Все они живут по одному правилу: прочерк вместо нуля там, где сервер прислал
 * `null`. `null` здесь означает «посчитать не из чего» (мало показов, позиций
 * не присылали), и нарисовать на этом месте 0% значило бы соврать ровно там,
 * куда человек смотрит в первую очередь.
 */

export type Stat = {
  key: string;
  label: string;
  value: string;
  hint?: string;
  tone?: "muted" | "accent";
};

export function StatGrid({ cells }: { cells: Stat[] }) {
  // Колонки от числа плиток, а не зашитые четыре: у карточки на три числа
  // последняя четверть оставалась пустой, и блок читался как недорисованный.
  // То же правило, что у чипов в `DetailHero`.
  const columns = cells.length === 3 ? "sm:grid-cols-3" : "sm:grid-cols-4";

  return (
    <div className={`grid grid-cols-2 gap-4 ${columns}`}>
      {cells.map((cell) => (
        <div key={cell.key} className="rounded-lg bg-[#f9fafb] p-4">
          <p className="text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">
            {cell.label}
          </p>
          <p
            className={`mt-1.5 text-2xl font-bold ${
              cell.tone === "muted"
                ? "text-[#9aa7b4]"
                : cell.tone === "accent"
                  ? "text-primary"
                  : "text-neutral-text"
            }`}
          >
            {cell.value}
          </p>
          {cell.hint ? (
            <p className="mt-1 text-xs leading-snug text-neutral-text-secondary">
              {cell.hint}
            </p>
          ) : null}
        </div>
      ))}
    </div>
  );
}

/**
 * «У вас X, в среднем по каталогу Y» — за ТОТ ЖЕ период.
 *
 * Сравнение с «вообще за всё время» врало бы на любой сезонности, поэтому
 * период у обоих чисел один. Если у одного из них нет знаменателя, строка
 * показывает прочерк, а не «на 100% лучше».
 */
export function CompareRow({
  label,
  own,
  average,
  /** Больше — лучше? У позиции в выдаче наоборот: первая строка лучше десятой. */
  higherIsBetter = true,
  format = (value: number) => pct(value) ?? DASH,
}: {
  label: string;
  own: number | null;
  average: number | null;
  higherIsBetter?: boolean;
  format?: (value: number) => string;
}) {
  const known = own !== null && average !== null;
  const better = known && (higherIsBetter ? own >= average : own <= average);

  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-[#f6f7f8] pb-2.5 last:border-0 last:pb-0">
      <div className="min-w-0">
        <p className="text-sm font-bold text-neutral-text">{label}</p>
        <p className="mt-0.5 text-xs text-neutral-text-secondary">
          {average !== null
            ? `по каталогу ${format(average)}`
            : "по каталогу считать не из чего"}
        </p>
      </div>
      <span
        className={`whitespace-nowrap text-lg font-bold ${
          own === null
            ? "text-[#9aa7b4]"
            : known
              ? better
                ? "text-[#1d7a4f]"
                : "text-[#c2410c]"
              : "text-neutral-text"
        }`}
      >
        {own === null ? DASH : format(own)}
      </span>
    </div>
  );
}

/**
 * Место карточки в списке, когда её показали.
 *
 * Одно число вместо строки сравнения: сравнение со средним по остальным
 * объектам стояло тут раньше и путало, потому что называлось «Средняя позиция»
 * внутри блока «Место в выдаче» и читалось как второй, другой показатель.
 *
 * Знаменатель обязан быть на экране рядом с числом: место приходит не со всеми
 * показами (в подборке «похожие» и в пуше списка нет вовсе), и «место 5» против
 * «место 5, посчитанное по двум показам из тысячи» это разные утверждения.
 */
export function PositionPanel({ position }: { position: Position }) {
  // Прочерк прочерку рознь, и три состояния ниже это три разные причины его
  // увидеть. «Показов не было» и «показы были, но места не прислали» разные
  // факты, и второй из них про то, что метрика собирается не отовсюду, а не про
  // то, что блок нарисован для красоты: место реально едет из приложения в
  // `attributes.position` и складывается в `position_sum`.
  const state: "no-impressions" | "no-position" | "has-position" =
    position.events_total === 0
      ? "no-impressions"
      : position.events_with_position === 0
        ? "no-position"
        : "has-position";

  return (
    <Card
      title="Место в выдаче"
      hint="Какой по счёту стояла карточка в списке, когда её показали. Чем меньше число, тем выше её видят."
    >
      {/* Число или прочерк стоят всегда и на одном месте во всех карточках
          раздела. Спрятанное значение читается как поломка вёрстки, прочерк
          читается как ответ, а строка под ним говорит, почему он там. */}
      <div className="mt-4 flex items-baseline gap-3">
        <span
          className={`text-[32px] font-bold leading-none ${
            state === "has-position" && position.average !== null
              ? "text-neutral-text"
              : "text-[#9aa7b4]"
          }`}
        >
          {state === "has-position" && position.average !== null
            ? position.average.toLocaleString("ru-RU")
            : DASH}
        </span>
        <span className="text-[13px] font-bold text-neutral-text-secondary">
          в среднем
        </span>
      </div>

      <p className="mt-2 text-[12.5px] leading-relaxed text-neutral-text-secondary">
        {state === "has-position" ? (
          <>
            Посчитано по {num(position.events_with_position)} показам из{" "}
            {num(position.events_total)}, это{" "}
            {pct(position.events_with_position / position.events_total)}. У
            остальных показов места нет: в подборке «похожие» списка не бывает,
            а старые сборки приложения место не присылают.
          </>
        ) : state === "no-impressions" ? (
          "За период карточку не показывали, поэтому и места у неё нет."
        ) : (
          "Показы были, но место не пришло ни разу: приложение отправляет его не отовсюду. Появится по мере обновления приложения у покупателей. Прочерк здесь не первое место и не ноль."
        )}
      </p>
    </Card>
  );
}

/**
 * Досматриваемость ролика.
 *
 * Числа накопительные: «половина» значит «дошёл до середины и дальше», поэтому
 * ряд не растёт. Знаменатель у всех один — засчитанные просмотры. Саму кривую
 * рисует `RetentionCurveChart`: она общая с отчётом по контенту, и вторая копия
 * разошлась бы с первой на первой правке подписей.
 */
export function RetentionPanel({ curve }: { curve: RetentionCurve }) {
  if (!curve.base || !curve.points.length) {
    return (
      <Card
        title="Досматриваемость"
        hint="Докуда зрители досматривают ролик."
      >
        <p className="mt-4 text-[13px] leading-relaxed text-neutral-text-secondary">
          За период не набралось засчитанных просмотров, поэтому считать
          проценты не от чего.
        </p>
      </Card>
    );
  }

  return (
    <Card
      title="Досматриваемость"
      hint="Где зрители бросают ролик. Считаем от засчитанных просмотров, одинаково для всех отметок."
    >
      <RetentionCurveChart
        curve={curve}
        baseLabel="засчитанных просмотров"
        audience="зрителей"
      />
    </Card>
  );
}
