"use client";

import { useEffect, useRef, useState } from "react";

import { useConnection } from "@/components/cabinet/useConnection";
import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import { patchOrder, type OrderDetail } from "@/lib/orders";

import { SectionCard } from "./ui";

/**
 * Заметка менеджера — внутренний текст, клиент его не видит.
 *
 * Место карточки на экране зависит от того, есть ли в ней что-то: непустая
 * заметка это контекст для звонка, и она стоит выше состава; пустая —
 * ненавязчивое приглашение, и уезжает вниз. Решает это `OrderDetail`, здесь
 * только сама карточка.
 */
export function NoteCard({
  order,
  onChanged,
}: {
  order: OrderDetail;
  onChanged: () => Promise<void>;
}) {
  const { unreachable: offline } = useConnection();
  const showToast = useToast();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(order.manager_comment ?? "");
  const [saving, setSaving] = useState(false);
  const ref = useRef<HTMLTextAreaElement>(null);

  const hasNote = !!order.manager_comment?.trim();

  useEffect(() => {
    if (editing) ref.current?.focus();
  }, [editing]);

  function startEdit() {
    setText(order.manager_comment ?? "");
    setEditing(true);
  }

  async function save() {
    setSaving(true);
    try {
      await patchOrder(order.id, { manager_comment: text || null });
      setEditing(false);
      await onChanged();
      showToast("Заметка сохранена", "success");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Не удалось сохранить", "error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <SectionCard
      className="mb-4"
      icon="sticky_note_2"
      title="Заметка менеджера"
      sub="видна только сотрудникам компании"
      actions={
        !editing ? (
          <button
            type="button"
            className="btn-edit"
            disabled={offline}
            title={offline ? "Нужна сеть" : undefined}
            onClick={(e) => {
              e.stopPropagation();
              startEdit();
            }}
          >
            <Icon name="edit" className="text-[16px]" />
            {hasNote ? "Изменить" : "Добавить"}
          </button>
        ) : null
      }
    >
      {editing ? (
        <div className="section-body manager-note-editor">
          <textarea
            ref={ref}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Что важно помнить про этого клиента или заказ…"
          />
          <div className="mt-2 flex justify-end gap-2">
            <button type="button" className="btn-quiet" onClick={() => setEditing(false)}>
              Отмена
            </button>
            <button
              type="button"
              className="btn-primary btn-sm"
              disabled={saving || offline}
              onClick={() => void save()}
            >
              Сохранить
            </button>
          </div>
        </div>
      ) : hasNote ? (
        <div className="manager-note">{order.manager_comment}</div>
      ) : (
        <div className="section-body text-sm text-[#617589]">
          Заметок пока нет —{" "}
          <button
            type="button"
            disabled={offline}
            onClick={startEdit}
            className="font-medium text-primary underline hover:no-underline"
          >
            добавить
          </button>
        </div>
      )}
    </SectionCard>
  );
}
