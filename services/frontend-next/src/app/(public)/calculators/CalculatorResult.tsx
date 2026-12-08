import { blockerMessage, type CalcOutcome } from "@/lib/calculators";

/**
 * Ответ калькулятора: с какими данными посчитано, число, «Как посчитано»,
 * допущения и оговорки.
 *
 * Без хуков намеренно: этот же компонент рисует сервер по параметрам адреса
 * (ответ виден в HTML без JavaScript — так его читают краулеры и ИИ-агенты) и
 * форма в браузере после каждого ввода. Две разметки ответа разошлись бы.
 *
 * Строка «Посчитано для» не дублирует форму: пересказ страницы в текст (так её
 * читает большинство агентов) теряет значения полей, и без неё ответ не к чему
 * привязать.
 */
export function CalculatorResult({
  outcome,
  inputSummary,
  assumptions,
  errorLabels,
}: {
  outcome: CalcOutcome;
  /** `describeInput`: пусто, пока ничего не введено. */
  inputSummary: string;
  assumptions: string[];
  /** Подписи полей с ошибкой, для сообщения «исправьте». */
  errorLabels: string[];
}) {
  return (
    <div className="flex flex-col gap-4">
      {!outcome.ok ? (
        <div
          className={`rounded-xl px-4 py-4 text-base leading-normal ${
            outcome.blocker === "invalidInput"
              ? "border border-[#f3c9a8] bg-[#fff7f0]"
              : "bg-[#f4f6f8] text-neutral-text-secondary"
          }`}
        >
          <p>{blockerMessage(outcome, "person")}</p>
          {outcome.blocker === "invalidInput" && errorLabels.length > 0 && (
            <p className="mt-1 text-sm font-bold">{errorLabels.join(", ")}</p>
          )}
        </div>
      ) : (
        <>
          <div>
            <p className="text-sm font-bold text-neutral-text-secondary">
              {outcome.mode === "exact" ? "Нужно купить" : "Площадь для расчёта"}
            </p>
            <p
              className="mt-1 text-[32px] font-bold leading-tight tracking-[-0.02em] text-primary md:text-[40px]"
              data-calculator-summary
            >
              {outcome.summary}
            </p>
            {inputSummary && (
              <p className="mt-1.5 text-sm leading-normal text-neutral-text-secondary">
                Посчитано для: {inputSummary.charAt(0).toLowerCase() + inputSummary.slice(1)}.
              </p>
            )}
          </div>

          <div>
            <h3 className="mb-2 text-base font-bold">Как посчитано</h3>
            <dl className="divide-y divide-[#eef0f2] rounded-xl border border-neutral-border bg-white">
              {outcome.breakdown.map((line) => (
                <div
                  key={line.label}
                  className={`flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 px-4 py-2.5 ${
                    line.total ? "bg-[#f3faf6]" : ""
                  }`}
                >
                  <dt className={`text-sm ${line.total ? "font-bold" : "text-neutral-text-secondary"}`}>
                    {line.label}
                  </dt>
                  <dd className={`text-right text-sm ${line.total ? "font-bold" : ""}`}>{line.value}</dd>
                </div>
              ))}
            </dl>
          </div>

          {assumptions.length > 0 && (
            <div className="rounded-lg border border-dashed border-neutral-border px-3 py-2 text-sm leading-normal">
              <p className="font-bold">Взято по умолчанию</p>
              <ul className="mt-0.5 list-disc pl-5 text-neutral-text-secondary">
                {assumptions.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </div>
          )}

          {outcome.notes.length > 0 && (
            <ul className="flex flex-col gap-2 text-sm leading-normal text-neutral-text-secondary">
              {outcome.notes.map((note) => (
                <li key={note} className="rounded-lg bg-[#f7f8fa] px-3 py-2">
                  {note}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}
