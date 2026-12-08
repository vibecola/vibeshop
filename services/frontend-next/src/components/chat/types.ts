import type { IconName } from "@/components/icons";

/**
 * Типы общего мессенджера (`components/chat`). Он не знает ни заявок, ни обращений: каждый
 * экран переводит свои сообщения в эти формы сам (адаптер рядом с экраном) и решает, что
 * в его переписке можно — отвечать, править, прикладывать PDF, какие ещё пункты в меню.
 */

/** Вложение: фото с превью или PDF. Те же поля, что у файлов предложения и проекта. */
export type ChatFile = {
  url: string;
  thumbnail_url: string | null;
  kind: "image" | "pdf";
  original_name: string;
};

export type ChatQuote = { who: string; text: string };

export type ChatMessage = {
  id: number;
  /** Своё сообщение: справа и синее. Решает экран (роль, `is_mine` с сервера). */
  mine: boolean;
  text: string;
  files: ChatFile[];
  quote?: ChatQuote | null;
  createdAt: string;
  edited?: boolean;
  /** Удалено: на месте остаётся серая плашка, действий у неё нет. */
  deleted?: boolean;
  /** Своё сообщение: ещё в пути, дошло или прочитано собеседником. Нет — отметок нет. */
  status?: "sending" | "sent" | "read";
  /** Служебная строка по центру ленты (смена статуса обращения), не пузырь. */
  system?: boolean;
  /** Можно ли править именно это сообщение; по умолчанию — да, если оно своё. */
  editable?: boolean;
};

/** Пункт меню сообщения сверх общих (ответить, копировать, изменить). */
export type ChatAction = {
  icon: IconName;
  label: string;
  run: () => void;
};

/** Подпись сообщения там, где нужен текст: цитата ответа, полоса правки, сводка ветки. */
export function chatPreview(message: { text: string; files: ChatFile[] }): string {
  if (message.text) return message.text;
  if (message.files.length === 0) return "";
  return message.files.every((file) => file.kind === "image") ? "Фото" : "Файл";
}
