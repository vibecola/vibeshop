"use client";

import { Icon } from "@/components/icons/Icon";
import { pluralWord } from "@/lib/format";

/**
 * Строка статуса над списком товаров, когда скрыт профиль компании (вариант А
 * в Products.dc.html). Спокойная, белая: товары ничем не испорчены, им не хватает
 * одного нажатия. После публикации на её месте подтверждение с «Отменить».
 *
 * Остальные причины «покупатели не видят» по-прежнему говорит `HiddenNotice`:
 * их одним нажатием отсюда не исправить.
 */
export type PublishBarState = "hidden" | "published" | "dismissed";

const BUTTON =
  "inline-flex h-10 shrink-0 items-center justify-center rounded-[9px] px-4 text-sm font-semibold transition-colors duration-fast disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary pointer-coarse:h-11";

export function ProfilePublishBar({
  state,
  busy,
  returned,
  onPublish,
  onUndo,
  onDismiss,
}: {
  state: PublishBarState;
  busy: boolean;
  /** Сколько товаров вернулось на витрину; `null` — не знаем, числа не пишем. */
  returned: number | null;
  onPublish: () => void;
  onUndo: () => void;
  onDismiss: () => void;
}) {
  if (state === "dismissed") return null;

  if (state === "hidden") {
    return (
      <div
        role="status"
        className="flex flex-wrap items-center gap-x-3.5 gap-y-2.5 rounded-xl border border-[#E8EAEF] bg-white py-3 pl-4 pr-3"
      >
        <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-[#FBF1DE] text-[#A8690F]">
          <Icon name="visibility_off" className="text-base" />
        </span>
        <p className="min-w-0 flex-[1_1_300px] text-[15px] leading-[1.45] text-[#5E6577]">
          <b className="font-semibold text-neutral-text">Товары не видны покупателям.</b> Профиль компании скрыт.
          Опубликуйте его, и товары появятся в каталоге.
        </p>
        <button
          type="button"
          disabled={busy}
          onClick={onPublish}
          className={`${BUTTON} border border-[#D5D9E2] bg-white text-neutral-text hover:bg-gray-50 active:bg-gray-100 max-sm:w-full`}
        >
          {busy ? <Icon name="progress_activity" className="mr-2 text-base motion-safe:animate-spin" /> : null}
          Опубликовать профиль
        </button>
      </div>
    );
  }

  return (
    <div
      role="status"
      className="proc-rise flex flex-wrap items-center gap-x-3.5 gap-y-2 rounded-xl border border-[#E8EAEF] bg-white py-3 pl-4 pr-3"
    >
      <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-[#E4F4EA] text-[#1E8A4C]">
        <Icon name="check" className="text-base" />
      </span>
      <p className="min-w-0 flex-[1_1_240px] text-[15px] leading-[1.45] text-[#5E6577]">
        <b className="font-semibold text-neutral-text">Профиль опубликован.</b>{" "}
        {returned
          ? `${returned} ${pluralWord(returned, "товар уже", "товара уже", "товаров уже")} в каталоге.`
          : "Покупатели снова видят компанию и её товары."}
      </p>
      <div className="ml-auto flex items-center">
        <button
          type="button"
          disabled={busy}
          onClick={onUndo}
          className={`${BUTTON} px-3 font-normal text-[#5E6577] hover:bg-gray-50 active:bg-gray-100`}
        >
          Отменить
        </button>
        <button
          type="button"
          aria-label="Закрыть"
          onClick={onDismiss}
          className={`${BUTTON} w-10 px-0 text-[#8A90A0] hover:bg-gray-50 active:bg-gray-100 pointer-coarse:w-11`}
        >
          <Icon name="close" className="text-base" />
        </button>
      </div>
    </div>
  );
}
