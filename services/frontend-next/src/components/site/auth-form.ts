/**
 * Классы полей форм авторизации: вход, запрос ссылки восстановления, смена
 * пароля по ссылке.
 *
 * Вынесены из LoginClient, когда таких форм стало три. Строки эти в Jinja были
 * скопированы в каждый шаблон целиком, и расхождение уже началось: у поля
 * пароля на `/recover-password` не было тёмной темы, хотя у точно такого же
 * поля на `/login` она была. Собранными в одном месте они разойтись не могут.
 *
 * Не компонент `<AuthInput>`: у полей разная обвязка (значок слева, кнопка
 * глазка справа, счётчик, подсказка под полем), и компонент немедленно оброс
 * бы флагами на каждый из этих случаев. Классы — ровно то общее, что у них
 * есть.
 */

export const INPUT_CLASS =
  "form-input flex w-full rounded-lg border border-neutral-border dark:border-gray-600 bg-white dark:bg-[#111922] h-12 text-base text-neutral-text dark:text-white placeholder:text-neutral-text-secondary dark:placeholder:text-gray-600 focus:outline-none focus:ring-2 focus:ring-primary/50 focus:border-primary transition-all duration-base";

export const LABEL_CLASS =
  "text-neutral-text dark:text-gray-200 text-sm font-medium leading-normal";

export const ICON_CLASS =
  "absolute left-4 top-1/2 -translate-y-1/2 text-neutral-text-secondary dark:text-gray-500";

export const ERROR_CLASS =
  "flex items-center gap-2 p-3 rounded-lg bg-error-bg/50 border border-error-text/10 text-error-text text-sm";

export const SUBMIT_CLASS =
  "flex w-full cursor-pointer items-center justify-center gap-2 rounded-lg h-12 px-5 bg-primary hover:bg-primary-dark text-white text-base font-bold leading-normal tracking-wide shadow-md shadow-primary/20 transition-all duration-base transform active:scale-[0.98]";

export const TOGGLE_CLASS =
  "absolute top-0 right-0 flex h-full items-center justify-center px-4 text-neutral-text-secondary transition-colors hover:text-primary dark:text-gray-500 dark:hover:text-primary";
