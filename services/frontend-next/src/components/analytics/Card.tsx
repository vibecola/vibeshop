/**
 * Белая карточка — единственная форма блока на этом экране.
 *
 * Отдельным компонентом, а не набором классов на местах: карточек на странице
 * девять, и разъехавшийся радиус или толщина рамки у одной из них читаются как
 * поломка вёрстки. Заголовок и подпись живут здесь же, потому что порядок и
 * размеры у них одинаковые во всех блоках.
 */

type Props = {
  title?: string;
  /** Подпись под заголовком. Здесь живут оговорки — что число значит и чего не значит. */
  hint?: React.ReactNode;
  /**
   * Знак вопроса рядом с заголовком (`InfoHint`). Отдельно от `hint`: подпись
   * видна всегда и потому обязана быть короткой, а сюда уезжает то, что длиннее
   * строки, — например расшифровка всех значений разреза.
   */
  titleHint?: React.ReactNode;
  /** Правый верхний угол: переключатель метрики, итог, что угодно. */
  aside?: React.ReactNode;
  /** Якорь для ссылок вида `/analytics#products` — см. `ObjectsPanel`. */
  id?: string;
  className?: string;
  children?: React.ReactNode;
};

export function Card({ title, hint, titleHint, aside, id, className = "", children }: Props) {
  return (
    <section
      id={id}
      className={`rounded-xl border border-neutral-border bg-white p-5 sm:p-6 ${className}`}
    >
      {title || aside ? (
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            {title ? (
              <h2 className="flex items-center gap-2 text-lg font-bold text-neutral-text">
                {title}
                {titleHint}
              </h2>
            ) : null}
            {hint ? (
              <p className="mt-1.5 max-w-hint text-[13px] leading-relaxed text-neutral-text-secondary">
                {hint}
              </p>
            ) : null}
          </div>
          {aside}
        </div>
      ) : null}
      {children}
    </section>
  );
}

/** Заголовок колонки внутри карточки — мелкий, разрядкой, капсом. */
export function ColumnLabel({ children }: { children: React.ReactNode }) {
  return (
    <p className="mb-3 text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">
      {children}
    </p>
  );
}
