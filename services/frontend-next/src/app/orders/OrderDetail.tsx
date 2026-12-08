"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { reportUnreachable, useConnection } from "@/components/cabinet/useConnection";
import { Icon, type IconName } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { API_TIMEOUT_MS, timeoutSignal } from "@/lib/offline-pages";
import {
  acceptOrder,
  canShowPhone,
  fmtDateTime,
  nextActionsFor,
  OrderApiError,
  orderNumber,
  patchOrderStatus,
  phonePretty,
  PRE_CALL_STATUSES,
  shouldShowDeliveryCard,
  statusLabel,
  STATUS,
  stepIndex,
  tsToDate,
  fetchOrder,
  type CallResult,
  type OrderDetail as OrderDetailData,
  type OrderListItem,
  type OrderStatus,
} from "@/lib/orders";
import { readDetail, saveDetail } from "@/lib/orders-offline";
import { detailKey, isUnreachableError } from "@/lib/orders-offline-plan";

import { CallForm } from "./CallForm";
import { DeliveryCard } from "./DeliveryCard";
import { HistoryCard } from "./HistoryCard";
import { ItemsCard } from "./ItemsCard";
import { NoteCard } from "./NoteCard";
import { OfflineLine } from "./OfflineLine";
import { OtherOrdersCard } from "./OtherOrdersCard";
import { OrderInfoBar, PhoneCopyButton, SectionCard, StatusBadge } from "./ui";
import { useNarrow } from "./useNarrow";

/**
 * Правая панель: один заказ целиком.
 *
 * Монтируется с `key={orderId}`, поэтому вся местная работа — открытая форма
 * звонка, редактируемая заметка, свёрнутые секции — обнуляется при переходе к
 * другому заказу сама. В оригинале то же самое делал `selectOrder`, сбрасывая
 * шесть полей состояния вручную; забытое поле там означало бы форму звонка,
 * открытую поверх чужого заказа.
 *
 * Порядок карточек не косметика: сначала то, что нужно для следующего действия
 * (шапка, кнопка, комментарий клиента, непустая заметка), потом состав, сроки и
 * история. Пустая заметка уезжает вниз — приглашение не должно отодвигать
 * состав заказа.
 */

type Props = {
  orderId: number;
  /** Список надо перечитать: статус или состав изменились. */
  onOrderChanged: (id: number) => void;
  onOpenOrder: (id: number) => void;
  onBack: () => void;
  /** Строка списка: без связи и без сохранённой карточки показываем её. */
  fallback: OrderListItem | null;
  /** Время копии для плашки. */
  offlineSyncedAt: number | null;
};

