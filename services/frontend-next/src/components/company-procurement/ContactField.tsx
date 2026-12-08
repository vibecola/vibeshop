"use client";

import { useCallback, useId, useRef, useState } from "react";

import { POPOVER_SURFACE, popoverMotion, useDismiss } from "@/components/admin/popover";
import { FieldError } from "@/components/cabinet/FieldError";
import { INPUT } from "./field";
import { Icon } from "@/components/icons";
import { Checkbox } from "@/components/ui/Checkbox";
import type { CompanyContact } from "@/lib/procurement-company";

import { ContactsDialog } from "./ContactsDialog";

const LABEL = "mb-1.5 block text-[13px] font-bold text-neutral-text";

/** Тот же ключ, что у сервера (`procurement_contacts.phone_key`): без пробелов, дефисов и скобок. */
export function phoneKey(phone: string): string {
  return phone.replace(/[\s\-()]/g, "");
}

/**
 * «Кому звонить дизайнеру»: имя свободным вводом и списком сохранённых. Выбор
 * из списка заполняет и имя, и телефон. Из профиля компании ничего не
 * подставляется: звонить должны тому, кто ведёт проект, а не на общий номер.
 */
export function ContactField({
  name,
  phone,
  onName,
  onPhone,
  contacts,
  onContacts,
  remember,
  onRemember,
  showRemember,
  error,
  idPrefix,
  nameLabel = "Имя",
  fieldsClassName = "grid grid-cols-1 gap-3 md:grid-cols-2 md:gap-4",
  inputClassName = INPUT,
  nameError,
  phoneError,
}: {
  name: string;
  phone: string;
  onName: (value: string) => void;
  onPhone: (value: string) => void;
  contacts: CompanyContact[];
  onContacts: (contacts: CompanyContact[]) => void;
  remember: boolean;
  onRemember: (value: boolean) => void;
  /** Галочка не нужна, когда такой телефон уже сохранён. */
  showRemember: boolean;
  error?: React.ReactNode;
  idPrefix?: string;
  nameLabel?: string;
  fieldsClassName?: string;
  inputClassName?: string;
  nameError?: string;
  phoneError?: string;
}) {
  const generatedId = useId();
  const id = idPrefix ?? generatedId;
  const listId = `${id}-list`;
  const box = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [dialog, setDialog] = useState(false);
  const [active, setActive] = useState(-1);
  const close = useCallback(() => {
    setOpen(false);
    setActive(-1);
  }, []);
  useDismiss(open, box, close);

  const needle = name.trim().toLowerCase();
  // Совпадение по имени сужает список; точное имя выбранного показывает всех.
  const exact = contacts.some((contact) => contact.name.toLowerCase() === needle);
  const shown =
    needle && !exact
      ? contacts.filter((contact) => contact.name.toLowerCase().includes(needle))
      : contacts;

  function pick(contact: CompanyContact) {
    onName(contact.name);
    onPhone(contact.phone);
    close();
  }

  function onKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setOpen(true);
      setActive((index) => Math.min(index + 1, shown.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((index) => Math.max(index - 1, 0));
    } else if (event.key === "Enter" && open && active >= 0 && shown[active]) {
      event.preventDefault();
      pick(shown[active]);
    }
  }

  return (
    <div className={fieldsClassName}>
      <div ref={box} className="relative">
        <label htmlFor={`${id}-name`} className={LABEL}>
          {nameLabel}
        </label>
        <div className="relative">
          <input
            id={`${id}-name`}
            role="combobox"
            aria-expanded={open}
            aria-controls={listId}
            aria-autocomplete="list"
            aria-invalid={Boolean(nameError)}
            aria-describedby={nameError ? `${id}-name-error` : undefined}
            aria-activedescendant={open && active >= 0 ? `${id}-opt-${active}` : undefined}
            autoComplete="off"
            maxLength={100}
            placeholder="Имя сотрудника"
            value={name}
            onFocus={() => setOpen(true)}
            onChange={(event) => {
              onName(event.target.value);
              setOpen(true);
              setActive(-1);
            }}
            onKeyDown={onKeyDown}
            className={`${inputClassName} pr-12`}
          />
          <button
            type="button"
            tabIndex={-1}
            aria-label="Сохранённые контакты"
            onClick={() => setOpen((value) => !value)}
            className="absolute inset-y-0 right-0 flex w-11 items-center justify-center text-neutral-text-secondary"
          >
            <Icon
              name="keyboard_arrow_down"
              className={`text-xl transition-transform duration-fast ${open ? "rotate-180" : ""}`}
            />
          </button>
        </div>
        {nameError ? <FieldError id={`${id}-name-error`}>{nameError}</FieldError> : null}
        <div
          id={listId}
          role="listbox"
          aria-label="Сохранённые контакты"
          className={`absolute inset-x-0 top-full z-40 mt-1.5 max-h-72 overflow-y-auto py-1.5 ${POPOVER_SURFACE} ${popoverMotion(open)}`}
        >
          <p className="px-3.5 pb-1 pt-1.5 text-xs text-neutral-text-secondary">
            Сохранённые контакты
          </p>
          {contacts.length === 0 ? (
            <p className="px-3.5 py-2 text-sm text-neutral-text-secondary">
              Пока никого. Сохраните после ответа.
            </p>
          ) : shown.length === 0 ? (
            <p className="px-3.5 py-2 text-sm text-neutral-text-secondary">Нет такого в списке</p>
          ) : (
            shown.map((contact, index) => (
              <div
                key={contact.id}
                id={`${id}-opt-${index}`}
                role="option"
                aria-selected={index === active}
                // mousedown не даёт полю потерять фокус (список не закроется раньше выбора),
                // а выбирает click: палец, начавший прокрутку, контакт не выбирает.
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => pick(contact)}
                className={`flex min-h-11 cursor-pointer flex-col justify-center px-3.5 py-1.5 ${
                  index === active ? "bg-primary/10" : "md:hover:bg-gray-50"
                }`}
              >
                <span className="text-sm font-bold text-neutral-text">{contact.name}</span>
                <span className="text-[13px] text-neutral-text-secondary">{contact.phone}</span>
              </div>
            ))
          )}
          <div className="mt-1 border-t border-gray-100 px-3.5 pt-1">
            <button
              type="button"
              onClick={() => {
                close();
                setDialog(true);
              }}
              className="inline-flex min-h-11 items-center text-[13px] font-bold text-primary md:hover:text-primary-dark"
            >
              Изменить список
            </button>
          </div>
        </div>
      </div>

      <div>
        <label htmlFor={`${id}-phone`} className={LABEL}>
          Телефон
        </label>
        <input
          id={`${id}-phone`}
          aria-invalid={Boolean(phoneError)}
          aria-describedby={phoneError ? `${id}-phone-error` : undefined}
          type="tel"
          inputMode="tel"
          autoComplete="off"
          maxLength={32}
          placeholder="+7"
          value={phone}
          onChange={(event) => onPhone(event.target.value)}
          className={inputClassName}
        />
        {phoneError ? <FieldError id={`${id}-phone-error`}>{phoneError}</FieldError> : null}
      </div>

      {error ? <div className="md:col-span-2">{error}</div> : null}

      {showRemember ? (
        <label className="col-span-full flex min-h-11 cursor-pointer items-center gap-2.5 text-sm text-neutral-text">
          <Checkbox checked={remember} onChange={(event) => onRemember(event.target.checked)} />
          Запомнить для следующих ответов
        </label>
      ) : null}

      <ContactsDialog
        open={dialog}
        onClose={() => setDialog(false)}
        contacts={contacts}
        onChange={onContacts}
      />
    </div>
  );
}
