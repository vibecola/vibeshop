"use client";

import { createElement, useEffect, useState, type RefObject } from "react";

/**
 * Виджет капчи `cap-widget` — кастомный элемент, который регистрирует
 * /static/js/cap-widget.js.
 *
 * Сам скрипт остаётся внешним: это сторонняя библиотека Cap, а не наша логика,
 * переписывать её на React нечего.
 *
 * `createElement`, а не JSX-тег: расширять `JSX.IntrinsicElements` ради одного
 * элемента значило бы держать глобальную декларацию типов, которая молча
 * разрешит опечатку в имени тега где угодно ещё. Здесь же имя написано ровно
 * один раз.
 *
 * События кастомного элемента React не прокидывает через пропсы (`onSolve` в
 * JSX не сработает — React знает только свой список событий), поэтому подписка
 * ручная, через ref.
 *
 * Скрывающий стиль перенесён из шаблона: атрибуция cap занимает строку под
 * виджетом и в форме входа только мешает.
 *
 * **Элемент появляется только после монтирования.** Серверу рисовать его
 * нельзя: `cap-widget` при апгрейде дописывает внутрь себя скрытое поле
 * `cap-token`, и делает это раньше, чем React успевает гидрировать разметку, —
 * получается расхождение с серверным HTML, после которого React выбрасывает
 * поддерево и собирает его заново. На форме входа это не проявлялось случайно:
 * там до ответа `/users/me` не отрисована вся форма целиком. Место под виджет
 * держит `min-h`, иначе кнопка отправки прыгает вниз через мгновение после
 * загрузки.
 */

export type CapElement = HTMLElement & { reset?: () => void };

const EVAL_RELOAD_KEY = "cap-eval-reload";

/**
 * Проверка на бота в cap исполняет присланный сервером код через eval, а
 * `'unsafe-eval'` nginx выдаёт только документам `/login` и `/forgot-password`
 * (NEC-529, `$csp_cap_eval` в default.conf). Политика документа фиксируется при
 * его загрузке, поэтому на страницу с капчей, открытую переходом без
 * перезагрузки, приезжает политика прежней страницы, и капча падает. Все ссылки
 * сюда — полная загрузка; мягкий путь один: серверный `redirect("/login")`,
 * когда сессия умерла во время перехода внутри кабинета. Для него — разовая
 * перезагрузка. Флаг держит её разовой: если eval запрещён и на свежей
 * загрузке (правка nginx потеряла страницу), цикла не будет. Без
 * `sessionStorage` не перезагружаем вовсе — по той же причине.
 *
 * В Report-Only eval не бросает, и эффект ничего не делает.
 */
function useReloadIfEvalBlocked() {
  useEffect(() => {
    try {
      (0, eval)("0");
      try {
        sessionStorage.removeItem(EVAL_RELOAD_KEY);
      } catch {}
      return;
    } catch {}
    try {
      if (sessionStorage.getItem(EVAL_RELOAD_KEY) === location.pathname) return;
      sessionStorage.setItem(EVAL_RELOAD_KEY, location.pathname);
    } catch {
      return;
    }
    location.reload();
  }, []);
}

