"use client";

import { useRef, useState } from "react";

/**
 * Ввод шестизначного кода подтверждения — порт `setupCodeInputs` из account.js.
 *
 * Шесть полей, а не одно: так код читается блоками и на телефоне открывается
 * цифровая клавиатура на каждом. Всё остальное — попытка сделать шесть полей
 * такими же удобными, как одно:
 *
 *   • вставка кода из письма распределяется по полям, откуда бы её ни начали;
 *   • Backspace в пустом поле возвращает в предыдущее и стирает его — иначе
 *     исправить опечатку можно только мышью;
 *   • Enter отправляет, не дожидаясь шестой цифры под курсором.
 *
 * Цифры хранятся здесь, а наружу отдаётся склеенная строка. Позиция цифры
 * важна, а в строке её не выразить: стерев цифру в середине, «1_3» пришлось бы
 * отличать от «13», и код молча съезжал бы влево. Родителю же нужен только
 * готовый код, и неполный он узнаёт по длине.
 *
 * Очистить поля (после неверного кода или повторной отправки) — сменить `key`
 * компонента: это ровно тот случай, для которого React их и придумал.
 */

const LENGTH = 6;

type Props = {
  /** Код целиком; строка короче шести цифр означает «ещё не заполнен». */
  onChange: (code: string) => void;
  onSubmit?: () => void;
  autoFocus?: boolean;
};

export function CodeInput({ onChange, onSubmit, autoFocus = false }: Props) {
  const [digits, setDigits] = useState<string[]>(() => Array(LENGTH).fill(""));
  const refs = useRef<(HTMLInputElement | null)[]>([]);

  function focus(index: number) {
    refs.current[Math.max(0, Math.min(LENGTH - 1, index))]?.focus();
  }

  function apply(next: string[]) {
    setDigits(next);
    onChange(next.join(""));
  }

  function write(index: number, raw: string) {
    const digitsOnly = raw.replace(/\D/g, "");
    const next = [...digits];

    if (!digitsOnly) {
      next[index] = "";
      apply(next);
      return;
    }

    for (let k = 0; k < digitsOnly.length && index + k < LENGTH; k++) {
      next[index + k] = digitsOnly[k];
    }
    apply(next);
    focus(index + digitsOnly.length);
  }

  return (
    <div className="flex items-center gap-2">
      {digits.map((digit, index) => (
        <input
          key={index}
          ref={(node) => {
            refs.current[index] = node;
          }}
          value={digit}
          inputMode="numeric"
          // Первое поле принимает весь код целиком: вставка чаще всего
          // начинается именно с него, и maxLength=1 обрезал бы её до цифры.
          maxLength={index === 0 ? LENGTH : 1}
          autoFocus={autoFocus && index === 0}
          aria-label={`Цифра ${index + 1} из ${LENGTH}`}
          onChange={(event) => write(index, event.target.value)}
          onFocus={(event) => event.target.select()}
          onKeyDown={(event) => {
            if (event.key === "Backspace" && !digits[index] && index > 0) {
              event.preventDefault();
              const next = [...digits];
              next[index - 1] = "";
              apply(next);
              focus(index - 1);
            } else if (event.key === "ArrowLeft") {
              focus(index - 1);
            } else if (event.key === "ArrowRight") {
              focus(index + 1);
            } else if (event.key === "Enter") {
              onSubmit?.();
            }
          }}
          className="h-12 w-11 rounded-lg border-none bg-[#f0f2f4] text-center text-lg font-bold text-neutral-text transition-all focus:bg-white focus:ring-2 focus:ring-primary"
        />
      ))}
    </div>
  );
}

export const CODE_LENGTH = LENGTH;
