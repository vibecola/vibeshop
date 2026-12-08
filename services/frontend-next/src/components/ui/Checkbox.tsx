"use client";

import type { InputHTMLAttributes } from "react";

import { Icon } from "@/components/icons";

/**
 * Галочка в рисунке кабинета, на настоящем `<input type="checkbox">`.
 *
 * Сам input прозрачный и лежит поверх квадрата: клик, клавиатура, `<label>` и
 * форма работают как у обычного. Вид близок к системной галочке: тёмная рамка,
 * небольшое скругление, жирная отметка.
 * Кольцо фокуса рисуется по скруглению квадрата и только с клавиатуры. Обводку
 * `@tailwindcss/forms` (рамка и кольцо на `:focus`, то есть и от мыши) input
 * снимает с себя классами: иначе вокруг галочки после клика оставался квадрат.
 */
export function Checkbox({
  className = "",
  ...props
}: Omit<InputHTMLAttributes<HTMLInputElement>, "type">) {
  return (
    <span className={`relative inline-flex size-5 shrink-0 ${className}`}>
      <input
        type="checkbox"
        {...props}
        className="peer absolute inset-0 m-0 size-5 cursor-pointer appearance-none rounded-[5px] border-0 bg-transparent p-0 text-transparent shadow-none outline-none focus:ring-0 focus:ring-offset-0 checked:bg-transparent checked:bg-none disabled:cursor-not-allowed"
      />
      <span
        aria-hidden
        className="pointer-events-none flex size-5 items-center justify-center rounded-[5px] border-2 border-gray-500 bg-white text-white transition-[background-color,border-color] duration-fast ease-out peer-checked:border-primary peer-checked:bg-primary peer-hover:border-gray-700 peer-checked:peer-hover:border-primary peer-focus-visible:ring-2 peer-focus-visible:ring-primary/40 peer-focus-visible:ring-offset-1 peer-disabled:opacity-50 [&>svg]:opacity-0 peer-checked:[&>svg]:opacity-100"
      >
        {/* Контур значка — заливка; обводка тем же цветом делает галочку жирнее. */}
        <Icon
          name="check"
          className="text-[18px] transition-opacity duration-fast ease-out [&_path]:stroke-current [&_path]:stroke-[60]"
        />
      </span>
    </span>
  );
}
