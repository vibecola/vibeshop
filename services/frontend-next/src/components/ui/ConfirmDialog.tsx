"use client";

import { createContext, useCallback, useContext, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { haptic } from "@/lib/haptics";

/**
 * Подтверждение вместо `window.confirm`.
 *
 * Старый edit-product.js спрашивал через `confirm()` в трёх местах: удаление
 * товара, открепление от группы, удаление предложенной категории. Нативный
 * диалог блокирует поток, выглядит как системное окно браузера и не переносит
 * ни оформления, ни текста кнопок — поэтому в этом коде его быть не должно.
 *
 * **Поверхность — общая шторка кабинета**, а не своё окно посреди экрана: на
 * телефоне вопрос выезжает снизу, к большому пальцу, и утягивается обратно
 * жестом; выше 768px это тот же диалог, что был. Своё затемнение, свой Escape и
 * своя рамка здесь были четвёртой копией того, что уже лежит в
 * `components/cabinet/BottomSheet`, — и первой, которая разъехалась бы с
 * остальными. Вопрос этот стоит в кабинете чаще любой другой шторки (удаление
 * проекта, товара, статьи, сброс правок, отвязка категории), и выглядеть он
 * обязан ровно как соседние.
 *
 * Обещание разрешается ровно один раз: закрыли крестиком, Escape, нажатием по
 * фону или жестом — это «нет», и вызывающая сторона получает `false`, а не
 * зависший await. Новый вопрос поверх незакрытого тоже отвечает «нет» за
 * предыдущий: иначе его `await` не разрешился бы никогда.
 *
 * Настройки прошлого вопроса живут и после ответа: шторка уезжает вниз
 * переходом, и стереть её текст в момент нажатия значило бы показать пустую
 * рамку на всё время ухода.
 *
 * **Шторка уходит порталом в `<body>`.** Вопрос задают и из шторки, которая
 * сама стоит порталом, — переключатель аккаунтов на телефоне
 * (`cabinet/AccountSwitcher`). Шторки одного слоя (`z-50`) перекрывают друг
 * друга порядком в документе, и вопрос, оставшийся в дереве провайдера, лёг бы
 * под ту, из которой его задали. Портал ставит его последним, то есть сверху.
 * Появляется он только после вызова `confirm`, то есть в браузере, и
 * `document` к этому моменту есть всегда.
 */

type ConfirmOptions = {
  title: string;
  message?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  /** Красная кнопка для необратимых действий (удаление). */
  danger?: boolean;
  icon?: string;
};

const ConfirmContext = createContext<
  ((options: ConfirmOptions) => Promise<boolean>) | null
>(null);

export function ConfirmProvider({ children }: { children: React.ReactNode }) {
  const [pending, setPending] = useState<ConfirmOptions | null>(null);
  const [open, setOpen] = useState(false);
  const resolveRef = useRef<((ok: boolean) => void) | null>(null);

  const settle = useCallback((ok: boolean) => {
    const resolve = resolveRef.current;
    resolveRef.current = null;
    setOpen(false);
    resolve?.(ok);
  }, []);

  const confirm = useCallback(
    (options: ConfirmOptions) =>
      new Promise<boolean>((resolve) => {
        resolveRef.current?.(false);
        resolveRef.current = resolve;
        setPending(options);
        setOpen(true);
        // Вопрос — это остановка, и стук о ней приходит раньше картинки.
        // Особенно на уходе с несохранёнными правками: там человек нажал
        // ссылку, страница НЕ ушла, и первый кадр выглядит ровно как до
        // нажатия. Сам `useUnsavedGuard` не стучит и стучать не должен — он
        // спрашивает через этот диалог, и второй такт на том же нажатии был
        // бы вторым мнением о том, что произошло.
        haptic("warn");
      }),
    [],
  );

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {pending
        ? createPortal(
        <BottomSheet
          open={open}
          onClose={() => settle(false)}
          title={pending.title}
          footer={
            <div className="flex gap-2.5">
              {/* Фокус первой получает «Отмена» на опасном вопросе и
                  подтверждение на обычном. Раньше `autoFocus` стоял на
                  подтверждении всегда, и Enter сразу после «Удалить товар?»
                  удалял. Пометку читает `useDialogFocus` в шторке — при
                  каждом открытии, а не только при первом монтировании, как
                  делал бы `autoFocus`. */}
              <button
                type="button"
                data-autofocus={pending.danger ? "" : undefined}
                onClick={() => settle(false)}
                className="h-12 flex-1 rounded-lg border border-[#d1d5db] bg-white text-[15px] font-bold text-gray-700 transition-colors hover:bg-gray-50"
              >
                {pending.cancelLabel ?? "Отмена"}
              </button>
              <button
                type="button"
                data-autofocus={pending.danger ? undefined : ""}
                onClick={() => settle(true)}
                className={`h-12 flex-1 rounded-lg text-[15px] font-bold text-white transition-colors ${
                  pending.danger
                    ? "bg-red-600 hover:bg-red-700"
                    : "bg-primary hover:bg-primary-dark"
                }`}
              >
                {pending.confirmLabel ?? "Подтвердить"}
              </button>
            </div>
          }
        >
          <div className="flex items-start gap-3">
            <span
              className={`material-symbols-outlined shrink-0 text-2xl leading-none ${
                pending.danger ? "text-red-500" : "text-amber-500"
              }`}
            >
              {pending.icon ?? (pending.danger ? "delete" : "warning")}
            </span>
            {pending.message ? (
              <p className="text-sm leading-relaxed text-gray-700">{pending.message}</p>
            ) : null}
          </div>
        </BottomSheet>,
            document.body,
          )
        : null}
    </ConfirmContext.Provider>
  );
}

/**
 * Вне провайдера подтверждение отвечает «нет».
 *
 * Это не молчаливый отказ по недосмотру, а единственный безопасный ответ:
 * действия за этой функцией необратимы, и выполнить их без спроса хуже, чем не
 * выполнить.
 */
export function useConfirm() {
  const ctx = useContext(ConfirmContext);
  return ctx ?? (async () => false);
}
