"use client";

import { CopyButton } from "@/components/admin/CopyButton";
import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { plural } from "@/lib/format";
import type { InviteCode } from "@/lib/admin-invite-codes";

/**
 * Что получилось: ссылки на только что созданные коды.
 *
 * Ссылки, а не сами коды: человеку, которого приглашают, отправляют именно
 * ссылку, и она уже содержит код. Сами коды при этом никуда не деваются: они
 * тут же появляются в списке, где их можно скопировать по одному.
 *
 * Поле только для чтения и выделяется целиком по нажатию: `navigator.clipboard`
 * недоступен на http без localhost, и там копирование руками остаётся
 * единственным способом.
 */

type Props = {
  open: boolean;
  codes: InviteCode[];
  onClose: () => void;
};

export function CreatedCodesSheet({ open, codes, onClose }: Props) {
  const urls = codes.map((code) => code.invite_url).filter(Boolean).join("\n");

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Коды созданы"
      subtitle={plural(codes.length, "ссылка", "ссылки", "ссылок")}
      footer={
        <div className="flex items-center justify-end">
          <button
            type="button"
            onClick={onClose}
            className="inline-flex h-10 items-center rounded-lg border border-neutral-border bg-white px-5 text-sm font-medium text-neutral-text transition-colors hover:bg-gray-50"
          >
            Готово
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-3">
        <p className="text-sm text-neutral-text-secondary">
          Скопируйте пригласительные ссылки и передайте их пользователям.
        </p>
        <textarea
          readOnly
          rows={6}
          value={urls}
          aria-label="Пригласительные ссылки"
          onFocus={(event) => event.target.select()}
          className="w-full resize-none rounded-lg bg-[#f0f2f4] px-4 py-3 font-mono text-sm text-neutral-text outline-none focus:ring-2 focus:ring-primary"
        />
        <CopyButton
          value={urls}
          label="Скопировать все ссылки"
          copiedLabel="Скопировано"
          className="w-full bg-primary text-white shadow-sm hover:bg-primary-dark"
        />
      </div>
    </BottomSheet>
  );
}
