"use client";

import { usePhone } from "@/components/cabinet/usePhone";
import {
  HUNG_MAX_HOURS,
  HUNG_MIN_HOURS,
  HUNG_STEP_HOURS,
  opLabel,
  type OperationKind,
  type ProblemCheck,
  type ProblemGroup,
  type ProblemRow,
  type ProblemsResponse,
} from "@/lib/admin-payments";

/**
 * Автоматические проверки денег.
 *
 * Всё содержимое приезжает с сервера: заголовки групп, описания проверок и
 * строки считает `AdminPaymentsService.problems`. Своих названий у экрана нет
 * намеренно — проверка добавляется одним местом, а не двумя.
 *
 * Чинить можно только расхождение баланса: у остальных проверок чинить нечего,
 * поэтому кнопка есть ровно у `balance_mismatch`.
 *
 * На телефоне строка проверки — карточка: номер, заголовок, метрика, шеврон и
 * «Синхронизировать» в одну строку на 320px оставляли заголовку ноль пикселей.
 */

type Props = {
  state: "loading" | "ready" | "error";
  data: ProblemsResponse | null;
  threshold: number;
  onThreshold: (hours: number) => void;
  onOpen: (kind: OperationKind, id: number) => void;
  onSync: (accountId: number) => void;
  onRetry: () => void;
};

export function ProblemsTab({
  state,
  data,
  threshold,
  onThreshold,
  onOpen,
  onSync,
  onRetry,
}: Props) {
  const phone = usePhone();
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <p className="max-w-hint text-sm leading-relaxed text-neutral-text-secondary">
          Все автоматические проверки денег: баланс и книга, застрявшие платежи, аномалии и
          фрод. Считаются в момент запроса. Это снимок «как сейчас», а не список задач:
          проблема исчезнет сама, когда перестанет выполняться условие.
        </p>

        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-neutral-border bg-white py-1.5 pl-3 pr-2">
          <span className="text-xs font-semibold text-neutral-text-secondary">
            Порог «зависших»
          </span>
          <StepButton
            icon="remove"
            label="Уменьшить порог"
            disabled={threshold <= HUNG_MIN_HOURS}
            onClick={() => onThreshold(Math.max(HUNG_MIN_HOURS, threshold - HUNG_STEP_HOURS))}
          />
          <span className="min-w-[52px] text-center text-sm font-bold text-neutral-text">
            {threshold} ч
          </span>
          <StepButton
            icon="add"
            label="Увеличить порог"
            disabled={threshold >= HUNG_MAX_HOURS}
            onClick={() => onThreshold(Math.min(HUNG_MAX_HOURS, threshold + HUNG_STEP_HOURS))}
          />
        </div>
      </div>

      {state === "loading" ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-40 animate-pulse rounded-2xl bg-gray-100" />
          ))}
        </div>
      ) : null}

      {state === "error" ? (
        <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-neutral-border bg-white py-14 text-center">
          <span className="material-symbols-outlined text-[52px] text-error-text">cloud_off</span>
          <p className="text-base font-bold text-neutral-text">Не удалось выполнить проверки</p>
          <button
            type="button"
            onClick={onRetry}
            className="text-sm font-bold text-primary transition-colors hover:text-primary-dark"
          >
            Повторить
          </button>
        </div>
      ) : null}

      {state === "ready" && data ? (
        <div className="flex flex-col gap-6">
          {data.groups.map((group) => (
            <Group key={group.key} group={group} phone={phone} onOpen={onOpen} onSync={onSync} />
          ))}
        </div>
      ) : null}
    </div>
  );
}

function StepButton({
  icon,
  label,
  disabled,
  onClick,
}: {
  icon: string;
  label: string;
  disabled: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      disabled={disabled}
      onClick={onClick}
      className="inline-flex size-10 items-center justify-center rounded-md border border-neutral-border bg-gray-50 text-neutral-text-secondary transition-colors hover:bg-[#f0f2f4] disabled:opacity-40 md:size-7"
    >
      <span className="material-symbols-outlined text-lg">{icon}</span>
    </button>
  );
}

function Group({
  group,
  phone,
  onOpen,
  onSync,
}: {
  group: ProblemGroup;
  phone: boolean;
  onOpen: (kind: OperationKind, id: number) => void;
  onSync: (accountId: number) => void;
}) {
  const calm = group.count === 0;
  return (
    <section className="flex flex-col gap-3">
      <div className="flex items-center gap-2.5">
        <h2 className="text-base font-bold text-neutral-text">{group.title}</h2>
        <span
          className={`inline-flex h-[22px] min-w-[22px] items-center justify-center rounded-full px-2 text-xs font-bold ${
            calm ? "bg-emerald-100 text-emerald-700" : "bg-red-100 text-red-700"
          }`}
        >
          {group.count}
        </span>
        <div className="h-px flex-1 bg-neutral-border" />
      </div>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {group.checks.map((check) => (
          <Check key={check.key} check={check} phone={phone} onOpen={onOpen} onSync={onSync} />
        ))}
      </div>
    </section>
  );
}

