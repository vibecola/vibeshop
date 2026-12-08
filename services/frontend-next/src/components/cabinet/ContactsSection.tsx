"use client";

import { useState } from "react";

import {
  CONTACT_TYPES,
  contactTypeFor,
  validateContact,
  type Contact,
  type ContactType,
} from "@/lib/contacts";

import { FormSelect, type FormSelectOption } from "@/components/ui/FormSelect";

import { AddButton, FIELD, Section, SectionBody, SectionHead, SectionCount } from "./sections";

/**
 * Контакты: почта и мессенджеры. У компании график работы уехал отсюда в свою
 * секцию — см. `HoursSection`.
 *
 * Секция одна на профиль компании и профиль специалиста: сервер там и там
 * хранит про контакт ровно две вещи (`name` и `value`), список ведут одинаково,
 * и различаются только лимит и подписи — они и приезжают пропами. Вторая копия
 * означала бы, что мессенджер, добавленный в справочник, появляется у половины
 * сайта, а проверка почты работает через раз.
 *
 * Тип контакта хранится не отдельным полем, а выводится из его имени —
 * `contactTypeFor`. Сервер знает про контакт ровно две вещи, `name` и `value`,
 * и заводить в форме третью значило бы придумать состояние, которого негде
 * сохранить: после перезагрузки страницы оно всё равно вывелось бы из имени.
 *
 * Строка на телефоне двухэтажная: тип и корзина сверху, значение во всю ширину
 * снизу. Одним рядом (тип 128px, поле, корзина) на 320px значению оставалось
 * 116 пикселей, а адрес почты в них не помещается никогда. Выше md строка
 * снова одна: там ширины хватает, а лишний перенос растянул бы список из
 * десяти контактов вдвое.
 */

const TYPE_OPTIONS: FormSelectOption<ContactType>[] = CONTACT_TYPES.map((item) => ({
  value: item.value,
  title: item.label,
  icon: <span className="material-symbols-outlined text-[19px]">{item.icon}</span>,
}));

type Props = {
  contacts: Contact[];
  onContactsChange: (contacts: Contact[]) => void;
  /** Сколько контактов примет сервер: у компании десять, у специалиста три. */
  max: number;
  /**
   * Подписи задаёт вызывающий экран, и умолчаний здесь нет намеренно: с
   * умолчанием общий файл знал бы, кто его открыл чаще, — и второй экран
   * получал бы текст про чужую страницу.
   */
  title: string;
  sub: string;
  emptyText: string;
  addLabel: string;
  /**
   * Без карточки: секция стоит ВНУТРИ чужой карточки — шага онбординга.
   *
   * Карточка в карточке на телефоне читается как две слипшиеся по ошибке, и
   * это та же болезнь, из-за которой из шапки секции убрали полосу-разделитель.
   * Заводить ради шага вторую копию списка контактов нельзя: справочник типов,
   * проверка почты и двухэтажная строка тогда разъедутся между профилем и
   * мастером настройки. Умолчание — прежняя карточка, поэтому оба профиля
   * ничего не заметили.
   */
  bare?: boolean;
};

