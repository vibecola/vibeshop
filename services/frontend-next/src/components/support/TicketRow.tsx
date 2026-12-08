"use client";

import { Icon } from "@/components/icons";
import type { AuthorKind, AuthorRole, TicketStatus } from "@/lib/support";

import { KindBadge, StatusChip, UnreadBadge, listTime } from "./ui";

/**
 * Строка списка обращений — одна на кабинет и на админскую очередь.
 *
 * Вторая строка с началом последнего сообщения — не украшение: без неё список
 * знает только заголовок, заведённый один раз при создании, и на вопрос «что
 * там нового» не отвечает вовсе. Поля `last_message_preview` и
 * `last_message_author_role` появились в API ради неё.
 *
 * Пустое превью при заполненной роли значит «сообщение было из одних
 * фотографий» — отдельного признака для этого нет и не нужно.
 */

type Props = {
  title: string;
  status: TicketStatus;
  lastMessageAt: string;
  preview: string;
  previewAuthor: AuthorRole | null;
  /** Как подписать собственную реплику в превью: «Вы» у автора, «Вы» у админа. */
  mineRole: AuthorRole;
  /** Кто написал чужую реплику: «Поддержка» в кабинете, имя автора в админке. */
  peerLabel: string;
  unread: number;
  active: boolean;
  onClick: () => void;
  /** Только в админской очереди: автор обращения и кто его ведёт. */
  author?: { name: string; kind: AuthorKind };
  assignee?: string | null;
};

export function TicketRow({
  title,
  status,
  lastMessageAt,
  preview,
  previewAuthor,
  mineRole,
  peerLabel,
  unread,
  active,
  onClick,
  author,
  assignee,
}: Props) {
  const previewText =
    previewAuthor === null
      ? "Пока нет сообщений"
      : preview || "Фотография";
  const previewPrefix =
    previewAuthor === null
      ? ""
      : previewAuthor === "system"
        ? ""
        : previewAuthor === mineRole
          ? "Вы: "
          : `${peerLabel}: `;

  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={active ? "true" : undefined}
      className={`flex w-full items-start gap-3 border-b border-gray-100 px-4 py-3 text-left transition-colors ${
        active ? "bg-primary/5" : "hover:bg-gray-50"
      }`}
    >
      <div className="min-w-0 flex-1">
        <div className="flex items-start gap-2">
          <span
            className={`min-w-0 flex-1 truncate text-sm leading-snug ${
              unread > 0 ? "font-bold text-neutral-text" : "font-semibold text-neutral-text"
            }`}
          >
            {title}
          </span>
          <span className="shrink-0 pt-0.5 text-[11px] text-neutral-text-secondary">
            {listTime(lastMessageAt)}
          </span>
        </div>

        {author ? (
          <div className="mt-1 flex items-center gap-1.5">
            <span className="min-w-0 truncate text-xs text-neutral-text-secondary">
              {author.name}
            </span>
            <KindBadge kind={author.kind} />
          </div>
        ) : null}

        <div className="mt-1 flex items-center gap-2">
          <span className="min-w-0 flex-1 truncate text-xs text-neutral-text-secondary">
            {previewPrefix}
            {previewText}
          </span>
          <UnreadBadge count={unread} />
        </div>

        <div className="mt-1.5 flex items-center gap-2">
          <StatusChip status={status} />
          {assignee ? (
            <span className="inline-flex min-w-0 items-center gap-1 truncate text-[11px] text-neutral-text-secondary">
              <Icon name="person" className="text-[13px]" />
              {assignee}
            </span>
          ) : null}
        </div>
      </div>
    </button>
  );
}