function Check({
  check,
  phone,
  onOpen,
  onSync,
}: {
  check: ProblemCheck;
  phone: boolean;
  onOpen: (kind: OperationKind, id: number) => void;
  onSync: (accountId: number) => void;
}) {
  const calm = check.count === 0;

  return (
    <div
      className={`flex flex-col overflow-hidden rounded-2xl border bg-white shadow-sm ${
        calm ? "border-emerald-200" : "border-red-200"
      }`}
    >
      <div className="flex items-start gap-3 p-4">
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-[15px] font-bold text-neutral-text">{check.title}</h3>
            <span
              className={`inline-flex h-[26px] min-w-[26px] shrink-0 items-center justify-center rounded-full px-2 text-sm font-bold ${
                calm ? "bg-emerald-100 text-emerald-700" : "bg-red-100 text-red-700"
              }`}
            >
              {check.count}
            </span>
          </div>
          <p className="mt-1 text-[12.5px] leading-relaxed text-neutral-text-secondary">
            {check.description}
          </p>
        </div>
      </div>

      {calm ? (
        <div className="flex items-center gap-2 border-t border-neutral-border bg-emerald-50/50 px-4 py-3.5 text-[13px] font-semibold text-emerald-700">
          <span className="material-symbols-outlined text-lg">check_circle</span>
          Проблем нет: это хорошая новость
        </div>
      ) : (
        <div className="border-t border-neutral-border px-2 pb-2.5 pt-1.5">
          {check.rows.map((row, index) => (
            <Row
              key={`${row.kind ?? "none"}-${row.id ?? index}`}
              row={row}
              checkKey={check.key}
              phone={phone}
              onOpen={onOpen}
              onSync={onSync}
            />
          ))}
          {check.more > 0 ? (
            <p className="px-2.5 pt-1.5 text-xs font-semibold text-gray-400">
              и ещё {check.more}
            </p>
          ) : null}
        </div>
      )}
    </div>
  );
}

function Row({
  row,
  checkKey,
  phone,
  onOpen,
  onSync,
}: {
  row: ProblemRow;
  checkKey: string;
  phone: boolean;
  onOpen: (kind: OperationKind, id: number) => void;
  onSync: (accountId: number) => void;
}) {
  const clickable = Boolean(row.kind && row.id);
  const metricColor = row.tone === "warning" ? "text-amber-700" : "text-red-700";
  // Чинить расхождение можно прямо отсюда: это тот самый список, ради которого
  // в раздел и заходят. У остальных проверок чинить нечего.
  const canSync = checkKey === "balance_mismatch" && row.account_id !== null;

  if (phone) {
    // Заголовок на своей строке, метрика и номер операции — подписью под ним,
    // кнопка — во всю ширину внизу: в одну строку на 320px это не помещается.
    const card = (
      <>
        <span className="min-w-0 flex-1">
          <span className="line-clamp-2 break-words text-[13px] font-semibold text-neutral-text">
            {row.title}
          </span>
          <span className="mt-0.5 block break-words text-[11.5px] text-gray-400">
            {row.metric ? <span className={`font-bold ${metricColor}`}>{row.metric}</span> : null}
            {row.metric && clickable ? " · " : null}
            {clickable ? <span className="font-mono font-bold text-primary">{opLabel(row)}</span> : null}
            {row.subtitle ? (
              <>
                {row.metric || clickable ? " · " : null}
                {row.subtitle}
              </>
            ) : null}
          </span>
        </span>
        {clickable ? (
          <span className="material-symbols-outlined shrink-0 self-center text-lg text-gray-300">
            chevron_right
          </span>
        ) : null}
      </>
    );
    return (
      <div className="flex flex-col gap-2 rounded-lg px-2.5 py-2">
        {clickable ? (
          <button
            type="button"
            onClick={() => onOpen(row.kind as OperationKind, row.id as number)}
            className="flex min-h-11 w-full items-start gap-2 rounded-lg text-left transition-colors active:bg-gray-50"
          >
            {card}
          </button>
        ) : (
          <div className="flex min-h-11 w-full items-start gap-2">{card}</div>
        )}
        {canSync ? (
          <button
            type="button"
            onClick={() => onSync(row.account_id as number)}
            className="inline-flex h-10 w-full items-center justify-center gap-1.5 rounded-lg border border-primary text-[13px] font-bold text-primary transition-colors active:bg-primary/5"
          >
            <span className="material-symbols-outlined text-base">sync_alt</span>
            Синхронизировать
          </button>
        ) : null}
      </div>
    );
  }

  const body = (
    <>
      {clickable ? (
        <span className="w-24 shrink-0 truncate font-mono text-xs font-bold text-primary">
          {opLabel(row)}
        </span>
      ) : null}
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[13px] font-semibold text-neutral-text">
          {row.title}
        </span>
        <span className="block truncate text-[11.5px] text-gray-400">{row.subtitle}</span>
      </span>
      {row.metric ? (
        <span className={`shrink-0 whitespace-nowrap text-[13px] font-bold ${metricColor}`}>
          {row.metric}
        </span>
      ) : null}
    </>
  );

  return (
    <div className="flex items-center gap-2.5 rounded-lg px-2.5 py-2">
      {clickable ? (
        <button
          type="button"
          onClick={() => onOpen(row.kind as OperationKind, row.id as number)}
          className="flex min-w-0 flex-1 items-center gap-2.5 rounded-lg text-left transition-colors hover:bg-gray-50"
        >
          {body}
          <span className="material-symbols-outlined text-lg text-gray-300">chevron_right</span>
        </button>
      ) : (
        <div className="flex min-w-0 flex-1 items-center gap-2.5">{body}</div>
      )}

      {canSync ? (
        <button
          type="button"
          onClick={() => onSync(row.account_id as number)}
          title="Привести баланс к сумме транзакций"
          className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-primary px-2.5 py-1 text-[11.5px] font-bold text-primary transition-colors hover:bg-primary/5"
        >
          <span className="material-symbols-outlined text-[14px]">sync_alt</span>
          Синхронизировать
        </button>
      ) : null}
    </div>
  );
}
