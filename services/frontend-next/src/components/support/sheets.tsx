"use client";

import { useEffect, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { fetchRevisions, type SupportMessage, type SupportRevision } from "@/lib/support";

import { fullMoment } from "./ui";

/**
 * Шторки чата: история правок и подтверждение удаления.
 *
 * Обе общие у кабинета и админки. Действия над сообщением жили здесь третьей
 * шторкой, а теперь лежат в `MessageActions`: у них появилась вторая
 * поверхность (окошко у пузыря под мышью), и держать набор действий в файле
 * про шторки значило бы, что одна из двух поверхностей о нём не знает.
 */

/**
 * История правок. Только у администратора: `RevisionResponse` отдаётся лишь
 * админской ручкой, и это осознанно — автору переписки видеть, как правил себя
 * собеседник, незачем, а модератору это часть разбора.
 */
export function RevisionsSheet({
  message,
  onClose,
}: {
  message: SupportMessage | null;
  onClose: () => void;
}) {
  const [revisions, setRevisions] = useState<SupportRevision[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!message) {
      setRevisions(null);
      setFailed(false);
      return;
    }
    let alive = true;
    void fetchRevisions(message.id).then((data) => {
      if (!alive) return;
      if (data) setRevisions(data);
      else setFailed(true);
    });
    return () => {
      alive = false;
    };
  }, [message]);

  return (
    <BottomSheet
      open={message !== null}
      onClose={onClose}
      title="История правок"
      subtitle="Прежние версии сообщения, сверху — самая свежая"
    >
      {failed ? (
        <p className="text-sm text-error-text">Не удалось загрузить историю.</p>
      ) : revisions === null ? (
        <p className="text-sm text-neutral-text-secondary">Загрузка…</p>
      ) : revisions.length === 0 ? (
        <p className="text-sm text-neutral-text-secondary">Прежних версий нет.</p>
      ) : (
        <ol className="flex flex-col gap-3">
          {revisions.map((item, index) => (
            <li key={index} className="rounded-xl bg-background-light p-3">
              <p className="whitespace-pre-wrap break-words text-sm text-neutral-text">
                {item.previous_body}
              </p>
              <p className="mt-1.5 text-[11px] text-neutral-text-secondary">
                изменено {fullMoment(item.edited_at)}
              </p>
            </li>
          ))}
        </ol>
      )}

      {message ? (
        <div className="mt-4 rounded-xl border border-primary/30 bg-primary/5 p-3">
          <p className="mb-1 text-[11px] font-bold uppercase tracking-wide text-primary">
            Сейчас
          </p>
          <p className="whitespace-pre-wrap break-words text-sm text-neutral-text">
            {message.body}
          </p>
        </div>
      ) : null}
    </BottomSheet>
  );
}

/**
 * Подтверждение удаления. Спрашиваем, потому что отменить нельзя.
 *
 * Что увидит вторая сторона, зависит от того, кто удаляет, поэтому текст
 * приходит снаружи: у автора обращения на месте сообщения остаётся серая
 * плашка, а удалённый ответ поддержки исчезает у пользователя бесследно.
 */
export function ConfirmDeleteSheet({
  open,
  onCancel,
  onConfirm,
  note = "На месте сообщения останется пометка «Сообщение удалено» — её увидит и вторая сторона. Вернуть текст будет нельзя.",
}: {
  open: boolean;
  onCancel: () => void;
  onConfirm: () => void;
  note?: string;
}) {
  return (
    <BottomSheet
      open={open}
      onClose={onCancel}
      title="Удалить сообщение?"
      footer={
        <div className="flex gap-2">
          <button
            type="button"
            onClick={onCancel}
            className="flex-1 rounded-lg border border-neutral-border px-4 py-2.5 text-sm font-bold text-neutral-text transition-colors hover:bg-gray-50"
          >
            Отмена
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className="flex-1 rounded-lg bg-error-text px-4 py-2.5 text-sm font-bold text-white transition-colors hover:bg-red-700"
          >
            Удалить
          </button>
        </div>
      }
    >
      <p className="text-sm text-neutral-text-secondary">{note}</p>
    </BottomSheet>
  );
}

/**
 * Подтверждение закрытия обращения. Спрашиваем, потому что с экрана его не
 * вернуть: в закрытом обращении писать нельзя, а на телефоне кнопка в шапке —
 * одна галочка без подписи, и нажатие «посмотреть, что будет» закрывало тикет.
 *
 * Заголовок и текст приходят снаружи: у автора это «вопрос решён», у
 * администратора — «закрыть обращение», и последствия у них описаны разные.
 */
export function ConfirmCloseSheet({
  open,
  title,
  note,
  confirmLabel,
  onCancel,
  onConfirm,
}: {
  open: boolean;
  title: string;
  note: string;
  confirmLabel: string;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return (
    <BottomSheet
      open={open}
      onClose={onCancel}
      title={title}
      footer={
        <div className="flex gap-2">
          <button
            type="button"
            onClick={onCancel}
            className="flex-1 rounded-lg border border-neutral-border px-4 py-2.5 text-sm font-bold text-neutral-text transition-colors hover:bg-gray-50"
          >
            Отмена
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className="flex-1 rounded-lg bg-primary px-4 py-2.5 text-sm font-bold text-white transition-colors hover:bg-primary-dark"
          >
            {confirmLabel}
          </button>
        </div>
      }
    >
      <p className="text-sm text-neutral-text-secondary">{note}</p>
    </BottomSheet>
  );
}
