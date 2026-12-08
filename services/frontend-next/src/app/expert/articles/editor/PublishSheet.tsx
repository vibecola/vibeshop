/* eslint-disable @next/next/no-img-element */
"use client";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import { plural, type ArticleBlock } from "@/lib/articles";

/**
 * Публикация — список готовности вместо тумблера в шапке.
 *
 * Сервер требует заголовок, обложку и непустое содержание
 * (`_check_publishable` в `api-server/app/services/articles.py`) и отвечает
 * отказом, если чего-то нет. Тумблер, который «не срабатывает», объяснить на
 * телефоне нечем: текст отказа уезжает в тост, а тумблер остаётся выключенным
 * без следа. Список показывает недостающее до нажатия и ведёт прямо к нему.
 *
 * Требования продублированы в `hasContent` и здесь; это осознанный дубль
 * правила, а не второй источник правды: последнее слово всё равно за сервером,
 * и его отказ показывается как есть.
 *
 * Требований у статьи редакции на одно больше: `_check_publishable` добавляет
 * «имя автора», когда у статьи стоит `created_by_admin`. В списке оно
 * появляется там же, где область завела поле автора, и по той же причине:
 * недостающее видно до нажатия, а не после отказа.
 */

export type PublishState = {
  title: string;
  excerpt: string;
  coverUrl: string | null;
  blocks: ArticleBlock[];
  readingMinutes: number;
  contentReady: boolean;
  isPublished: boolean;
  /** Имя, которым статья подписана: у специалиста из профиля, у редакции своё. */
  authorName: string;
  /** Требует ли сервер это имя. Пусто оно бывает у обоих, обязательно — у одного. */
  authorRequired: boolean;
};

type Props = {
  open: boolean;
  onClose: () => void;
  state: PublishState;
  busy: boolean;
  onPublish: () => void;
  onUnpublish: () => void;
  onPreview: () => void;
  /** Перевести курсор к описанию: оно не обязательно, но помогает списку. */
  onFocusExcerpt: () => void;
  /** Перевести курсор к автору. Там, где поля нет, не зовётся. */
  onFocusAuthor: () => void;
};

