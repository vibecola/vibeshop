"use client";

import { useEffect, useRef, useState } from "react";

/**
 * Экран пин-кода — второй рубеж поверх обычного входа админа.
 *
 * Раздел показывает чужие деньги, поэтому одной admin-куки мало: пин
 * обменивается на токен раздела, который живёт в Redis 30 минут.
 *
 * Одно поле, а не шесть ячеек (общий `ui/CodeInput` здесь намеренно не
 * используется): у ячеек непредсказуемо ведут себя автозаполнение и вставка из
 * менеджера паролей, а длину пина задаёт конфиг сервера (`code_length`) —
 * компонент же жёстко рассчитан на шесть цифр.
 */

type Props = {
  codeLength: number;
  error: string;
  busy: boolean;
  onSubmit: (code: string) => void;
  onChange: () => void;
};

export function LockScreen({ codeLength, error, busy, onSubmit, onChange }: Props) {
  const [code, setCode] = useState("");
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    input.current?.focus();
  }, []);

  // Неверный пин стирает поле: следующая попытка начинается с пустого, а не с
  // правки чужой опечатки.
  useEffect(() => {
    if (error) setCode("");
  }, [error]);

  return (
    <section className="flex flex-col items-center justify-center py-10">
      <div className="flex w-full max-w-[440px] flex-col items-center gap-5 rounded-2xl border border-neutral-border bg-white p-5 text-center shadow-lg sm:p-9">
        <div className="flex size-16 items-center justify-center rounded-2xl bg-primary/10">
          <span className="material-symbols-outlined text-[34px] text-primary">lock</span>
        </div>

        <div className="flex flex-col gap-2">
          <h2 className="text-xl font-bold text-neutral-text sm:text-[22px]">
            Раздел «Платежи» защищён
          </h2>
          <p className="max-w-[340px] text-sm leading-relaxed text-neutral-text-secondary">
            Введите пин-код для доступа. Это дополнительная защита поверх обычного входа:
            раздел работает с деньгами клиентов.
          </p>
        </div>

        <form
          className="flex w-full flex-col gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (code) onSubmit(code);
          }}
        >
          <div className="relative">
            <span className="material-symbols-outlined absolute left-3 top-1/2 -translate-y-1/2 text-xl text-gray-400">
              key
            </span>
            <input
              ref={input}
              type="password"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={codeLength}
              placeholder="Пин-код"
              value={code}
              onChange={(event) => {
                // Только цифры: пин вводится с цифровой клавиатуры, и всё
                // остальное — заведомый промах.
                setCode(event.target.value.replace(/\D/g, ""));
                onChange();
              }}
              className="w-full rounded-xl border-[1.5px] border-neutral-border bg-gray-50 py-3 pl-10 pr-4 text-base font-semibold tracking-[0.4em] text-neutral-text outline-none transition-colors focus:border-primary focus:bg-white"
            />
          </div>

          {error ? (
            <p className="flex items-center gap-1.5 text-left text-[13px] font-semibold text-error-text">
              <span className="material-symbols-outlined text-base">error</span>
              <span>{error}</span>
            </p>
          ) : null}

          <button
            type="submit"
            disabled={busy || !code}
            className="w-full rounded-xl bg-primary py-3 text-[15px] font-bold text-white transition-colors hover:bg-primary-dark disabled:cursor-not-allowed disabled:opacity-60"
          >
            {busy ? "Проверяем" : "Открыть раздел"}
          </button>
        </form>

        <div className="flex items-center gap-2 rounded-lg bg-gray-100 px-3 py-2 text-xs text-gray-400">
          <span className="material-symbols-outlined text-base">schedule</span>
          Доступ запоминается на 30 мин, затем пин спросят снова
        </div>
      </div>
    </section>
  );
}