export function OrderDetail({
  orderId,
  onOrderChanged,
  onOpenOrder,
  onBack,
  fallback,
  offlineSyncedAt,
}: Props) {
  const showToast = useToast();
  const confirm = useConfirm();
  const narrow = useNarrow();

  const [order, setOrder] = useState<OrderDetailData | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "failed" | "not-saved">("loading");
  const { unreachable: offline } = useConnection();
  const [callForm, setCallForm] = useState<{ initial?: CallResult } | null>(null);
  const [busy, setBusy] = useState(false);

  // Шапка заказа наполняется, только когда собственный заголовок уехал: до
  // этого имя и состояние стоят в шестидесяти пикселях под ней, и второй бейдж
  // рядом с первым не сообщает ничего.
  const [headerGone, setHeaderGone] = useState(false);
  const headerEndRef = useRef<HTMLDivElement>(null);
  const topbarRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let alive = true;
    // Открытый заказ не прячется за скелетон, когда связь вернулась: он
    // остаётся на экране, пока приезжает свежий.
    setState((current) => (current === "ready" ? current : "loading"));

    const fromPhone = async () => {
      const saved = await readDetail(orderId);
      if (!alive) return;
      if (saved) {
        setOrder(saved);
        setState("ready");
      } else {
        setState("not-saved");
      }
    };

    // Без связи сервер не спрашиваем: второй таймаут подряд человеку незачем.
    if (offline) {
      void fromPhone();
      return () => {
        alive = false;
      };
    }

    const timeout = timeoutSignal(API_TIMEOUT_MS);
    fetchOrder(orderId, timeout.signal)
      .then((data) => {
        if (!alive) return;
        setOrder(data);
        setState("ready");
        void saveDetail(data, detailKey(data), true);
      })
      .catch((err: unknown) => {
        if (!alive) return;
        if (isUnreachableError(err)) {
          reportUnreachable();
          void fromPhone();
          return;
        }
        // 404/403 по ссылке из письма или уведомления — заказ удалён или
        // принадлежит другой компании. Второе теперь обычное дело: в одном
        // браузере бывают два аккаунта, и уведомление первого приходит, пока
        // открыт второй. «Не удалось загрузить» звучало бы как сбой сети и
        // отправило бы менеджера обновлять страницу.
        const status = err instanceof OrderApiError ? err.status : undefined;
        showToast(
          status === 404 || status === 403
            // Номера здесь нет намеренно: до ответа сервера известен только
            // `id` из адреса, а он у компании больше нигде не показывается —
            // назвать им заказ значило бы показать чужую нумерацию.
            ? "Заказ недоступен. Возможно, он другой компании: войдите в её аккаунт"
            : "Не удалось загрузить заказ",
          "error",
        );
        setState("failed");
      })
      .finally(() => timeout.clear());
    return () => {
      alive = false;
    };
  }, [orderId, showToast, offline]);

  /*
   * Уехал ли заголовок под шапку. Считает наблюдатель за меткой в конце
   * заголовка, а не сравнение `scrollTop` с высотой: высота непостоянная —
   * телефон переносит имя клиента на вторую строку, а полоса шагов на узком
   * экране прокручивается вбок, — и порог, посчитанный один раз, промахнулся бы
   * ровно у тех заказов, у которых заголовок выше.
   *
   * Корень наблюдателя — окно, а порог сдвинут на низ шапки: панель детали
   * прокручивается сама, но её видимая часть и есть окно, а под непрозрачной
   * шапкой метка уже не видна.
   *
   * Низ шапки не число, а замер. Числом это была бы её высота, записанная
   * второй раз рядом с CSS, и в установленном приложении она бы промахнулась:
   * область прокрутки начинается не у края экрана, а под строкой состояния —
   * верхнюю безопасную зону держит колонка вокруг `<main>` (см.
   * `CabinetChrome`).
   */
  useEffect(() => {
    const sentinel = headerEndRef.current;
    if (!sentinel) return;
    const top = Math.round(topbarRef.current?.getBoundingClientRect().bottom ?? 0);
    const observer = new IntersectionObserver(
      ([entry]) => setHeaderGone(!entry.isIntersecting),
      { rootMargin: `-${top}px 0px 0px 0px` },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [state, narrow]);

  /** Перечитать заказ после любого изменения — и сказать списку, что он устарел. */
  const reload = useCallback(async () => {
    try {
      const data = await fetchOrder(orderId);
      setOrder(data);
      void saveDetail(data, detailKey(data), true);
    } catch {
      showToast("Не удалось обновить заказ", "error");
    }
    onOrderChanged(orderId);
  }, [orderId, onOrderChanged, showToast]);

  async function accept() {
    setBusy(true);
    try {
      const updated = await acceptOrder(orderId);
      setOrder(updated);
      onOrderChanged(orderId);
      showToast("Заказ принят. Телефон клиента открыт.", "success");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Не удалось принять заказ", "error");
    } finally {
      setBusy(false);
    }
  }

  async function changeStatus(next: OrderStatus) {
    if (!order) return;
    setBusy(true);
    try {
      await patchOrderStatus(orderId, { current_status: order.status, status: next });
      showToast(`Статус: ${statusLabel(next)}`, "success");
      await reload();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Не удалось изменить статус", "error");
    } finally {
      setBusy(false);
    }
  }

  async function completeOrder() {
    if (!order) return;
    const isDelivery = order.type === "delivery";
    const ok = await confirm({
      title: isDelivery ? "Подтвердить доставку?" : "Подтвердить выдачу?",
      message: isDelivery
        ? "Отметить заказ выполненным — клиент получил доставку. Отменить это действие нельзя."
        : "Отметить заказ выполненным — клиент забрал заказ. Отменить это действие нельзя.",
      confirmLabel: "Выполнен",
      icon: "task_alt",
    });
    if (ok) await changeStatus("completed");
  }

  /**
   * Общая рамка экрана: шапка с возвратом, тело, полоса действия.
   *
   * Шапка одна на все три состояния, включая скелетон и ошибку: на узком экране
   * это единственный выход обратно к списку, и он не должен зависеть от того,
   * ответил ли сервер.
   */
  function frame(body: React.ReactNode, bar?: React.ReactNode) {
    return (
      <div className="flex min-h-full flex-1 flex-col">
        <div ref={topbarRef} className="orders-detail-topbar hidden">
          <button
            type="button"
            className="orders-detail-topbar-back"
            aria-label="К списку заказов"
            onClick={onBack}
          >
            <Icon name="arrow_back" />
          </button>
          {/*
            Заголовком стоит имя клиента, а не номер: по имени заказ узнают, и
            ровно поэтому номер задвинут во вторую строку и в списке. Пока свой
            заголовок на экране, шапка пустая — она только выход к списку.
          */}
          <div
            className={`orders-detail-topbar-body ${headerGone ? "is-shown" : ""}`}
            aria-hidden={!headerGone}
          >
            <span className="orders-detail-topbar-title truncate">
              {order?.customer_name?.trim() || (order ? `Заказ ${orderNumber(order)}` : "Заказ")}
            </span>
            {order ? (
              <StatusBadge status={order.status} icon={STATUS[order.status]?.icon} />
            ) : null}
          </div>
        </div>
        {body}
        {bar}
      </div>
    );
  }

  if (state === "loading") {
    return frame(
      <div className="mx-auto w-full max-w-page p-6 lg:p-8">
        <div className="animate-pulse space-y-4">
          <div className="h-8 w-1/3 rounded bg-gray-200" />
          <div className="h-20 rounded-2xl bg-gray-200" />
          <div className="h-40 rounded-2xl bg-gray-200" />
          <div className="h-32 rounded-2xl bg-gray-200" />
        </div>
      </div>,
    );
  }

  if (state === "not-saved") {
    return frame(
      <NotSavedOrder order={fallback} />,
      narrow && fallback ? (
        <OfflineBar phone={fallback.phone} status={fallback.status} syncedAt={offlineSyncedAt} />
      ) : null,
    );
  }

  if (state === "failed" || !order) {
    return frame(
      <div className="flex flex-1 flex-col items-center justify-center px-6 py-16 text-center">
        <Icon name="error" className="mb-4 text-[64px] text-gray-300" />
        <p className="mb-1 font-semibold text-[#111418]">Заказ не открылся</p>
        <p className="max-w-sm text-sm text-[#617589]">
          Выберите другой заказ в списке или обновите страницу, если это повторится.
        </p>
        <button type="button" className="btn-secondary mt-4" onClick={onBack}>
          К списку заказов
        </button>
      </div>,
    );
  }

  const at = stepIndex(order.status);
  const hasNote = !!order.manager_comment?.trim();
  const showNoteCard = order.status !== "new";

  const isClosed = order.status === "completed" || order.status === "cancelled";
  const isPreCall = order.status === "awaiting_call" || order.status === "callback_scheduled";

  /*
   * Что предлагается нажать — один список на оба места. На широком экране он
   * рисуется внутри карточки действий, на узком уезжает в полосу внизу; две
   * копии однажды дали бы на телефоне действие, которого нет на компьютере.
   * Ровно то же правило действует у роликов (`buildVideoActions`).
   */
  const primaryActions: { key: string; label: string; icon: IconName; run: () => void }[] = isClosed
    ? []
    : order.status === "new"
      ? [{ key: "accept", label: "Принять заказ", icon: "arrow_forward", run: () => void accept() }]
      : isPreCall
        ? [
            {
              key: "call-result",
              label: "Отметить результат",
              icon: "call",
              run: () => setCallForm({}),
            },
          ]
        : nextActionsFor(order).map((action) => ({
            key: action.status,
            label: action.label,
            icon: action.icon,
            run: () =>
              action.status === "completed"
                ? void completeOrder()
                : void changeStatus(action.status),
          }));

  // Отмена есть только на рабочих статусах — так было и на широком экране.
  const canCancel = !isClosed && order.status !== "new" && !isPreCall;

  const body = (
    <div className="mx-auto w-full max-w-page flex-1 p-6 lg:p-8">
      {/* ── Шапка ───────────────────────────────────────────── */}
      <div className="mb-4">
        <div className="mb-1 flex items-center gap-2 text-xs text-[#94a3b8]">
          <span className="font-mono">{orderNumber(order)}</span>
          <span>·</span>
          <span>создан {fmtDateTime(tsToDate(order.created_at))}</span>
        </div>
        <div className="mb-3 flex flex-wrap items-center gap-2.5">
          <h2 className="text-2xl font-bold text-[#111418]">{order.customer_name || "—"}</h2>
          <StatusBadge status={order.status} icon={STATUS[order.status]?.icon} />
        </div>

        {/* Метка, по уходу которой шапка забирает имя и бейдж себе. */}
        <div ref={headerEndRef} aria-hidden="true" className="h-px" />

        <OrderInfoBar
          order={order}
          where="type"
          phoneAction={
            <PhoneCopyButton
              phone={order.phone}
              onDone={() => showToast("Телефон скопирован", "success")}
              onFail={() => showToast("Не удалось скопировать", "error")}
            />
          }
        />

        {at !== null ? <FlowSteps at={at} isDelivery={order.type === "delivery"} /> : null}
      </div>

      {/* ── Карточка действий ───────────────────────────────── */}
      <div className="mb-5">
        <ActionCard
          order={order}
          busy={busy}
          actions={primaryActions}
          canCancel={canCancel}
          // На узком экране в карточке остаётся только текст: кнопка уезжает в
          // полосу внизу, где она под пальцем на любой глубине прокрутки.
          buttonsInBar={narrow}
          offline={offline}
          onCancelOrder={() => setCallForm({ initial: "cancelled" })}
          onCopied={() => showToast("Телефон скопирован", "success")}
          onCopyFailed={() => showToast("Не удалось скопировать", "error")}
        />
      </div>

      {/*
        Форма звонка. На широком экране — секция, вставленная в страницу, как и
        была. На узком — шторка снизу, та же поверхность, что у фильтров товаров
        и загрузки роликов: длинную форму на телефоне некуда вставлять так,
        чтобы она не увела с экрана и заказ, и место, куда возвращаться.
      */}
      {narrow ? (
        <BottomSheet
          open={!!callForm}
          onClose={() => setCallForm(null)}
          title={callForm?.initial === "cancelled" ? "Отмена заказа" : "Результат звонка"}
          subtitle={
            callForm?.initial === "cancelled"
              ? "укажите причину"
              : "выберите итог разговора"
          }
        >
          {callForm ? (
            <CallForm
              order={order}
              initialResult={callForm.initial}
              bare
              onDone={reload}
              onClose={() => setCallForm(null)}
            />
          ) : null}
        </BottomSheet>
      ) : callForm ? (
        <CallForm
          order={order}
          initialResult={callForm.initial}
          onDone={reload}
          onClose={() => setCallForm(null)}
        />
      ) : null}

      {order.customer_comment?.trim() ? (
        <SectionCard className="mb-4" icon="chat" title="Комментарий клиента">
          <div className="section-body">
            <div className="info-val whitespace-pre-wrap text-[#374151]">
              «{order.customer_comment}»
            </div>
          </div>
        </SectionCard>
      ) : null}

      {showNoteCard && hasNote ? <NoteCard order={order} onChanged={reload} /> : null}

      <ItemsCard order={order} onChanged={reload} />

      {shouldShowDeliveryCard(order) ? (
        <DeliveryCard order={order} onChanged={reload} />
      ) : null}

      {showNoteCard && !hasNote ? <NoteCard order={order} onChanged={reload} /> : null}

      {order.other_orders_count || order.other_orders?.length ? (
        <OtherOrdersCard order={order} onOpenOrder={onOpenOrder} />
      ) : null}

      <HistoryCard order={order} />
    </div>
  );

  /*
   * Полоса действия появляется только там, где есть что нажать. У выполненного
   * и отменённого заказа её нет вовсе: делать нечего, а кнопка-заглушка на
   * закреплённой полосе соврала бы про это громче всего.
   */
  /*
   * Без связи полоса внизу становится плашкой: действия всё равно недоступны,
   * а звонок по номеру интернета не требует и остаётся слева.
   */
  const bar = !narrow ? null : offline ? (
    <OfflineBar phone={order.phone} status={order.status} syncedAt={offlineSyncedAt} />
  ) : primaryActions.length ? (
    <ActionBar
      order={order}
      busy={busy}
      actions={primaryActions}
      canCancel={canCancel}
      onCancelOrder={() => setCallForm({ initial: "cancelled" })}
    />
  ) : null;

  return frame(body, bar);
}

/** Пять шагов цикла заказа; пройденные — галочкой, текущий — подсвечен. */
function FlowSteps({ at, isDelivery }: { at: number; isDelivery: boolean }) {
  const steps = ["Новый", "Принят", "Звонок", "Сборка", isDelivery ? "Доставка" : "Выдача"];
  return (
    <div className="flow-steps">
      {steps.map((label, i) => (
        <span key={label} className="contents">
          <span className={`flow-step ${i < at ? "is-done" : i === at ? "is-now" : ""}`}>
            <span className="flow-step-num">
              {i < at ? (
                <Icon name="check" />
              ) : (
                i + 1
              )}
            </span>
            {label}
          </span>
          {i < steps.length - 1 ? (
            <span className="flow-step-arrow">
              <Icon name="chevron_right" className="text-[18px]" />
            </span>
          ) : null}
        </span>
      ))}
    </div>
  );
}

type OrderAction = { key: string; label: string; icon: IconName; run: () => void };

/**
 * Что менеджеру делать дальше — одна карточка, всегда на одном месте.
 *
 * Вид зависит от статуса: новый заказ надо принять, принятый — прозвонить,
 * собранный — передать дальше. Закрытый заказ действий не предлагает вовсе.
 *
 * `buttonsInBar` — узкий экран: кнопки из карточки уехали в полосу внизу, и
 * здесь остаётся только объяснение, что происходит. Список действий при этом
 * общий, он приходит пропом: разъехавшись, карточка и полоса дали бы на
 * телефоне не то действие, что на компьютере.
 */
function ActionCard({
  order,
  busy,
  actions,
  canCancel,
  buttonsInBar,
  offline,
  onCancelOrder,
  onCopied,
  onCopyFailed,
}: {
  order: OrderDetailData;
  busy: boolean;
  actions: OrderAction[];
  canCancel: boolean;
  buttonsInBar: boolean;
  offline: boolean;
  onCancelOrder: () => void;
  onCopied: () => void;
  onCopyFailed: () => void;
}) {
  if (order.status === "completed" || order.status === "cancelled") {
    const isCancel = order.status === "cancelled";
    return (
      <div className={`action-card ${isCancel ? "is-final" : "is-done"}`}>
        <div
          className="action-icon-box"
          style={{ background: isCancel ? "#94a3b8" : "#10b981" }}
        >
          <Icon name={isCancel ? "cancel" : "task_alt"} />
        </div>
        <div className="flex-1">
          <div className="font-bold text-[#111418]">
            {isCancel ? "Заказ отменён" : "Заказ выполнен"}
          </div>
          <div className="text-xs text-[#617589]">
            обновлён {fmtDateTime(tsToDate(order.updated_at))}
          </div>
        </div>
      </div>
    );
  }

  const buttons = buttonsInBar ? null : (
    <>
      {actions.map((action) => (
        <button
          type="button"
          key={action.key}
          className="btn-primary"
          disabled={busy || offline}
          title={offline ? "Нужна сеть" : undefined}
          onClick={action.run}
        >
          {/* У «Принять заказ» стрелка стоит после подписи: она про движение
              дальше, а не про то, чем действие является. */}
          {action.icon === "arrow_forward" ? null : (
            <Icon name={action.icon} className="text-[18px]" />
          )}
          {action.label}
          {action.icon === "arrow_forward" ? (
            <Icon name="arrow_forward" className="text-[18px]" />
          ) : null}
        </button>
      ))}
      {canCancel ? (
        <button
          type="button"
          className="btn-ghost-danger"
          disabled={offline}
          title={offline ? "Нужна сеть" : undefined}
          onClick={onCancelOrder}
        >
          <Icon name="cancel" className="text-[18px]" />
          Отменить
        </button>
      ) : null}
    </>
  );

  if (order.status === "new") {
    return (
      <div className="action-card is-new">
        <div className="action-icon-box">
          <Icon name="bolt" />
        </div>
        <div className="flex-1">
          <div className="font-bold text-[#111418]">Новый заказ: нужно принять в работу</div>
          <div className="text-xs text-[#617589]">
            Телефон откроется после принятия. Заказ закрепится за вами.
          </div>
        </div>
        {buttons}
      </div>
    );
  }

  if (order.status === "awaiting_call" || order.status === "callback_scheduled") {
    return (
      <div className="action-card is-pending">
        <div className="action-icon-box">
          <Icon name="call" />
        </div>
        <div className="flex-1">
          <div className="font-bold text-[#111418]">Связаться с клиентом</div>
          <div className="text-xs text-[#617589]">Зафиксируйте результат звонка</div>
        </div>
        {/* Чип с номером — про копирование, и на узком экране он лишний: там
            номер нажимают, и звонок стоит кнопкой в полосе. */}
        {buttonsInBar ? null : (
          <div className="phone-chip">
            <Icon name="call" />
            <span>{phonePretty(order.phone)}</span>
            <PhoneCopyButton phone={order.phone} onDone={onCopied} onFail={onCopyFailed} />
          </div>
        )}
        {buttons}
      </div>
    );
  }

  return (
    <div className="action-card is-done">
      <div className="action-icon-box">
        <Icon name="check_circle" />
      </div>
      <div className="flex-1">
        <div className="font-bold text-[#111418]">{statusLabel(order.status)}</div>
        <div className="text-xs text-[#617589]">
          обновлён {fmtDateTime(tsToDate(order.updated_at))}
        </div>
      </div>
      {buttons}
    </div>
  );
}

/**
 * Полоса действия на узком экране — то же самое, что кнопки в карточке, только
 * приклеенное к низу.
 *
 * Слева кнопка звонка: на телефоне номер можно нажать, а не только скопировать,
 * и это то, чего на широком экране просто не бывает. Справа «ещё», куда уехала
 * отмена: красная кнопка рядом с основной читается на узкой полосе как равный
 * по весу выбор, а отмена заказа альтернативой сборке не является.
 */
function ActionBar({
  order,
  busy,
  actions,
  canCancel,
  onCancelOrder,
}: {
  order: OrderDetailData;
  busy: boolean;
  actions: OrderAction[];
  canCancel: boolean;
  onCancelOrder: () => void;
}) {
  const isPreCall = PRE_CALL_STATUSES.includes(order.status);
  const tel = (order.phone || "").replace(/[^\d+]/g, "");

  return (
    <div className="orders-actionbar flex">
      {isPreCall && tel ? (
        <a className="orders-actionbar-call" href={`tel:${tel}`} aria-label="Позвонить клиенту">
          <Icon name="call" />
        </a>
      ) : null}

      {actions.map((action) => (
        <button
          type="button"
          key={action.key}
          className="btn-primary"
          disabled={busy}
          onClick={action.run}
        >
          <Icon name={action.icon} className="text-[18px]" />
          {action.label}
        </button>
      ))}

      {canCancel ? <MoreMenu onCancelOrder={onCancelOrder} /> : null}
    </div>
  );
}

/** «Ещё» у полосы действия: сейчас там одна отмена, и этого достаточно. */
function MoreMenu({ onCancelOrder }: { onCancelOrder: () => void }) {
  const [open, setOpen] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!boxRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div className="order-more" ref={boxRef}>
      <button
        type="button"
        className="order-more-btn"
        aria-label="Другие действия"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <Icon name="more_vert" className="text-[22px]" />
      </button>
      {open ? (
        <div className="order-more-menu" role="menu">
          <button
            type="button"
            role="menuitem"
            className="order-more-item is-danger"
            onClick={() => {
              setOpen(false);
              onCancelOrder();
            }}
          >
            <Icon name="cancel" className="text-[20px]" />
            Отменить заказ
          </button>
        </div>
      ) : null}
    </div>
  );
}