export function PublishSheet({
  open,
  onClose,
  state,
  busy,
  onPublish,
  onUnpublish,
  onPreview,
  onFocusExcerpt,
  onFocusAuthor,
}: Props) {
  const titleReady = state.title.trim() !== "";
  const coverReady = state.coverUrl !== null;
  const authorReady = !state.authorRequired || state.authorName.trim() !== "";
  const ready = titleReady && coverReady && state.contentReady && authorReady;

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title={state.isPublished ? "Статья опубликована" : "Публикация"}
      subtitle={
        state.isPublished
          ? "Её видно в приложении и по ссылке"
          : "Статья появится в приложении и по ссылке сразу"
      }
    >
      <div className="flex flex-col">
        {state.authorRequired ? (
          <Check
            done={authorReady}
            label="Автор"
            hint={
              authorReady
                ? state.authorName.trim()
                : "Имя, которым статья будет подписана у читателя"
            }
            action={
              authorReady
                ? undefined
                : {
                    label: "Указать",
                    run: () => {
                      onClose();
                      onFocusAuthor();
                    },
                  }
            }
          />
        ) : null}
        <Check
          done={titleReady}
          label="Заголовок"
          hint={titleReady ? state.title.trim() : "Без него статью не найти"}
        />
        <Check
          done={coverReady}
          label="Обложка"
          hint={coverReady ? "Загружена" : "Нужна для публикации"}
        />
        <Check
          done={state.contentReady}
          label="Текст статьи"
          hint={
            state.contentReady
              ? `${state.blocks.length} ${plural(state.blocks.length, "блок", "блока", "блоков")} · ${state.readingMinutes} мин чтения`
              : "Добавьте хотя бы один блок с текстом"
          }
        />
        <Check
          done={state.excerpt.trim() !== ""}
          optional
          label="Краткое описание"
          hint={
            state.excerpt.trim()
              ? state.excerpt.trim()
              : "Необязательно. Без него в списке покажем начало статьи"
          }
          action={
            state.excerpt.trim()
              ? undefined
              : {
                  label: "Добавить",
                  run: () => {
                    onClose();
                    onFocusExcerpt();
                  },
                }
          }
        />
      </div>

      {/* Как статья встанет в списке: обложка, заголовок, автор, время
          чтения. Это то же самое, что увидит читатель в ленте. */}
      <div className="mt-3 flex items-center gap-3 rounded-xl border border-gray-200 bg-[#fafbfc] p-3 dark:border-gray-700 dark:bg-gray-800">
        {state.coverUrl ? (
          <img
            src={state.coverUrl}
            alt=""
            className="h-[54px] w-[72px] shrink-0 rounded-lg object-cover"
          />
        ) : (
          <span className="h-[54px] w-[72px] shrink-0 rounded-lg bg-[#f0f2f4] dark:bg-gray-700" />
        )}
        <span className="min-w-0 flex-1">
          <span className="mb-1 block text-[11px] font-bold uppercase tracking-[0.06em] text-gray-400">
            Так увидят в приложении
          </span>
          <span className="line-clamp-2 block text-sm font-bold leading-[1.35] text-neutral-text dark:text-white">
            {state.title.trim() || "Без названия"}
          </span>
          <span className="mt-0.5 block text-xs text-neutral-text-secondary">
            {[state.authorName, `${state.readingMinutes || 1} мин`].filter(Boolean).join(" · ")}
          </span>
        </span>
      </div>

      <div className="mt-4 flex flex-col gap-2">
        {state.isPublished ? (
          <button
            type="button"
            disabled={busy}
            onClick={onUnpublish}
            className="flex h-12 items-center justify-center rounded-lg border border-gray-200 bg-white text-[15px] font-semibold text-neutral-text disabled:opacity-50 dark:border-gray-600 dark:bg-transparent dark:text-white"
          >
            Снять с публикации
          </button>
        ) : (
          <button
            type="button"
            disabled={!ready || busy}
            onClick={onPublish}
            className="flex h-12 items-center justify-center rounded-lg bg-primary text-[15px] font-bold text-white transition-colors hover:bg-primary-dark disabled:opacity-40"
          >
            {busy ? "Публикуем" : "Опубликовать"}
          </button>
        )}
        <button
          type="button"
          onClick={() => {
            onClose();
            onPreview();
          }}
          className="flex h-12 items-center justify-center gap-2 rounded-lg border border-gray-200 bg-white text-[15px] font-semibold text-neutral-text dark:border-gray-600 dark:bg-transparent dark:text-white"
        >
          <Icon name="visibility" className="text-xl text-neutral-text-secondary" />
          Посмотреть как читатель
        </button>
      </div>
    </BottomSheet>
  );
}

function Check({
  done,
  label,
  hint,
  optional,
  action,
}: {
  done: boolean;
  label: string;
  hint: string;
  optional?: boolean;
  action?: { label: string; run: () => void };
}) {
  return (
    <div className="flex min-h-[52px] items-center gap-3 py-1.5">
      <span
        className={`flex size-7 shrink-0 items-center justify-center rounded-full ${
          done
            ? "bg-green-100 text-green-600"
            : optional
              ? "border border-dashed border-gray-300 text-gray-400"
              : "bg-amber-100 text-amber-600"
        }`}
      >
        {done ? (
          <Icon name="check" className="text-base" />
        ) : optional ? null : (
          <Icon name="priority_high" className="text-base" />
        )}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-[15px] font-semibold text-neutral-text dark:text-white">
          {label}
        </span>
        <span className="line-clamp-2 block text-xs text-neutral-text-secondary">{hint}</span>
      </span>
      {action ? (
        <button
          type="button"
          onClick={action.run}
          className="inline-flex h-9 shrink-0 items-center rounded-lg bg-[#f0f2f4] px-3 text-[13px] font-bold text-primary dark:bg-gray-800"
        >
          {action.label}
        </button>
      ) : null}
    </div>
  );
}
