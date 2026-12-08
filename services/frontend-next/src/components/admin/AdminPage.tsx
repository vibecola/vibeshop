import { PageColumn } from "@/components/cabinet/PageColumn";
/**
 * Обёртка содержимого админской страницы — блоки `before_header`,
 * `page_title`, `page_description` и `header_actions` из
 * templates/admin/dashboard.html, собранные в один компонент.
 *
 * Отдельно от `AdminShell`, потому что каркас (сайдбар, мобильное меню) —
 * клиентский, а заголовок страницы клиентским быть не обязан: он известен на
 * сервере и должен приехать в первом же байте разметки.
 */

type Props = {
  /** `full` — спискам и таблицам, которым не хватает 1200px на широком экране. */
  width?: "wide" | "full";
  title: React.ReactNode;
  description?: React.ReactNode;
  /** Хлебные крошки: рисуются над заголовком. */
  breadcrumbs?: React.ReactNode;
  /** Кнопки справа от заголовка. */
  actions?: React.ReactNode;
  /**
   * На широком экране страница ровно в высоту окна и сама не прокручивается:
   * прокрутку держат колонки внутри (список слева, карточка справа). Иначе
   * у экрана две прокрутки сразу — страницы и списка.
   */
  fill?: boolean;
  children: React.ReactNode;
};

export function AdminPage({
  title,
  description,
  breadcrumbs,
  actions,
  width = "wide",
  fill = false,
  children,
}: Props) {
  return (
    <PageColumn width={width} className={fill ? "lg:min-h-0" : ""}>
      {breadcrumbs}

      {/* Ряд переносится, а не сжимается: рядом с боковым меню на ~768px
          колонка всего ~430px, и кнопки справа сдавливали описание в столбик
          по слову либо уезжали за край. `basis-64` — ширина, меньше которой
          заголовок не делит строку с кнопками. */}
      <div className="mb-2 flex flex-col justify-between gap-4 sm:flex-row sm:flex-wrap sm:items-center">
        <div className="min-w-0 sm:flex-1 sm:basis-64">
          <h1 className="text-2xl font-bold leading-tight tracking-tight text-neutral-text sm:text-3xl md:text-4xl">
            {title}
          </h1>
          {description ? (
            <p className="mt-1 text-sm text-neutral-text-secondary">{description}</p>
          ) : null}
        </div>
        {actions}
      </div>

      {children}
    </PageColumn>
  );
}
