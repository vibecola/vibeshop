"use client";

import { useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { FieldError } from "@/components/cabinet/FieldError";
import { BTN_LINE, BTN_PRIMARY, INPUT } from "./field";
import { Icon } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import {
  createContact,
  deleteContact,
  updateContact,
  type CompanyContact,
} from "@/lib/procurement-company";

const LABEL = "mb-1.5 block text-[13px] font-bold text-neutral-text";

/** `null` — ничего не правится, `"new"` — строка нового сотрудника, число — правка контакта. */
type Editing = number | "new" | null;

/**
 * Список сотрудников, которых можно указать в предложении. Правка идёт в строке,
 * а не во втором окне: контактов немного, и вложенная шторка над шторкой хуже.
 * Каждое действие сразу уходит на сервер, список обновляет родитель.
 */
export function ContactsDialog({
  open,
  onClose,
  contacts,
  onChange,
}: {
  open: boolean;
  onClose: () => void;
  contacts: CompanyContact[];
  onChange: (contacts: CompanyContact[]) => void;
}) {
  const confirm = useConfirm();
  const [editing, setEditing] = useState<Editing>(null);
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [wasOpen, setWasOpen] = useState(open);
  if (wasOpen !== open) {
    setWasOpen(open);
    setEditing(null);
    setError(null);
  }

  function start(target: Editing, contact?: CompanyContact) {
    setEditing(target);
    setName(contact?.name ?? "");
    setPhone(contact?.phone ?? "");
    setError(null);
  }

  async function save() {
    const body = { name: name.trim(), phone: phone.trim() };
    if (!body.name || !body.phone) {
      setError("Укажите имя и телефон");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      if (editing === "new") {
        const created = await createContact(body);
        // Тот же номер второй раз сервер не добавляет, а возвращает уже сохранённый.
        if (!contacts.some((contact) => contact.id === created.id))
          onChange([...contacts, created]);
      } else if (typeof editing === "number") {
        const updated = await updateContact(editing, body);
        onChange(contacts.map((contact) => (contact.id === updated.id ? updated : contact)));
      }
      setEditing(null);
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(contact: CompanyContact) {
    const ok = await confirm({
      title: `Удалить «${contact.name}»?`,
      message:
        "В отправленных предложениях сотрудник останется, в списке для новых ответов его не будет.",
      confirmLabel: "Удалить",
      cancelLabel: "Отмена",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      await deleteContact(contact.id);
      onChange(contacts.filter((item) => item.id !== contact.id));
      if (editing === contact.id) setEditing(null);
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const form = (key: string) => (
    <div className="flex flex-col gap-3 bg-[#f7fafd] px-4 py-3.5 md:px-6">
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <div>
          <label htmlFor={`${key}-name`} className={LABEL}>
            Имя
          </label>
          <input
            id={`${key}-name`}
            value={name}
            maxLength={100}
            autoComplete="off"
            onChange={(event) => setName(event.target.value)}
            className={INPUT}
          />
        </div>
        <div>
          <label htmlFor={`${key}-phone`} className={LABEL}>
            Телефон
          </label>
          <input
            id={`${key}-phone`}
            type="tel"
            inputMode="tel"
            value={phone}
            maxLength={32}
            placeholder="+7"
            onChange={(event) => setPhone(event.target.value)}
            className={INPUT}
          />
        </div>
      </div>
      {error ? <FieldError>{error}</FieldError> : null}
      <div className="flex justify-end gap-2">
        <button type="button" disabled={busy} onClick={() => start(null)} className={BTN_LINE}>
          Отмена
        </button>
        <button type="button" disabled={busy} onClick={() => void save()} className={BTN_PRIMARY}>
          Сохранить
        </button>
      </div>
    </div>
  );

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Сотрудники для ответов"
      subtitle="Сотрудники, которых можно выбрать в предложении. Дизайнер увидит только того, кого вы укажете."
    >
      <div className="-mx-4 -my-4 md:-mx-6 md:-my-5">
        {contacts.length === 0 && editing !== "new" ? (
          <p className="m-0 px-4 py-4 text-sm text-neutral-text-secondary md:px-6">
            Сохранённых контактов пока нет.
          </p>
        ) : null}
        <ul className="m-0 list-none p-0">
          {contacts.map((contact) => (
            <li key={contact.id} className="border-b border-gray-100">
              {editing === contact.id ? (
                form(`contact-${contact.id}`)
              ) : (
                <div className="flex min-h-[60px] items-center gap-1 px-4 py-2 md:px-6">
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-bold text-neutral-text">{contact.name}</p>
                    <p className="text-[13px] text-neutral-text-secondary">{contact.phone}</p>
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => start(contact.id, contact)}
                    aria-label={`Изменить: ${contact.name}`}
                    className="flex size-11 shrink-0 items-center justify-center rounded-lg text-neutral-text-secondary transition-colors md:hover:bg-gray-100 md:hover:text-neutral-text"
                  >
                    <Icon name="edit" className="text-xl" />
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void remove(contact)}
                    aria-label={`Удалить: ${contact.name}`}
                    className="flex size-11 shrink-0 items-center justify-center rounded-lg text-neutral-text-secondary transition-colors md:hover:bg-red-50 md:hover:text-red-600"
                  >
                    <Icon name="delete" className="text-xl" />
                  </button>
                </div>
              )}
            </li>
          ))}
        </ul>
        {editing === "new" ? (
          form("contact-new")
        ) : (
          <div className="px-4 py-2 md:px-6">
            <button
              type="button"
              disabled={busy}
              onClick={() => start("new")}
              className="inline-flex min-h-11 items-center gap-2 text-[15px] font-bold text-primary transition-colors md:hover:text-primary-dark"
            >
              <Icon name="person_add" className="text-xl" />
              Добавить сотрудника
            </button>
          </div>
        )}
        {error && editing === null ? (
          <div className="px-4 pb-3 md:px-6">
            <FieldError>{error}</FieldError>
          </div>
        ) : null}
      </div>
    </BottomSheet>
  );
}
