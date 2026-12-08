"use client";

import { useEffect, useRef, useState } from "react";

import { useConnection } from "@/components/cabinet/useConnection";
import { Icon, type IconName } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import { DateField } from "@/components/ui/DateField";
import {
  callbackPreset,
  dateInputValue,
  postOrderCall,
  suggestedCallbackAt,
  timeInputValue,
  type CallResult,
  type OrderDetail,
} from "@/lib/orders";

/**
 * Форма результата звонка — она же форма отмены заказа.
 *
 * Одна форма на оба случая не ради экономии: отмена это исход разговора, и
 * записать её отдельно от звонка значит потерять причину. Поэтому и отменяет
 * заказ POST /calls с result=cancelled, а не PATCH /status — тот отмену
 * попросту не принимает (см. CompanyOrderStatusUpdate в api-server).
 *
 * Порядок вариантов — по частоте исхода, деструктивный последним; по умолчанию
 * выбран «Подтвердил», кроме случая, когда прошлый звонок уже был перезвоном.
 *
 * Время перезвона необязательно. Это подсказка приоритета, а не обещание:
 * указанное время поднимает заказ в списке, когда срок наступил, а его
 * отсутствие оставляет заказ в общей очереди — про что форма прямо и пишет,
 * вместо того чтобы требовать выдуманную дату.
 */

const OPTIONS: {
  value: CallResult;
  label: string;
  hint: string;
  icon: IconName;
  danger?: boolean;
}[] = [
  { value: "confirmed", label: "Подтвердил", hint: "→ В сборке", icon: "check_circle" },
  {
    value: "callback_requested",
    label: "Перезвонить",
    hint: "→ Перезвон назначен",
    icon: "phone_callback",
  },
  {
    value: "no_answer",
    label: "Не взял трубку",
    hint: "статус не меняется",
    icon: "phone_missed",
  },
  { value: "cancelled", label: "Отменил", hint: "→ Отменён", icon: "cancel", danger: true },
];

type Props = {
  order: OrderDetail;
  /** С каким исходом форма открыта: «Отменить» открывает её сразу на отмене. */
  initialResult?: CallResult;
  /**
   * Без своей рамки и заголовка — форма уже лежит в шторке, у которой есть и
   * то, и другое. Вторая шапка над первой читалась бы как вложенная карточка,
   * а крестик под крестиком не сообщал бы, что закроет какой.
   */
  bare?: boolean;
  onDone: () => Promise<void>;
  onClose: () => void;
};