export function CapWidget({
  id,
  endpoint,
  elementRef,
  onSolve,
}: {
  id: string;
  endpoint: string;
  elementRef: RefObject<CapElement | null>;
  onSolve: (token: string | null) => void;
}) {
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  useReloadIfEvalBlocked();
  // Номер экземпляра элемента: после ошибки виджет пересоздаётся (см. handleError).
  const [generation, setGeneration] = useState(0);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const element = elementRef.current;
    if (!element) return;

    // **Своей вибрации здесь нет намеренно: она у капчи собственная.**
    //
    // Виджет стучит сам и тремя тактами: 5 мс на нажатие «Я не робот»,
    // `[10,50,20,30,40]` на успех, `[10,40,10]` на ошибку, — и все три под
    // собственным гейтом `prefers-reduced-motion`. Наша вибрация на время
    // проверки стояла поверх них и делала ровно то, чего добавлять не
    // собиралась:
    //
    //   • стук ошибки не доходил до человека вовсе. `connectedCallback`
    //     виджета вешает свои слушатели синхронно при вставке элемента, наш
    //     `useEffect` подписывается позже, поэтому на `error` сначала звучал
    //     `[10,40,10]`, а следом наш `vibrate(0)` гасил его в том же тике;
    //   • стук успеха уцелел случайно: в чужом файле `vibrate()` успеха стоит
    //     после `dispatchEvent("solve")`, то есть после нашего `vibrate(0)`.
    //     Это держалось на порядке двух выражений в минифицированной строке и
    //     отвалилось бы при первом обновлении Cap;
    //   • тик нажатия проглатывался: `progress {progress:0}` уходит первой же
    //     строкой `solve()`, сразу за `mousedown`.
    //
    // Плюс наш буззер перевзводился каждые 900 мс, то есть был непрерывным на
    // всё время проверки, не спрашивал про покой и делал ответ капчи
    // неразличимым: мотор к этому моменту уже крутился.
    //
    // Разбор — `notes/haptics.md`. Такты сайта — `lib/haptics.ts`, и успех с
    // отказом там будут ровно эти же рисунки, когда у них появится свой
    // вызывающий.
    const handleSolve = (event: Event) => {
      const detail = (event as CustomEvent<{ token?: string }>).detail;
      setFailed(false);
      onSolve(detail?.token ?? null);
    };
    // Ошибку виджета гасим на месте: она всплывает до window и в консоли
    // выглядит как поломка страницы, хотя это всего лишь неудачная проверка.
    // `stopPropagation`, а не `stopImmediatePropagation`: на этом же элементе
    // висит обработчик самого виджета, и он рисует состояние ошибки и стучит.
    //
    // **И пересоздаём элемент: сам виджет из ошибки не выходит.** Задачу он
    // решает заранее, как только становится видим, и хранит её вместе с
    // решением во внутреннем состоянии, которое сбрасывает только после
    // успеха — ни ошибка, ни публичный `reset()` его не трогают. Если
    // заранее полученный токен протух, каждый следующий клик отправляет на
    // `redeem` ту же мёртвую задачу и получает 403. Прод, 2026-09-17: вкладка
    // регистрации пролежала три часа, шесть нажатий «Попробуйте снова» за
    // пять секунд — шесть 403, и CrowdSec забанил человека на 4 часа
    // (docs/crowdsec-setup.md). Новый элемент начинает с чистого состояния, и
    // следующий клик запрашивает свежую задачу.
    const handleError = (event: Event) => {
      event.stopPropagation();
      onSolve(null);
      setFailed(true);
      setGeneration((value) => value + 1);
    };

    // **Отказ `solve()` гасим здесь, а не правкой cap-widget.js.** Виджет
    // вызывает `this.solve()` из своего клика без `catch`, а `solve` после
    // `error` ещё и перебрасывает исключение — каждая неудачная проверка
    // («Challenge expired», FRONTEND-5G) и каждый клик по виджету, который
    // форма уже убирает из DOM (`_ensureSize` у null, FRONTEND-9 и B), уходили
    // в GlitchTip необработанным отказом. Об ошибке виджет к этому моменту уже
    // сообщил событием `error` — его ловит `handleError` выше, — так что
    // отказ промиса ничего нового не несёт. Файл библиотеки не трогаем: его
    // заменяют целиком при обновлении Cap, и заплатка пропала бы молча.
    // Свойство экземпляра закрывает метод прототипа, а сам метод берётся в
    // момент вызова: к монтированию элемент может быть ещё не апгрейднут.
    const host = element as CapElement & { solve?: () => Promise<unknown> };
    host.solve = function (this: HTMLElement) {
      const original = customElements.get("cap-widget")?.prototype.solve as
        | (() => Promise<unknown>)
        | undefined;
      return original ? Promise.resolve(original.call(this)).catch(() => undefined) : Promise.resolve();
    };

    element.addEventListener("solve", handleSolve);
    element.addEventListener("error", handleError);
    return () => {
      delete host.solve;
      element.removeEventListener("solve", handleSolve);
      element.removeEventListener("error", handleError);
    };
    // `mounted` и `generation` в зависимостях не украшение: до первого элемента
    // нет вовсе, а после пересоздания подписка висела бы на удалённом.
  }, [elementRef, onSolve, mounted, generation]);

  return (
    <>
      <div className="flex min-h-[58px] flex-col items-center">
        {mounted
          ? createElement("cap-widget", {
              key: generation,
              id,
              ref: elementRef,
              "data-cap-api-endpoint": endpoint,
              "data-cap-i18n-initial-state": "Я не робот",
              "data-cap-i18n-verifying-label": "Проверяем...",
              "data-cap-i18n-solved-label": "Проверка пройдена",
              "data-cap-i18n-error-label": "Ошибка. Попробуйте снова.",
              "data-cap-i18n-verify-aria-label": "Нажмите для подтверждения",
              "data-cap-i18n-verified-aria-label": "Вы не робот, можно продолжить",
              "data-cap-i18n-error-aria-label": "Произошла ошибка, попробуйте снова",
            })
          : null}
        {/* Свою надпись об ошибке виджет уносит с собой при пересоздании. */}
        {failed ? (
          <p role="status" className="mt-1 text-xs text-neutral-text-secondary dark:text-gray-400">
            Проверка не прошла. Нажмите ещё раз.
          </p>
        ) : null}
      </div>
      <style
        dangerouslySetInnerHTML={{ __html: "cap-widget::part(attribution) { display: none; }" }}
      />
    </>
  );
}