export function ContactsSection({
  contacts,
  onContactsChange,
  max,
  title,
  sub,
  emptyText,
  addLabel,
  bare = false,
}: Props) {
  // Ошибки контактов показываются после ухода из поля и гаснут на вводе — как
  // в оригинале. Ключ — индекс строки.
  const [errors, setErrors] = useState<Record<number, string>>({});

  function update(index: number, patch: Partial<Contact>) {
    onContactsChange(
      contacts.map((contact, i) => (i === index ? { ...contact, ...patch } : contact)),
    );
    setErrors((prev) => {
      if (!(index in prev)) return prev;
      const next = { ...prev };
      delete next[index];
      return next;
    });
  }

  function remove(index: number) {
    onContactsChange(contacts.filter((_, i) => i !== index));
    setErrors({});
  }

  function add() {
    if (contacts.length >= max) return;
    onContactsChange([...contacts, { name: CONTACT_TYPES[0].label, value: "" }]);
  }

  function changeType(index: number, type: ContactType) {
    // Имя контакта и есть его тип: у «Другое» человек вписывает своё, у
    // остального оно берётся из подписи типа.
    update(index, { name: type === "other" ? "" : labelOf(type) });
  }

  function checkOnBlur(index: number, contact: Contact) {
    const error = validateContact(contactTypeFor(contact.name), contact.value);
    setErrors((prev) => (error ? { ...prev, [index]: error } : prev));
  }

  const rows = (
    <>
      {contacts.map((contact, index) => {
        const type = contactTypeFor(contact.name);
        const meta = CONTACT_TYPES.find((item) => item.value === type)!;
        const error = errors[index];
        return (
          <div
            key={index}
            // Полоса между строками, а не рамка вокруг каждой: рамка внутри
            // рамки карточки читается как вложенная карточка, и на телефоне
            // список контактов превращался в лесенку из коробок.
            className="flex flex-wrap items-start gap-2 border-t border-gray-100 pt-3 first:border-0 first:pt-0 md:flex-nowrap md:border-0 md:pt-0"
          >
            <div className="order-1 min-w-0 flex-1 md:order-none md:w-44 md:flex-none">
              <FormSelect<ContactType>
                tone="filled"
                value={type}
                ariaLabel="Тип контакта"
                options={TYPE_OPTIONS}
                onChange={(next) => changeType(index, next)}
                className="pl-3 pr-2.5 font-medium"
              />
            </div>

            <button
              type="button"
              title="Удалить"
              aria-label="Удалить контакт"
              onClick={() => remove(index)}
              className="order-2 flex size-11 shrink-0 items-center justify-center rounded-lg text-gray-400 transition-colors md:order-last md:size-10 md:hover:bg-red-50 md:hover:text-red-500"
            >
              <span className="material-symbols-outlined text-xl">delete</span>
            </button>

            {type === "other" ? (
              <div className="order-3 w-full md:order-none md:w-36 md:shrink-0">
                <input
                  type="text"
                  value={contact.name}
                  placeholder="Название"
                  aria-label="Название контакта"
                  onChange={(event) => update(index, { name: event.target.value })}
                  className={FIELD}
                />
              </div>
            ) : null}

            <div className="order-4 w-full min-w-0 md:order-none md:w-auto md:flex-1">
              <input
                type={meta.inputType}
                value={contact.value}
                placeholder={meta.placeholder}
                aria-label={`Значение контакта ${meta.label}`}
                onChange={(event) => update(index, { value: event.target.value })}
                onBlur={() => checkOnBlur(index, contact)}
                className={FIELD}
              />
              {error ? <p className="mt-1 text-xs text-red-500">{error}</p> : null}
            </div>
          </div>
        );
      })}

      {contacts.length === 0 ? (
        <p className="text-sm leading-snug text-neutral-text-secondary">{emptyText}</p>
      ) : null}

      <AddButton onClick={add} disabled={contacts.length >= max}>
        {addLabel}
      </AddButton>
    </>
  );

  if (bare) {
    return (
      <div className="flex flex-col gap-3">
        <div className="flex items-baseline justify-between gap-3">
          <div className="min-w-0">
            <p className="text-[15px] font-bold leading-tight text-neutral-text">{title}</p>
            <p className="mt-0.5 text-[13px] leading-snug text-neutral-text-secondary">{sub}</p>
          </div>
          <SectionCount value={contacts.length} max={max} />
        </div>
        {rows}
      </div>
    );
  }

  return (
    <Section>
      <SectionHead
        icon="alternate_email"
        title={title}
        sub={sub}
        right={<SectionCount value={contacts.length} max={max} />}
      />
      <SectionBody className="flex flex-col gap-3">{rows}</SectionBody>
    </Section>
  );
}

function labelOf(type: ContactType): string {
  return CONTACT_TYPES.find((item) => item.value === type)?.label ?? "Другое";
}
