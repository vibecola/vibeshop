"use client";

import { useEffect, useState } from "react";

import { Section } from "./sections";

/**
 * Полоса «Есть несохранённые изменения» — появляется, только когда они есть.
 *
 * Липкая, а не прибитая к низу страницы: форма длиной в семь секций, и кнопка
 * «Сохранить» в её конце означала бы прокрутку через весь экран после каждой
 * правки в начале.
 *
 * `bottom-0` хватает и под нижней панелью кабинета, хотя панель висит поверх
 * содержимого. Липкий элемент отсчитывается не от края экрана, а от области
 * прокрутки `<main>`, а её `CabinetChrome` уже укоротил снизу ровно на высоту
 * панели — иначе до последней строки любого списка нельзя было бы долистать.
 * Собственный сдвиг здесь означал бы ту же высоту, посчитанную дважды: полоса
 * зависала бы в воздухе посреди формы.
 *
 * На телефоне полоса приклеена к низу во всю ширину, выше sm — плавающая
 * карточка, как была. Скруглённая карточка с полями по краям на 320px отдаёт
 * тридцать два пикселя под воздух ровно там, где стоят две кнопки, а внизу
 * экрана край и так есть — его рисует нижняя панель.
 *
 * Откат на телефоне — квадратная кнопка со стрелкой, а не «Отмена» словом:
 * рядом с «Сохранить» две подписанные кнопки читаются как равный по весу
 * выбор, а отмена правок сохранению не альтернатива.
 */
