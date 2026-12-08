"use client";

import { useCallback, useEffect, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { useToast } from "@/components/ui/Toast";
import {
  fetchOperation,
  JOB_STATUS_LABELS,
  opLabel,
  orderNumbers,
  PaymentsLocked,
  pollPayment,
  POLL_OUTCOMES,
  PROVIDER_LABELS,
  statusChip,
  statusLabel,
  TONE_CLASSES,
  type AdminOperationDetail,
  type OperationKind,
  type PollResponse,
} from "@/lib/admin-payments";
import { DASH, formatMoscow, moneyExact } from "@/lib/format";

import { useSyncBalance } from "./useSyncBalance";

/**
 * Карточка операции: банк, аккаунт, книга и баланс.
 *
 * Поверхность — общая шторка кабинета, а не свой выезжающий справа ящик.
 * В оригинале это был `<aside>` с собственным фоном, собственным Escape и
 * собственным замком прокрутки; ровно та вторая копия двери, от которой
 * `CLAUDE.md` предостерегает. Шторка даёт то же самое, включая подсчёт замка
 * прокрутки, когда поверх неё встаёт подтверждение синхронизации.
 *
 * Карточка перечитывается после каждого действия, меняющего данные: и опрос
 * банка, и синхронизация баланса меняют шапку, книгу и расхождение, а
 * досчитывать их здесь значило бы завести вторую копию правил сервера.
 */

type Props = {
  open: boolean;
  target: { kind: OperationKind; id: number } | null;
  onClose: () => void;
  onLocked: (message: string) => void;
  /** Данные ленты и проверок устарели: зачислили платёж или починили баланс. */
  onChanged: () => void;
};

export function OperationSheet({ open, target, onClose, onLocked, onChanged }: Props) {
  const toast = useToast();
  const syncBalanceWithConfirm = useSyncBalance(onLocked);

  const [op, setOp] = useState<AdminOperationDetail | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [polling, setPolling] = useState(false);
  const [pollResult, setPollResult] = useState<PollResponse | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    async (next: { kind: OperationKind; id: number }) => {
      setState("loading");
      try {
        setOp(await fetchOperation(next.kind, next.id));
        setState("ready");
      } catch (e) {
        if (e instanceof PaymentsLocked) {
          onLocked(e.message);
          onClose();
          return;
        }
        setState("error");
      }
    },
    [onClose, onLocked],
  );

  useEffect(() => {
    if (!open || !target) return;
    setPollResult(null);
    void load(target);
  }, [load, open, target]);

  const poll = useCallback(async () => {
    if (!op || polling) return;
    setPolling(true);
    try {
      const result = await pollPayment(op.id);
      setPollResult(result);
      // Статус мог измениться: перечитываем карточку, чтобы шапка, книга и
      // баланс показывали то же, что теперь в базе.
      setOp(await fetchOperation("payment", op.id));
      if (result.outcome === "credited") {
        toast("Банк подтвердил оплату, баланс зачислен.");
        onChanged();
      }
    } catch (e) {
      if (e instanceof PaymentsLocked) {
        onLocked(e.message);
        onClose();
        return;
      }
      toast(e instanceof Error ? e.message : "Не удалось опросить банк.", "error");
    } finally {
      setPolling(false);
    }
  }, [onChanged, onClose, onLocked, op, polling, toast]);

  const sync = useCallback(async () => {
    if (!op?.account) return;
    setBusy(true);
    try {
      if (!(await syncBalanceWithConfirm(op.account.id))) return;
      // Перечитываем карточку: баланс и расхождение в ней уже другие.
      setOp(await fetchOperation(op.kind, op.id));
      onChanged();
    } catch (e) {
      if (e instanceof PaymentsLocked) {
        onLocked(e.message);
        onClose();
        return;
      }
      toast(e instanceof Error ? e.message : "Не удалось перечитать карточку.", "error");
    } finally {
      setBusy(false);
    }
  }, [onChanged, onClose, onLocked, op, syncBalanceWithConfirm, toast]);

  const debit = op?.direction === "debit";
  const payment = op?.kind === "payment";
  const sign = debit ? "−" : "+";
  const account = op?.account ?? null;
  // Расхождение считается только при живом аккаунте: у осиротевшей записи
  // баланса не существует, и «расхождение» превратилось бы в саму книгу.
  const delta = account && op ? account.balance - op.ledger_total : 0;
  // Опрос доступен только платежам в pending: у финальных статусов спрашивать
  // нечего, а списание — внутренняя операция, банк её не знает.
  const canPoll = Boolean(payment && op?.status === "pending");

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      dismissible={!busy && !polling}
      title={op ? opLabel(op) : "Карточка операции"}
      subtitle={op ? `${sign} ${moneyExact(op.amount)}` : undefined}
      wide
      footer={
        op && canPoll ? (
          <div className="flex flex-col gap-2">
            <button
              type="button"
              disabled={polling}
              onClick={() => void poll()}
              className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-primary text-[15px] font-bold text-white transition-colors hover:bg-primary-dark disabled:opacity-60"
            >
              <span
                className={`material-symbols-outlined text-xl ${polling ? "animate-spin" : ""}`}
              >
                {polling ? "progress_activity" : "sync"}
              </span>
              {polling ? "Опрашиваем банк" : "Опросить банк"}
            </button>
            <p className="text-center text-[11.5px] leading-relaxed text-gray-400">
              Опрос только читает статус в банке и применяет ответ по обычным правилам. Вручную
              он ничего не чинит.
            </p>
          </div>
        ) : op && !payment ? (
          <div className="flex items-center gap-2 text-xs leading-relaxed text-gray-400">
            <span className="material-symbols-outlined shrink-0 text-lg">info</span>
            Внутренняя операция по балансу: банк для неё не опрашивается.
          </div>
        ) : undefined
      }
    >
      {state === "loading" ? (
        <div className="flex items-center justify-center gap-2 py-10 text-sm font-semibold text-neutral-text-secondary">
          <span className="material-symbols-outlined animate-spin text-xl">progress_activity</span>
          Загружаем
        </div>
      ) : null}

      {state === "error" ? (
        <div className="flex flex-col items-center gap-3 py-10 text-center">
          <span className="material-symbols-outlined text-[40px] text-error-text">cloud_off</span>
          <p className="text-sm font-semibold text-neutral-text">
            Не удалось загрузить карточку операции
          </p>
          {target ? (
            <button
              type="button"
              onClick={() => void load(target)}
              className="text-sm font-bold text-primary transition-colors hover:text-primary-dark"
            >
              Повторить
            </button>
          ) : null}
        </div>
      ) : null}

      {state === "ready" && op ? (
        <div className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center gap-2.5">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-bold ${statusChip(op)}`}
            >
              <span className="size-1.5 rounded-full bg-current" />
              {statusLabel(op)}
            </span>
            <span
              className={`text-[26px] font-bold ${debit ? "text-amber-700" : "text-neutral-text"}`}
            >
              {sign} {moneyExact(op.amount)}
            </span>
          </div>

          <Section icon="person" title="Аккаунт">
            {account ? (
              <>
                <Row label="ID аккаунта">
                  <span className="font-mono">ACC-{account.id}</span>
                </Row>
                <Row label="Почта">{account.email || <Missing>не указана</Missing>}</Row>
                <Row label="ФИО">{account.full_name || <Missing>не указано</Missing>}</Row>
                <Row label="Вход через">{account.provider || DASH}</Row>
                <Row label="Баланс">
                  <span className="text-[15px] font-bold">{moneyExact(account.balance)}</span>
                </Row>
                {account.reserved_balance ? (
                  <Row label="В резерве">{moneyExact(account.reserved_balance)}</Row>
                ) : null}
                {account.deleted ? (
                  <Row label="Статус">
                    <span className="font-bold text-error-text">аккаунт удалён</span>
                  </Row>
                ) : null}
              </>
            ) : (
              <p className="py-3 text-[13px] font-semibold text-error-text">
                Аккаунт удалён: осиротевшая запись
              </p>
            )}
          </Section>

          <Section icon="receipt_long" title="Операция">
            <Row label="Тип">{debit ? "Списание" : "Пополнение"}</Row>
            {op.description ? <Row label="Назначение">{op.description}</Row> : null}
            <Row label="Создан">{formatMoscow(op.created_at)}</Row>
            {payment ? (
              <Row label="Последнее изменение">{formatMoscow(op.updated_at)}</Row>
            ) : null}
            {payment && op.provider ? (
              <Row label="Банк">{PROVIDER_LABELS[op.provider] || op.provider}</Row>
            ) : null}
            {payment && op.order_number ? (
              <Row
                label={
                  orderNumbers(op).length > 1 ? "Номера заказов (OrderId)" : "Номер заказа (OrderId)"
                }
              >
                {/* Номеров бывает несколько: ответ на регистрацию терялся, и
                    повтор уходил в банк под следующим (NEC-437). Оплаченным
                    может оказаться любой, поэтому показываем все, последний
                    отправленный первым. */}
                <span className="flex flex-wrap justify-end gap-1">
                  {orderNumbers(op)
                    .slice()
                    .reverse()
                    .map((number, index) => (
                      <Mono key={number} dim={index > 0}>
                        {number}
                      </Mono>
                    ))}
                </span>
              </Row>
            ) : null}
            {payment && op.provider_payment_id ? (
              // Два разных идентификатора у эквайринга, и путать их дорого:
              // OrderId — наш номер заказа, PaymentId — номер банка.
              <Row label="ID платежа в банке">
                <Mono>{op.provider_payment_id}</Mono>
              </Row>
            ) : null}
            {payment && op.last_polled_at ? (
              <Row label="Последний опрос банка">{formatMoscow(op.last_polled_at)}</Row>
            ) : null}
            {op.error_message ? (
              <Row label="Текст ошибки">
                <span className="text-error-text">{op.error_message}</span>
              </Row>
            ) : null}
          </Section>

          {op.manual_adjustment ? (
            // Ручная правка баланса живёт без платежа намеренно, поэтому важно
            // показать автора и причину: иначе строка читается как начисление
            // неизвестного происхождения.
            <Section icon="manage_accounts" title="Ручная правка баланса">
              <Row label="Кто изменил">
                {op.manual_adjustment.admin_user_id ? (
                  <span className="font-mono">админ #{op.manual_adjustment.admin_user_id}</span>
                ) : (
                  <Missing>не записан</Missing>
                )}
              </Row>
              <Row label="Причина">
                {op.manual_adjustment.reason || <Missing>не указана</Missing>}
              </Row>
              {op.manual_adjustment.previous_balance !== null &&
              op.manual_adjustment.target_balance !== null ? (
                <Row label="Баланс">
                  {moneyExact(op.manual_adjustment.previous_balance)} →{" "}
                  <span className="font-bold">{moneyExact(op.manual_adjustment.target_balance)}</span>
                </Row>
              ) : null}
            </Section>
          ) : null}

          {op.generation ? (
            <Section icon="auto_awesome" title="Генерация фото">
              <Row label="Задача">
                <span className="font-mono">JOB-{op.generation.id}</span>
              </Row>
              <Row label="Статус">
                {op.generation.status === "failed" ? (
                  <span className="font-bold text-error-text">не удалась</span>
                ) : (
                  JOB_STATUS_LABELS[op.generation.status] || op.generation.status
                )}
              </Row>
              {op.generation.generation_type ? (
                <Row label="Тип">{op.generation.generation_type}</Row>
              ) : null}
              {op.generation.cost_amount !== null ? (
                <Row label="Стоимость">{moneyExact(op.generation.cost_amount)}</Row>
              ) : null}
              <Row label="Запущена">{formatMoscow(op.generation.created_at)}</Row>
              {op.generation.completed_at ? (
                <Row label="Завершена">{formatMoscow(op.generation.completed_at)}</Row>
              ) : null}
              {op.generation.provider_request_id ? (
                <Row label="ID задачи у провайдера">
                  <Mono>{op.generation.provider_request_id}</Mono>
                </Row>
              ) : null}
              {op.generation.error_reason ? (
                <Row label="Причина">
                  <span className="text-error-text">{op.generation.error_reason}</span>
                </Row>
              ) : null}
              {/* Полный ответ провайдера под спойлером: там repr словаря вместе
                  с промптом на несколько экранов, и в карточке он вытеснит всё. */}
              {op.generation.error_message &&
              op.generation.error_message !== op.generation.error_reason ? (
                <details className="pb-3 pt-1">
                  <summary className="cursor-pointer py-1 text-xs font-semibold text-neutral-text-secondary transition-colors hover:text-neutral-text">
                    Полный ответ провайдера
                  </summary>
                  <pre className="mt-2 max-h-64 overflow-y-auto whitespace-pre-wrap break-words rounded-lg bg-[#f0f2f4] p-3 text-[11.5px] leading-relaxed text-[#334155]">
                    {op.generation.error_message}
                  </pre>
                </details>
              ) : null}
            </Section>
          ) : null}

          <Section icon="account_balance" title="Книга и баланс">
            <Row label="Транзакция">
              {op.transaction ? (
                <>
                  <span className="font-mono text-emerald-700">TXN-{op.transaction.id}</span> ·{" "}
                  {sign} {moneyExact(Math.abs(op.transaction.amount))}
                </>
              ) : payment && op.status === "succeeded" ? (
                <span className="text-error-text">транзакции нет</span>
              ) : (
                DASH
              )}
            </Row>
            <Row label="Сумма транзакций (книга)">{moneyExact(op.ledger_total)}</Row>
            {account ? (
              <Row label="Баланс аккаунта">
                {delta === 0 ? (
                  <span className="font-bold">{moneyExact(account.balance)}</span>
                ) : (
                  <span className="font-bold text-error-text">
                    {moneyExact(account.balance)} · расхождение {delta > 0 ? "+" : "−"}
                    {moneyExact(Math.abs(delta))}
                  </span>
                )}
              </Row>
            ) : null}

            {account && delta !== 0 ? (
              // Кнопка чинит только колонку баланса: книга — источник правды, и
              // её мы не трогаем. Поэтому она есть, только когда есть что приводить.
              <div className="flex flex-col gap-2 pb-4 pt-3">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void sync()}
                  className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-xl border border-primary text-sm font-bold text-primary transition-colors hover:bg-primary/5 disabled:opacity-60"
                >
                  <span className="material-symbols-outlined text-lg">sync_alt</span>
                  Синхронизировать баланс с книгой
                </button>
                <p className="text-center text-[11.5px] leading-relaxed text-gray-400">
                  Источник правды — транзакции. Баланс будет перезаписан их суммой (
                  {moneyExact(op.ledger_total)}), сами транзакции не меняются.{" "}
                  <span className="font-semibold text-amber-700">
                    Синхронизируйте, только если знаете причину рассинхрона:
                  </span>{" "}
                  кнопка чинит симптом.
                </p>
              </div>
            ) : null}
          </Section>

          {pollResult ? <PollResult result={pollResult} /> : null}
        </div>
      ) : null}
    </BottomSheet>
  );
}