/** Полоса внизу без связи: звонок и плашка вместо действий. */
function OfflineBar({
  phone,
  status,
  syncedAt,
}: {
  phone: string;
  status: OrderStatus;
  syncedAt: number | null;
}) {
  // Номер нового заказа не показывается и онлайн: он открывается принятием.
  const tel = canShowPhone(status) ? (phone || "").replace(/[^\d+]/g, "") : "";
  return (
    <div className="orders-actionbar flex">
      {tel ? (
        <a className="orders-actionbar-call" href={`tel:${tel}`} aria-label="Позвонить клиенту">
          <Icon name="call" />
        </a>
      ) : null}
      <OfflineLine syncedAt={syncedAt} />
    </div>
  );
}

/**
 * Заказ, чьей карточки на телефоне нет. Показываем то, что есть в строке
 * списка: по имени заказ узнают, по номеру звонят.
 */
function NotSavedOrder({ order }: { order: OrderListItem | null }) {
  return (
    <div className="mx-auto w-full max-w-page flex-1 p-6 lg:p-8">
      {order ? (
        <div className="mb-4">
          <div className="mb-1 text-xs text-[#94a3b8]">
            <span className="font-mono">{orderNumber(order)}</span>
          </div>
          <div className="mb-3 flex flex-wrap items-center gap-2.5">
            <h2 className="text-2xl font-bold text-[#111418]">{order.customer_name || "—"}</h2>
            <StatusBadge status={order.status} icon={STATUS[order.status]?.icon} />
          </div>
          <OrderInfoBar order={order} where="address" showTotal />
        </div>
      ) : null}
      <div className="flex flex-col items-center px-6 py-10 text-center">
        <Icon name="cloud_off" className="mb-3 text-[52px] text-gray-300" />
        <p className="max-w-sm text-sm text-[#617589]">
          Этот заказ не сохранён на телефоне. Откроется, когда появится сеть.
        </p>
      </div>
    </div>
  );
}