export function SaveBar({
  dirty,
  saving,
  onSave,
  onCancel,
}: {
  dirty: boolean;
  saving: boolean;
  onSave: () => void;
  onCancel: () => void;
}) {
  // Убранная полоса уходит из раскладки целиком (`hidden`), когда доехала вниз.
  // Пока она оставалась в потоке невидимой, она занимала свою высоту плюс
  // промежуток колонки, и короткая страница (заявка комплектации с одним
  // предложением) прокручивалась на сотню пикселей пустоты.
  // Появление в два шага: сначала полоса встаёт в поток уехавшей вниз, кадром
  // позже приезжает — иначе переход не с чего было бы начинать.
  const [present, setPresent] = useState(dirty);
  const [raised, setRaised] = useState(dirty);

  useEffect(() => {
    if (dirty) {
      setPresent(true);
      const frame = requestAnimationFrame(() => setRaised(true));
      return () => cancelAnimationFrame(frame);
    }
    setRaised(false);
    // Запас к длительности перехода: `transitionend` не приходит при
    // «меньше движения» и в скрытой вкладке.
    const timer = window.setTimeout(() => setPresent(false), 400);
    return () => window.clearTimeout(timer);
  }, [dirty]);

  /*
   * Полоса не размонтируется, а уезжает вниз: она живёт на нижнем крае и
   * обязана оттуда приезжать. Условный рендеринг возвращал её в один кадр —
   * на первом же введённом знаке под пальцем возникала перегородка во всю
   * ширину.
   *
   * `overflow-hidden` на обёртке нужен ровно на телефоне и не для красоты:
   * пока полоса уезжает, она ещё в области прокрутки `<main>`, и без обрезки
   * форма на эти мгновения получала лишние пиксели прокрутки (померено). Выше `sm` обрезку снимаем: там полоса — плавающая карточка со
   * своей тенью, и обёртка обрезала бы тень.
   *
   * `inert` и `pointer-events-none` на убранной полосе обязательны вместе:
   * первое убирает кнопки из порядка Tab и из дерева доступности, второе не
   * даёт нажать «Сохранить» второй раз в те двести миллисекунд, пока полоса
   * ещё уезжает после первого нажатия.
   */
  return (
    // Метка на обёртке, а не на самой полосе: измеряется именно она — это она
    // `sticky` и это её край сравнивают с нижней панелью. Полоса внутри уезжает
    // сдвигом и в убранном состоянии стоит на том же месте.
    <div
      data-testid="save-bar"
      data-dirty={dirty ? "yes" : "no"}
      className={`pointer-events-none sticky bottom-0 z-30 -mx-4 overflow-hidden sm:mx-0 sm:overflow-visible sm:pb-4 sm:pt-2 ${
        present ? "" : "hidden"
      }`}
    >
      <div
        inert={!raised}
        className={`flex items-center gap-2.5 border-t border-gray-200 bg-white/92 px-4 py-2.5 backdrop-blur-lg backdrop-saturate-150 transition-[translate,opacity] duration-base ease-settle sm:gap-3 sm:rounded-xl sm:border sm:bg-white sm:px-4 sm:py-3 sm:shadow-lg sm:backdrop-blur-none ${
          raised
            ? "pointer-events-auto translate-y-0 opacity-100"
            : "pointer-events-none translate-y-full opacity-0"
        }`}
      >
        <button
          type="button"
          onClick={onCancel}
          disabled={saving}
          aria-label="Отменить изменения"
          className="flex size-11 shrink-0 items-center justify-center rounded-xl border border-gray-200 bg-white text-neutral-text-secondary transition-[scale,background-color] duration-fast ease-out active:scale-95 disabled:opacity-40 sm:order-2 sm:h-10 sm:w-auto sm:gap-1.5 sm:px-5 sm:text-sm sm:font-medium sm:text-gray-700 sm:hover:bg-gray-50"
        >
          <span className="material-symbols-outlined text-xl sm:text-lg">undo</span>
          <span className="hidden sm:inline">Отмена</span>
        </button>

        <p className="flex min-w-0 flex-1 items-center gap-2 sm:order-1">
          <span className="material-symbols-outlined hidden shrink-0 text-xl text-amber-500 sm:inline">
            edit_note
          </span>
          <span className="truncate text-[13px] font-bold text-amber-600 sm:text-sm sm:font-medium sm:text-neutral-text">
            <span className="sm:hidden">Не сохранено</span>
            <span className="hidden sm:inline">Есть несохранённые изменения</span>
          </span>
        </p>

        <button
          type="button"
          onClick={onSave}
          disabled={saving}
          className="flex h-11 shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-xl bg-primary px-4 text-[15px] font-bold text-white shadow-sm transition-[scale,background-color] duration-fast ease-out active:scale-95 disabled:cursor-not-allowed disabled:opacity-70 sm:order-3 sm:h-10 sm:rounded-lg sm:px-6 sm:text-sm sm:hover:bg-blue-600"
        >
          <span className="material-symbols-outlined hidden text-xl sm:inline">
            {saving ? "hourglass_empty" : "save"}
          </span>
          {saving ? "Сохранение..." : "Сохранить"}
        </button>
      </div>
    </div>
  );
}

/**
 * Первый кадр формы. Экран грузится из браузера, и место под секции занимает
 * скелетон: спиннер посреди пустой страницы не сообщает, сколько её будет.
 * Плитки повторяют настоящие карточки — значок, две строки шапки и поля, —
 * иначе на подстановке данных страница подпрыгивает.
 */
export function ProfileSkeleton() {
  return (
    <div className="flex animate-pulse flex-col gap-3 md:gap-6">
      {[["100%"], ["100%", "70%"], ["100%", "100%", "55%"]].map((lines, index) => (
        <Section key={index} className="p-3.5 md:p-8">
          <div className="mb-3.5 flex items-start gap-2.5">
            <div className="size-10 shrink-0 rounded-lg bg-gray-100" />
            <div className="flex-1 space-y-2 pt-1">
              <div className="h-4 w-1/2 rounded bg-gray-200" />
              <div className="h-3 w-3/4 rounded bg-gray-100" />
            </div>
          </div>
          <div className="space-y-2.5">
            {lines.map((width, line) => (
              // Ключ — номер плитки, а не её ширина: ширины повторяются, и
              // строка плиток одинаковой ширины давала бы одинаковые ключи.
              <div
                key={line}
                style={{ width }}
                className="h-[46px] rounded-lg bg-[#f0f2f4]"
              />
            ))}
          </div>
        </Section>
      ))}
    </div>
  );
}
