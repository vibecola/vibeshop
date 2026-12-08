/**
 * Способы связи: справочник типов и проверка значений.
 *
 * Жили в `company-profile.ts`, пока такой список заполняла одна форма. Со
 * второй — «Ссылки и мессенджеры» в профиле специалиста — вторая копия
 * означала бы, что почта на одном экране правильная, а на соседнем нет, и что
 * добавленный тип связи появляется только у половины сайта. Сервер и там и там
 * знает про контакт ровно две вещи: `name` и `value`.
 *
 * `company-profile.ts` отдаёт всё это реэкспортом — импорты его файлов из-за
 * переезда не менялись.
 */

/** Что сервер знает про контакт: подпись и значение. */
export type Contact = { name: string; value: string };

/**
 * Типы контактов. `icon` — значок строки в форме: на телефоне тип и значение
 * стоят в две строки, и значок остаётся единственным, по чему строку узнают,
 * не читая подпись типа.
 */
export const CONTACT_TYPES = [
  { value: "email", label: "Email", icon: "mail", inputType: "email", placeholder: "info@company.ru" },
  { value: "telegram", label: "Telegram", icon: "send", inputType: "text", placeholder: "@username или ссылка" },
  { value: "whatsapp", label: "WhatsApp", icon: "chat", inputType: "tel", placeholder: "+7 (999) 123-45-67" },
  { value: "vk", label: "ВКонтакте", icon: "link", inputType: "url", placeholder: "https://vk.com/..." },
  { value: "other", label: "Другое", icon: "alternate_email", inputType: "text", placeholder: "Значение" },
] as const;

export type ContactType = (typeof CONTACT_TYPES)[number]["value"];

/** Тип контакта по его сохранённому имени. Неизвестное имя — «Другое». */
export function contactTypeFor(name: string): ContactType {
  const lower = (name || "").toLowerCase().trim();
  const match = CONTACT_TYPES.find(
    (type) => type.label.toLowerCase() === lower || type.value === lower,
  );
  return match ? match.value : "other";
}

/**
 * Проверка значения по типу. Пустое поле не ошибка: строку могли завести и не
 * дописать, а на сохранении она всё равно отбрасывается целиком.
 */
export function validateContact(type: ContactType, value: string): string | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  if (type === "email") {
    return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)
      ? null
      : "Введите корректный email";
  }
  if (type === "whatsapp") {
    const digits = trimmed.replace(/\D/g, "");
    return /^[\d\s+\-()]+$/.test(trimmed) && digits.length >= 7
      ? null
      : "Введите корректный номер";
  }
  if (type === "vk") {
    return /^https?:\/\/.+/.test(trimmed) || /^[a-zA-Zа-яА-Я0-9]/.test(trimmed)
      ? null
      : "Введите URL или название";
  }
  return null;
}