export function CallForm({ order, initialResult, bare = false, onDone, onClose }: Props) {
  const { unreachable: offline } = useConnection();
  const showToast = useToast();
  const noteRef = useRef<HTMLTextAreaElement>(null);

  const lastCall = [...(order.calls ?? [])].sort(
    (a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
  )[0];
  const lastWasCallback = lastCall?.result === "callback_requested";

  const [result, setResult] = useState<CallResult>(
    initialResult ?? (lastWasCallback ? "callback_requested" : "confirmed"),
  );
  const [includeTime, setIncludeTime] = useState(
    !!(lastWasCallback && lastCall?.callback_at),
  );
  const [callbackAt, setCallbackAt] = useState<Date | null>(
    lastWasCallback && lastCall?.callback_at ? new Date(lastCall.callback_at) : null,
  );
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    noteRef.current?.focus();
  }, []);

  const isCallback = result === "callback_requested";
  const isCancel = result === "cancelled";
  const shown = callbackAt ?? suggestedCallbackAt();

  function setPart(part: "date" | "time", value: string) {
    const date = part === "date" ? value : dateInputValue(shown);
    const time = part === "time" ? value || "00:00" : timeInputValue(shown);
    const next = new Date(`${date}T${time}`);
    if (!Number.isNaN(next.getTime())) setCallbackAt(next);
  }

  async function submit() {
    if (saving) return;
    if (isCancel && !note.trim()) {
      showToast("Опишите причину отмены — это важно", "error");
      noteRef.current?.focus();
      return;
    }
    if (isCallback && includeTime && callbackAt && callbackAt.getTime() < Date.now()) {
      showToast("Время перезвона уже прошло — укажите будущее время", "error");
      return;
    }
    setSaving(true);
    try {
      await postOrderCall(order.id, {
        result,
        note: note || null,
        ...(isCallback && includeTime && callbackAt
          ? { callback_at: callbackAt.toISOString() }
          : {}),
      });
      showToast("Звонок записан", "success");
      await onDone();
      onClose();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Не удалось сохранить звонок", "error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className={bare ? "" : "section-card call-result-card mb-5"}>
      {bare ? null : (
      <div className="section-head">
        <Icon name={isCancel ? "cancel" : "record_voice_over"} style={{ color: isCancel ? "#dc2626" : "#137fec" }} />
        {isCancel ? "Отмена заказа" : "Результат звонка"}
        <span className="section-sub">
          {isCancel ? "— укажите причину" : "— выберите итог разговора"}
        </span>
        <span className="section-actions">
          <button type="button" className="phone-copy-btn" title="Закрыть" onClick={onClose}>
            <Icon name="close" className="text-[18px]" />
          </button>
        </span>
      </div>
      )}

      <div className={bare ? "" : "section-body"}>
        <div className="call-radio-list">
          {OPTIONS.map((opt) => (
            <button
              type="button"
              key={opt.value}
              className={`call-radio ${result === opt.value ? "checked" : ""} ${
                opt.danger ? "is-danger" : ""
              }`}
              onClick={() => setResult(opt.value)}
            >
              <span className="call-radio-dot" />
              <Icon name={opt.icon} className="call-radio-icon text-[18px]" />
              <span className="call-radio-label">{opt.label}</span>
              <span className="call-radio-hint">{opt.hint}</span>
            </button>
          ))}
        </div>

        {isCallback ? (
          <div className="callback-block">
            <div className="callback-toggle">
              <label className="callback-checkbox">
                <input
                  type="checkbox"
                  checked={includeTime}
                  onChange={(e) => {
                    setIncludeTime(e.target.checked);
                    if (e.target.checked && !callbackAt) setCallbackAt(suggestedCallbackAt());
                  }}
                />
                <span className="callback-checkbox-visual">
                  <Icon name="check" className="text-[14px]" />
                </span>
                <span className="callback-checkbox-label">
                  <b>Указать время перезвона</b>
                  <span className="callback-checkbox-hint">
                    необязательно — но звонок поднимется в списке выше, когда наступит срок
                  </span>
                </span>
              </label>
            </div>

            {includeTime ? (
              <div className="callback-time-row">
                <Icon name="phone_callback" className="text-[18px] text-[#137fec]" />
                <div className="callback-inputs">
                  <DateField
                    tone="bare"
                    icon
                    value={dateInputValue(shown)}
                    onChange={(date) => setPart("date", date)}
                    ariaLabel="День перезвона"
                    className="callback-input"
                  />
                  <input
                    type="time"
                    className="callback-input"
                    value={timeInputValue(shown)}
                    onChange={(e) => setPart("time", e.target.value)}
                  />
                </div>
                <div className="callback-presets">
                  <button
                    type="button"
                    className="callback-preset"
                    onClick={() => setCallbackAt(callbackPreset("+1h"))}
                  >
                    через час
                  </button>
                  <button
                    type="button"
                    className="callback-preset"
                    onClick={() => setCallbackAt(callbackPreset("evening"))}
                  >
                    вечером
                  </button>
                  <button
                    type="button"
                    className="callback-preset"
                    onClick={() => setCallbackAt(callbackPreset("tomorrow-morning"))}
                  >
                    завтра утром
                  </button>
                </div>
              </div>
            ) : (
              <div className="callback-no-time">
                <Icon name="info" className="text-[16px]" />
                <span>
                  Заказ останется в очереди звонков без приоритета. Менеджер увидит его в
                  общем списке.
                </span>
              </div>
            )}
          </div>
        ) : null}

        <div className="call-note-block">
          <div className="mb-1.5 flex items-center gap-1.5 text-xs text-gray-400">
            <Icon name="visibility_off" className="text-[14px]" />
            Заметка по звонку видна только сотрудникам компании
          </div>
          <textarea
            ref={noteRef}
            className="call-note-area"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            onKeyDown={(e) => {
              // Ctrl/⌘+Enter — сохранить, не отрывая рук от клавиатуры.
              if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                e.preventDefault();
                void submit();
              }
            }}
            placeholder={
              isCancel
                ? "Почему клиент отменил? Это важно сохранить в истории…"
                : "Что обсудили, что обещали…"
            }
          />
        </div>

        {/* В шторке кнопка одна и во всю ширину: «Отмена» там повторяла бы жест,
            фон и крестик, а рядом с сохранением читалась бы как выбор из двух. */}
        <div className={`mt-4 flex gap-2 ${bare ? "" : "justify-end"}`}>
          {bare ? null : (
            <button type="button" className="btn-quiet" onClick={onClose}>
              Отмена
            </button>
          )}
          <button
            type="button"
            className={`${isCancel ? "btn-danger" : "btn-primary"} ${
              bare ? "h-12 flex-1 justify-center rounded-xl text-sm" : ""
            }`}
            disabled={saving || offline}
            onClick={() => void submit()}
          >
            <Icon name={isCancel ? "cancel" : "save"} className="text-[18px]" />
            {isCancel ? "Отменить заказ" : "Сохранить звонок"}
          </button>
        </div>
      </div>
    </div>
  );
}