function Section({
  icon,
  title,
  children,
}: {
  icon: string;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div className="overflow-hidden rounded-xl border border-neutral-border bg-white">
      <div className="flex items-center gap-1.5 border-b border-neutral-border px-4 py-2.5 text-[11px] font-bold uppercase tracking-wider text-gray-400">
        <span className="material-symbols-outlined text-[15px]">{icon}</span>
        {title}
      </div>
      <div className="px-4 py-1">{children}</div>
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-4 border-b border-neutral-border/50 py-2.5 last:border-0">
      <span className="whitespace-nowrap text-[13px] text-neutral-text-secondary">{label}</span>
      <span className="min-w-0 break-words text-right text-[13px] font-semibold">{children}</span>
    </div>
  );
}

function Missing({ children }: { children: React.ReactNode }) {
  return <span className="text-gray-400">{children}</span>;
}

function Mono({ children, dim = false }: { children: React.ReactNode; dim?: boolean }) {
  return (
    <span
      className={`rounded bg-[#f0f2f4] px-2 py-1 font-mono text-[#334155] ${dim ? "opacity-60" : ""}`}
    >
      {children}
    </span>
  );
}

/**
 * Что ответил банк.
 *
 * Подпись и объяснение берутся из словаря исходов: сам по себе `outcome` это
 * слово для машины, а решение по нему принимает человек.
 */
function PollResult({ result }: { result: PollResponse }) {
  const meta = POLL_OUTCOMES[result.outcome] ?? POLL_OUTCOMES.already_done;
  return (
    <div className={`flex items-start gap-3 rounded-xl border p-4 ${TONE_CLASSES[meta.tone]}`}>
      <span className="material-symbols-outlined shrink-0 text-[22px]">{meta.icon}</span>
      <div className="min-w-0">
        <p className="text-[15px] font-bold">{meta.label}</p>
        <p className="mt-1 text-[13px] leading-relaxed opacity-90">{meta.description}</p>
        {result.paid_amount !== null ? (
          <p className="mt-1.5 text-[13px] font-bold">Банк провёл: {moneyExact(result.paid_amount)}</p>
        ) : null}
        {result.order_numbers.length > 0 ? (
          <p className="mt-1.5 text-[12.5px]">
            Искать в кабинете банка:{" "}
            <span className="font-mono font-bold">{result.order_numbers.join(", ")}</span>
          </p>
        ) : null}
        {result.error ? (
          <p className="mt-1.5 break-all text-[12.5px] font-semibold">{result.error}</p>
        ) : null}
      </div>
    </div>
  );
}
