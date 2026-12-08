"use client";

import { useEffect, useRef, useState } from "react";

import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import { setFavorite } from "@/lib/expert-catalog";

/**
 * Сердце «в избранное» — одно на все три экрана раздела.
 *
 * Оригиналы держали три копии этого сердца: `catalog.js` рисовал его строкой
 * HTML и правил класс за классом в `setFavoriteButtonState`, `favorites.js` —
 * своей строкой, `product-detail.js` — третьей, перебирая уже десяток классов
 * руками. Копии успели разойтись: в каталоге отказ сервера писался в консоль и
 * сердце возвращалось на место, в избранном отказ не делал вообще ничего —
 * карточка молча оставалась, и выглядело это как «кнопка не нажимается».
 *
 * Здесь запрос, откат и сообщение об отказе в одном месте, а различается только
 * оболочка: `chip` — кружок поверх обложки на плитке, `wide` — кнопка во всю
 * ширину в карточке товара. Флага «я на плитке» внутри нет, есть форма.
 *
 * **Отметка ставится сразу, до ответа сервера.** Дожидаться его значит держать
 * палец на сердце, которое ещё не покраснело, — а это то самое место, где
 * задержка видна лучше всего. Отказ откатывает отметку обратно и говорит об
 * этом вслух: молчаливый откат читается как «нажал мимо».
 *
 * **Залитого сердца в наборе значков нет** (`paths.generated.ts` собран из
 * outlined-контуров), поэтому состояние показывает не заливка значка, а сама
 * кнопка: полупрозрачное белое стекло против сплошного красного. Цветом одним
 * это отличать нельзя — по нему же и не отличишь на чёрно-белом экране, — а
 * фон меняет ещё и форму пятна. Для голоса состояние называет `aria-pressed`.
 */

type Props = {
  productId: number;
  active: boolean;
  /** Новая отметка. Зовётся сразу и второй раз — если сервер отказал. */
  onChange: (next: boolean) => void;
  /**
   * Сервер ответил. Нужен там, где карточка исчезает со своей же кнопкой:
   * на экране избранного товар нельзя убирать из списка по нажатию — вместе с
   * ним размонтировалась бы эта кнопка, и откатывать отказ было бы уже некому.
   * Поэтому список ждёт ответа и убирает карточку здесь.
   */
  onSettled?: (ok: boolean, next: boolean) => void;
  variant?: "chip" | "wide";
};

/** Сколько длится «толчок» сердца при добавлении. */
const POP_MS = 220;

export function FavoriteButton({
  productId,
  active,
  onChange,
  onSettled,
  variant = "chip",
}: Props) {
  const showToast = useToast();
  const [busy, setBusy] = useState(false);
  const [pop, setPop] = useState(false);
  const popTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => {
    if (popTimer.current) clearTimeout(popTimer.current);
  }, []);

  async function toggle(event: React.MouseEvent) {
    // Плитка целиком — ссылка на товар: без этого нажатие по сердцу открывало
    // бы карточку заодно.
    event.preventDefault();
    event.stopPropagation();
    if (busy) return;

    const next = !active;
    setBusy(true);
    onChange(next);
    if (next) {
      setPop(true);
      if (popTimer.current) clearTimeout(popTimer.current);
      popTimer.current = setTimeout(() => setPop(false), POP_MS);
    }

    let ok = true;
    try {
      await setFavorite(productId, next);
    } catch {
      ok = false;
      onChange(!next);
      showToast(
        next ? "Не удалось добавить в избранное" : "Не удалось убрать из избранного",
        "error",
      );
    } finally {
      setBusy(false);
      onSettled?.(ok, next);
    }
  }

  const label = active ? "Убрать из избранного" : "Добавить в избранное";

  if (variant === "wide") {
    return (
      <button
        type="button"
        onClick={toggle}
        disabled={busy}
        aria-pressed={active}
        className={`flex h-12 w-full items-center justify-center gap-2.5 rounded-xl border-2 text-[15px] font-bold transition-[background-color,border-color,color,scale] duration-fast ease-out active:scale-[0.98] disabled:opacity-60 ${
          active
            ? "border-red-200 bg-red-50 text-red-600"
            : "border-gray-200 bg-white text-neutral-text-secondary hover:border-red-200 hover:bg-red-50 hover:text-red-500"
        }`}
      >
        <Icon
          name="favorite"
          className={`text-[22px] transition-transform duration-fast ease-out ${
            pop ? "scale-[1.25]" : "scale-100"
          }`}
        />
        {active ? "В избранном" : "В избранное"}
      </button>
    );
  }

  return (
    <button
      type="button"
      onClick={toggle}
      disabled={busy}
      aria-pressed={active}
      aria-label={label}
      title={label}
      // Кнопка 44px, а видимый кружок 36px: палец попадает по зоне, а глаз
      // видит пятно, которое не закрывает собой обложку.
      className="absolute right-1 top-1 z-10 flex size-11 items-center justify-center disabled:cursor-wait"
    >
      <span
        className={`flex size-9 items-center justify-center rounded-full shadow-sm backdrop-blur transition-[background-color,color,scale] duration-fast ease-out active:scale-90 ${
          active
            ? "bg-red-500 text-white"
            : "bg-white/90 text-neutral-text-secondary hover:bg-white"
        } ${pop ? "scale-[1.18]" : "scale-100"}`}
      >
        <Icon name="favorite" className="text-[19px]" />
      </span>
    </button>
  );
}
