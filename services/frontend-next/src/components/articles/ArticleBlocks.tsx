/* eslint-disable @next/next/no-img-element */
/**
 * Статья глазами читателя — порт `services/frontend/static/js/article-render.js`.
 *
 * Один рендер на всё: предпросмотр в редакторе, вид блока в самом редакторе и
 * публичная страница статьи `/articles/{slug}-{id}`. Второй копии быть
 * не должно ровно по той причине, по которой её не было в оригинале: автор
 * собирает статью, глядя на предпросмотр, и разойдясь на один отступ, тот
 * перестаёт быть обещанием.
 *
 * Размеры, цвета и отступы перенесены числом в число. Исходник рисовал их
 * инлайновыми стилями, потому что не знал, какой CSS подключён на странице;
 * здесь Tailwind есть всегда, поэтому те же числа стоят утилитами — но именно
 * те же: расхождение видно читателю, а не только автору.
 *
 * **Акцент берётся из токена `--color-primary`, а не числом.** В кабинете это
 * синий кабинета, публичная страница переопределяет токен зелёным своей
 * половины. Меняется только оттенок акцента: размеры, отступы и сами блоки
 * остаются общими, и предпросмотр по-прежнему обещает автору ту же статью.
 *
 * Товар ведёт на свою публичную страницу `/catalog/{слова}-{id}`, соседняя
 * статья — на `/articles/{слова}-{id}` (`src/lib/public-url.ts`). Раньше товар
 * вёл на `/product/{id}`, которого нет ни в одном сервисе. Люди и компании —
 * короткие диплинки `/e/{id}` и `/c/{id}` (`src/lib/shortlinks.ts`): в
 * приложении по ним открывается сама карточка, в браузере — страница с
 * предложением установить приложение. Публичных страниц у них пока нет.
 */

import { Icon, type IconName } from "@/components/icons";
import {
  daysLabel,
  estimateTotal,
  rub,
  timelineTotal,
  toNumber,
  type ArticleBlock,
  type BlockData,
  type CalloutKind,
  type CardSnapshot,
  type PersonRef,
  type ProductSnapshot,
  type RefKind,
} from "@/lib/articles";
import { escapeLines, inlineHtml, plainText } from "@/lib/article-html";
import { articlePath, productPath } from "@/lib/public-url";

/** Вид врезки: подпись, цвет, фон и значок. Ключи те же, что в документе. */
export const CALLOUT_KINDS: Record<
  CalloutKind,
  { label: string; head: string; color: string; tint: string; icon: IconName }
> = {
  // Вывод рисуется акцентом страницы, остальные виды — своими цветами: у
  // «Важно» и «Ошибки» цвет несёт смысл и от площадки не зависит.
  insight: {
    label: "Вывод",
    head: "Ключевые выводы",
    color: "var(--color-primary)",
    tint: "color-mix(in srgb, var(--color-primary) 5%, transparent)",
    icon: "lightbulb",
  },
  important: {
    label: "Важно",
    head: "Важно",
    color: "#b45309",
    tint: "rgba(180,83,9,.06)",
    icon: "priority_high",
  },
  norm: {
    label: "Нормы",
    head: "По нормам",
    color: "#0f766e",
    tint: "rgba(15,118,110,.06)",
    icon: "rule",
  },
  mistake: {
    label: "Ошибка",
    head: "Ошибка",
    color: "#ef4444",
    tint: "#fff",
    icon: "error",
  },
};

const AVATAR_PALETTE = ["#7c3aed", "#0f766e", "#b45309", "#1f6feb", "#be185d"];

function initialsOf(name: string): string {
  const words = String(name || "").trim().split(/\s+/).filter(Boolean);
  return words.length
    ? words.slice(0, 2).map((w) => w[0]!.toUpperCase()).join("")
    : "?";
}

function colorOf(name: string): string {
  let hash = 0;
  for (const char of String(name || "")) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  return AVATAR_PALETTE[hash % AVATAR_PALETTE.length]!;
}

function refHref(kind: RefKind, id: string): string {
  return `${kind === "company" ? "/c/" : "/e/"}${encodeURIComponent(id)}`;
}

/**
 * Мелкая строка внизу карточки: кто снимал и рекламная маркировка. Набирается
 * мельче подписи — это служебная сноска, а не текст статьи.
 */
function photoFoot(d: { credit?: string; ad?: boolean; adNote?: string }): string {
  const credit = (d.credit ?? "").trim();
  const note = (d.adNote ?? "").trim();
  const ad = d.ad ? `Реклама${note ? ` · ${note}` : ""}` : "";
  return [credit, ad].filter(Boolean).join(" · ");
}

/**
 * Карточка человека или компании: снимок во всю ширину, под ним имя крупнее
 * остального текста, роль и подпись.
 *
 * Одна разметка на два блока — фото с привязкой (`image.ref`) и упоминание
 * (`profileRef`). Разница только в том, откуда снимок: кадр из статьи или
 * фотография профиля. Есть `id` — вся карточка кликается.
 */
function ProfileCard({
  url,
  kind,
  id,
  name,
  note,
  captionHtml,
  foot,
}: {
  url: string;
  kind: RefKind;
  id: string | null;
  name: string;
  note: string;
  captionHtml?: string;
  foot: string;
}) {
  const label = kind === "company" ? "Карточка компании" : "Карточка эксперта";
  const body = (
    <>
      {url ? (
        <img
          src={url}
          alt=""
          className="block max-h-[560px] w-full bg-[#f6f7f8] object-contain"
        />
      ) : null}
      <span className="flex items-center gap-3 px-[14px] py-3">
        <span className="min-w-0 flex-1">
          {name ? (
            <span className="block text-base font-bold leading-[1.35] text-[#111418]">
              {name}
            </span>
          ) : null}
          {note ? (
            <span className="mt-0.5 block text-sm leading-normal text-[#617589]">{note}</span>
          ) : null}
          {captionHtml ? (
            <span
              className="mt-1 block text-[13px] leading-[1.55] text-[#9ca3af]"
              dangerouslySetInnerHTML={{ __html: captionHtml }}
            />
          ) : null}
          {foot ? (
            <span className="mt-2 block border-t border-[#eef1f4] pt-2 text-[11px] leading-normal text-[#9ca3af]">
              {foot}
            </span>
          ) : null}
        </span>
        {id ? (
          <span className="inline-flex shrink-0 items-center gap-0.5 whitespace-nowrap text-[13px] font-bold text-primary">
            {label}
            <Icon name="chevron_right" className="text-[17px]" />
          </span>
        ) : null}
      </span>
    </>
  );

  const shell =
    "mb-[22px] block overflow-hidden rounded-[14px] border border-gray-200 bg-white no-underline";
  return id ? (
    <a href={refHref(kind, id)} className={shell}>
      {body}
    </a>
  ) : (
    <div className={shell}>{body}</div>
  );
}

function ProductCard({ product }: { product: ProductSnapshot }) {
  return (
    <div className="mb-[22px] flex items-center gap-[14px] rounded-xl border border-gray-200 bg-[#fafbfc] p-[14px]">
      <img
        src={product.photo}
        alt=""
        className="size-[72px] shrink-0 rounded-[10px] bg-[#f0f2f4] object-cover"
      />
      <div className="min-w-0 flex-1">
        <p className="text-[15px] font-bold text-[#111418]">{product.name}</p>
        <p className="mt-[3px] text-[13px] text-[#617589]">{product.company_name}</p>
      </div>
      <div className="shrink-0 text-right">
        <p className="whitespace-nowrap text-[15px] font-bold text-[#111418]">
          {product.price != null ? rub(product.price) : ""}
        </p>
        <a
          href={productPath(product.id, product.name)}
          className="text-[13px] font-bold text-primary"
        >
          В каталог
        </a>
      </div>
    </div>
  );
}

function CardRow({ item, href, label }: { item: CardSnapshot; href: string; label?: string }) {
  return (
    <a href={href} className="flex items-center gap-3 py-2 no-underline">
      <img
        src={item.cover}
        alt=""
        className="h-[54px] w-[72px] shrink-0 rounded-lg bg-[#f0f2f4] object-cover"
      />
      <span className="min-w-0 flex-1">
        {label ? (
          <span className="block text-[11px] font-bold uppercase tracking-[0.06em] text-[#9ca3af]">
            {label}
          </span>
        ) : null}
        <span className="block text-[15px] font-bold leading-[1.4] text-[#111418]">
          {item.name}
        </span>
        <span className="mt-0.5 block text-xs text-[#9ca3af]">{item.meta}</span>
      </span>
    </a>
  );
}

/**
 * Один блок статьи.
 *
 * `anchorId` — якорь заголовка для оглавления публичной страницы. Выдаёт его
 * страница, а не рендер: какие заголовки попадают в оглавление, решает она.
 * `scroll-mt` уводит заголовок из-под липкой шапки при переходе по якорю.
 */
export function ArticleBlockView({ block, anchorId }: { block: ArticleBlock; anchorId?: string }) {
  switch (block.type) {
    case "header": {
      const { text, level } = block.data;
      const className = `mb-[10px] mt-7 leading-[1.3] text-[#111418] ${
        level === 3 ? "text-[19px]" : "text-2xl"
      } font-bold${anchorId ? " scroll-mt-24" : ""}`;
      const html = { __html: inlineHtml(text) };
      return level === 3 ? (
        <h3 id={anchorId} className={className} dangerouslySetInnerHTML={html} />
      ) : (
        <h2 id={anchorId} className={className} dangerouslySetInnerHTML={html} />
      );
    }

    case "paragraph": {
      // Пустой абзац автор поставил намеренно — это пустая строка между
      // кусками текста. Пустой <p> схлопнулся бы в нулевую высоту, поэтому
      // набираем его неразрывным пробелом: строка встаёт ровно такой, какой
      // автор видел её в редакторе.
      const blank = plainText(block.data.text) === "";
      return (
        <p
          className="mb-4 text-base leading-[1.75] text-[#111418]"
          dangerouslySetInnerHTML={{
            __html: blank ? "&nbsp;" : inlineHtml(block.data.text),
          }}
        />
      );
    }

    case "list": {
      const { style, items } = block.data;
      const className =
        "mb-[18px] pl-[22px] text-base leading-[1.75] text-[#111418] " +
        (style === "ordered" ? "list-decimal" : "list-disc");
      const children = items.map((item, index) => (
        <li
          key={index}
          className="mb-1.5"
          dangerouslySetInnerHTML={{ __html: inlineHtml(item) }}
        />
      ));
      return style === "ordered" ? (
        <ol className={className}>{children}</ol>
      ) : (
        <ul className={className}>{children}</ul>
      );
    }

    case "image": {
      const d = block.data;
      const foot = photoFoot(d);
      // Имя на фото не зависит от того, есть ли человек на площадке: привязка
      // без id — это тот, кого в приложении нет, его имя всё равно набирается
      // крупнее подписи. id добавляет ссылку.
      if (d.ref) {
        return (
          <ProfileCard
            url={d.file.url}
            kind={d.ref.kind}
            id={d.ref.id}
            name={d.ref.name}
            note={d.ref.note}
            captionHtml={d.caption ? inlineHtml(d.caption) : undefined}
            foot={foot}
          />
        );
      }
      // Фото, которое добавили и не загрузили: показывать нечего, а
      // `<img src="">` заставил бы браузер запросить саму страницу заново.
      // Так же поступает галерея без снимков.
      if (!d.file.url) return null;
      return (
        <figure className="mb-[22px]">
          <img
            src={d.file.url}
            alt=""
            className="block max-h-[560px] w-full rounded-xl bg-[#f6f7f8] object-contain"
          />
          {d.caption ? (
            <figcaption
              className="mt-2 text-[13px] text-[#9ca3af]"
              dangerouslySetInnerHTML={{ __html: inlineHtml(d.caption) }}
            />
          ) : null}
          {foot ? (
            <p className="mt-1.5 text-[11px] leading-normal text-[#9ca3af]">{foot}</p>
          ) : null}
        </figure>
      );
    }

    case "gallery": {
      const { images, caption } = block.data;
      if (!images.length) return null;
      const captionEl = caption ? (
        <figcaption className="mt-2 text-[13px] text-[#9ca3af]">{caption}</figcaption>
      ) : null;
      if (images.length === 1) {
        return (
          <figure className="mb-[22px]">
            <img
              src={images[0]}
              alt=""
              className="block max-h-[560px] w-full rounded-xl bg-[#f6f7f8] object-contain"
            />
            {captionEl}
          </figure>
        );
      }
      return (
        <figure className="mb-[22px]">
          {/* Лента с прилипанием: на телефоне снимки листают пальцем, а
              счётчик в углу говорит, сколько их всего. Снимок не обрезается:
              рамка 3:2 с cover на телефоне оставляла от вертикального фото
              полосу посередине. Высоту ленты задаёт самый высокий снимок,
              остальные встают по центру на подложке. */}
          <div className="flex snap-x snap-mandatory gap-2 overflow-x-auto rounded-xl">
            {images.map((url, index) => (
              <div
                key={index}
                className="relative flex shrink-0 basis-full snap-start items-center justify-center rounded-xl bg-[#f6f7f8]"
              >
                <img
                  src={url}
                  alt=""
                  className="block h-auto max-h-[560px] w-auto max-w-full rounded-xl"
                />
                <span className="absolute bottom-2.5 right-2.5 rounded-full bg-[rgba(17,20,24,.6)] px-2.5 py-[3px] text-xs font-bold text-white">
                  {index + 1} / {images.length}
                </span>
              </div>
            ))}
          </div>
          {captionEl}
        </figure>
      );
    }

    case "highlight": {
      // Врезка — выделенная фраза, а не цитата: без кавычек и без автора.
      const { title, text } = block.data;
      if (!text.trim() && !title.trim()) return null;
      return (
        <aside className="mb-[22px] rounded-xl bg-primary/5 px-5 py-4 shadow-[inset_3px_0_0_var(--color-primary)]">
          {title ? (
            <p
              className="mb-2 text-[15px] font-bold leading-[1.35] text-[#111418]"
              dangerouslySetInnerHTML={{ __html: escapeLines(title) }}
            />
          ) : null}
          {text ? (
            <p
              className="text-[17px] leading-[1.65] text-[#111418]"
              dangerouslySetInnerHTML={{ __html: escapeLines(text) }}
            />
          ) : null}
        </aside>
      );
    }

    case "quote":
      return (
        <blockquote className="mb-[22px] border-l-[3px] border-primary py-1 pl-[18px] text-[17px] leading-[1.7] text-[#111418]">
          <span dangerouslySetInnerHTML={{ __html: inlineHtml(block.data.text) }} />
          {block.data.caption ? (
            <footer className="mt-2 text-[13px] font-normal text-[#617589]">
              {block.data.caption}
            </footer>
          ) : null}
        </blockquote>
      );

    case "delimiter":
      return (
        <p className="my-[26px] text-center text-xs tracking-[8px] text-[#c3cbd4]">◆ ◆ ◆</p>
      );

    case "checklist":
      return (
        <div className="mb-[22px] flex flex-col gap-2">
          {block.data.items.map((item, index) => (
            <div
              key={index}
              className="flex items-start gap-2.5 text-base leading-[1.6] text-[#111418]"
            >
              <Icon
                name={item.checked ? "check_box" : "check_box_outline_blank"}
                className={`text-xl ${item.checked ? "text-primary" : "text-[#cbd5e1]"}`}
              />
              <span dangerouslySetInnerHTML={{ __html: inlineHtml(item.text) }} />
            </div>
          ))}
        </div>
      );

    case "table": {
      const rows = block.data.content;
      const cols = rows.reduce((max, row) => Math.max(max, row.length), 0);
      // Таблица шире экрана прокручивается внутри своей обёртки, а не
      // обрезается: на телефоне колонок обычно больше, чем влезает.
      return (
        <div className="mb-[22px] overflow-x-auto">
          <table
            className="w-full border-collapse text-[15px]"
            style={{ minWidth: `${Math.max(cols, 1) * 130}px` }}
          >
            <tbody>
              {rows.map((row, rowIndex) => (
                <tr key={rowIndex}>
                  {row.map((cell, cellIndex) =>
                    block.data.withHeadings && rowIndex === 0 ? (
                      <th
                        key={cellIndex}
                        className="border border-gray-200 bg-[#f6f7f8] px-3 py-2.5 text-left text-[#111418]"
                        dangerouslySetInnerHTML={{ __html: inlineHtml(cell) }}
                      />
                    ) : (
                      <td
                        key={cellIndex}
                        className="border border-gray-200 px-3 py-2.5 text-gray-700"
                        dangerouslySetInnerHTML={{ __html: inlineHtml(cell) }}
                      />
                    ),
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    }

    case "product":
      return block.data.id ? <ProductCard product={block.data} /> : null;

    case "productSet": {
      const { title, items } = block.data;
      if (!items.length) return null;
      return (
        <div className="mb-[22px]">
          <p className="mb-2.5 text-[15px] font-bold text-[#111418]">
            {title || "Что использовано"}
          </p>
          <div
            className={`grid gap-3 ${items.length === 1 ? "grid-cols-1" : "grid-cols-2"}`}
          >
            {/* Ключ по месту, а не по id: один и тот же товар может стоять в
                подборке дважды, а у примеров в инструкции id вовсе один на
                всех. Подборка не сортируется и не редактируется на месте, так
                что место — единственное, что здесь правда уникально. */}
            {items.map((product, index) => (
              <a
                key={index}
                href={productPath(product.id, product.name)}
                className="flex flex-col overflow-hidden rounded-xl border border-gray-200 bg-white no-underline"
              >
                <img
                  src={product.photo}
                  alt=""
                  className="aspect-[4/3] w-full bg-[#f0f2f4] object-cover"
                />
                <span className="flex flex-col gap-1 p-3">
                  <span className="text-sm font-bold leading-[1.4] text-[#111418]">
                    {product.name}
                  </span>
                  <span className="text-xs text-[#9ca3af]">{product.company_name}</span>
                  <span className="mt-0.5 text-[15px] font-bold text-[#111418]">
                    {product.price != null ? rub(product.price) : ""}
                  </span>
                </span>
              </a>
            ))}
          </div>
        </div>
      );
    }

    case "callout": {
      const d = block.data;
      const cfg = CALLOUT_KINDS[d.kind];
      if (d.kind === "mistake") {
        const wrong = d.wrong.trim();
        const right = d.right.trim();
        if (!wrong && !right) return null;
        const part = (color: string, label: string, icon: IconName, text: string) => (
          <div className="px-[18px] py-4">
            <p
              className="mb-1.5 flex items-center gap-2 text-xs font-bold uppercase tracking-[0.05em]"
              style={{ color }}
            >
              <Icon name={icon} className="text-[18px]" />
              {label}
            </p>
            <p className="text-base leading-[1.7] text-[#111418]">{text}</p>
          </div>
        );
        return (
          <div className="mb-[22px] overflow-hidden rounded-xl border border-gray-200 bg-white">
            {wrong ? part("#ef4444", "Так делают чаще всего", "close", wrong) : null}
            {wrong && right ? <div className="h-px bg-gray-200" /> : null}
            {right ? part("#0f766e", "Как правильно", "check", right) : null}
          </div>
        );
      }
      const items = d.items.filter((t) => t.trim());
      if (!items.length) return null;
      return (
        <aside
          className="mb-[22px] rounded-xl px-5 py-[18px]"
          style={{ background: cfg.tint, boxShadow: `inset 3px 0 0 ${cfg.color}` }}
        >
          <p
            className="mb-2.5 flex items-center gap-2 text-xs font-bold uppercase tracking-[0.06em]"
            style={{ color: cfg.color }}
          >
            <Icon name={cfg.icon} className="text-[18px]" />
            {d.title || cfg.head}
          </p>
          {items.map((text, index) => (
            <div key={index} className="mb-2 flex gap-2.5">
              <span
                className="mt-[9px] size-[7px] shrink-0 rounded-full"
                style={{ background: cfg.color }}
              />
              <span className="text-base leading-[1.6] text-[#111418]">{text}</span>
            </div>
          ))}
        </aside>
      );
    }

    case "steps": {
      const items = block.data.items.filter((i) => i.text.trim() || i.image);
      if (!items.length) return null;
      return (
        <div className="mb-[22px]">
          <p className="mb-3 text-[15px] font-bold text-[#111418]">
            {block.data.title || "Пошаговая инструкция"}
          </p>
          {items.map((step, index) => (
            <div key={index} className="flex gap-[14px] border-t border-[#eef1f4] py-[14px]">
              <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary text-sm font-bold text-white">
                {index + 1}
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-base font-bold leading-[1.5] text-[#111418]">{step.text}</p>
                {step.note ? (
                  <p className="mt-1 text-[15px] leading-[1.7] text-[#617589]">{step.note}</p>
                ) : null}
                {step.image ? (
                  <img
                    src={step.image}
                    alt=""
                    className="mt-2.5 block max-h-[340px] w-full rounded-[10px] bg-[#f0f2f4] object-cover"
                  />
                ) : null}
              </div>
            </div>
          ))}
        </div>
      );
    }

    case "timeline": {
      const rows = block.data.rows.filter((r) => r.name.trim() || toNumber(r.days));
      if (!rows.length) return null;
      return (
        <div className="mb-[22px] overflow-hidden rounded-xl border border-gray-200">
          <p className="bg-[#f6f7f8] px-4 py-3 text-[15px] font-bold text-[#111418]">
            {block.data.title || "Этапы и сроки"}
          </p>
          {rows.map((row, index) => (
            <div
              key={index}
              className="flex items-start gap-3 border-t border-[#eef1f4] px-4 py-3"
            >
              <span className="mt-[7px] size-[9px] shrink-0 rounded-full bg-primary ring-[3px] ring-primary/15" />
              <div className="min-w-0 flex-1">
                <p className="text-[15px] font-bold text-[#111418]">{row.name}</p>
                {row.note ? (
                  <p className="mt-[3px] text-sm leading-[1.6] text-[#617589]">{row.note}</p>
                ) : null}
              </div>
              {toNumber(row.days) ? (
                <span className="shrink-0 whitespace-nowrap text-sm font-bold text-[#617589]">
                  {daysLabel(toNumber(row.days))}
                </span>
              ) : null}
            </div>
          ))}
          <div className="flex items-baseline justify-between border-t border-gray-200 bg-[#fafbfc] px-4 py-3">
            <span className="text-[13px] font-bold text-[#617589]">Всего</span>
            <span className="text-lg font-bold text-[#111418]">
              {daysLabel(timelineTotal(block.data.rows))}
            </span>
          </div>
          {block.data.note ? (
            <p className="px-4 pb-3 pt-2 text-xs text-[#9ca3af]">{block.data.note}</p>
          ) : null}
        </div>
      );
    }

    case "related": {
      const { title, items } = block.data;
      if (!items.length) return null;
      return (
        <aside className="mb-[22px] mt-[26px] rounded-xl border border-gray-200 bg-[#fafbfc] px-[18px] py-4">
          <p className="mb-3 text-xs font-bold uppercase tracking-[0.06em] text-[#617589]">
            {title || "Читайте также"}
          </p>
          {/* Ключ по месту, как и в подборке товаров: id здесь не обещан
              уникальным, а у примеров в инструкции он один на все карточки. */}
          {items.map((item, index) => (
            <CardRow key={index} item={item} href={articlePath(item.id, item.name)} />
          ))}
        </aside>
      );
    }

    case "estimate": {
      const rows = block.data.rows.filter((r) => r.name || r.price);
      if (!rows.length) return null;
      return (
        <div className="mb-[22px] overflow-hidden rounded-xl border border-gray-200">
          <p className="bg-[#f6f7f8] px-4 py-3 text-[15px] font-bold text-[#111418]">
            {block.data.title || "Расчёт стоимости"}
          </p>
          {rows.map((row, index) => (
            <div
              key={index}
              className="flex items-baseline gap-3 border-t border-[#eef1f4] px-4 py-2.5"
            >
              <span className="flex-1 text-[15px] text-gray-700">{row.name}</span>
              {toNumber(row.qty) ? (
                <span className="whitespace-nowrap text-[13px] text-[#9ca3af]">
                  ×{row.qty}
                </span>
              ) : null}
              <span className="whitespace-nowrap text-[15px] font-bold text-[#111418]">
                {row.price}
              </span>
            </div>
          ))}
          <div className="flex items-baseline justify-between border-t border-gray-200 bg-[#fafbfc] px-4 py-3">
            <span className="text-[13px] font-bold text-[#617589]">Итого</span>
            <span className="text-lg font-bold text-[#111418]">
              {rub(estimateTotal(block.data.rows))}
            </span>
          </div>
          <p className="px-4 pb-3 pt-2 text-xs text-[#9ca3af]">
            {block.data.note || "Цены ориентировочные, на дату публикации"}
          </p>
        </div>
      );
    }

    case "faq": {
      const items = block.data.items.filter((i) => i.q.trim());
      if (!items.length) return null;
      return (
        <div className="mb-[22px]">
          <p className="mb-2.5 text-[15px] font-bold text-[#111418]">
            {block.data.title || "Частые вопросы"}
          </p>
          {items.map((item, index) => (
            <details key={index} className="border-t border-gray-200">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-0.5 py-3.5 text-base font-semibold leading-[1.5] text-[#111418]">
                {item.q}
                <Icon name="keyboard_arrow_down" className="shrink-0 text-xl text-[#9ca3af]" />
              </summary>
              {item.a ? (
                <p className="px-0.5 pb-3.5 text-[15px] leading-[1.7] text-[#617589]">
                  {item.a}
                </p>
              ) : null}
            </details>
          ))}
          <div className="border-t border-gray-200" />
        </div>
      );
    }

    case "profileRef": {
      const d = block.data;
      if (!d.name.trim()) return null;
      return (
        <ProfileCard
          url={d.photo}
          kind={d.kind}
          id={d.id}
          name={d.name}
          note={d.note}
          // Адрес, телефоны и сайт партнёра автор набирает в несколько строк —
          // так они и должны встать.
          captionHtml={d.contacts ? escapeLines(d.contacts) : undefined}
          foot={photoFoot(d)}
        />
      );
    }

    case "beforeAfter": {
      const d = block.data;
      if (!d.before || !d.after) return null;
      return (
        <figure className="mb-[22px]">
          <div className="relative aspect-[16/10] overflow-hidden rounded-xl bg-[#f0f2f4]">
            <img src={d.after} alt="" className="absolute inset-0 size-full object-cover" />
            <div className="absolute left-0 top-0 h-full w-1/2 overflow-hidden">
              <img
                src={d.before}
                alt=""
                className="absolute left-0 top-0 aspect-[16/10] h-full object-cover"
              />
            </div>
            <div className="absolute bottom-0 left-1/2 top-0 w-0.5 bg-white shadow-[0_0_0_1px_rgba(17,20,24,.15)]" />
            <span className="absolute left-2.5 top-2.5 rounded-full bg-[rgba(17,20,24,.65)] px-[9px] py-[3px] text-[11px] font-bold text-white">
              Было
            </span>
            <span className="absolute right-2.5 top-2.5 rounded-full bg-[rgba(17,20,24,.65)] px-[9px] py-[3px] text-[11px] font-bold text-white">
              Стало
            </span>
          </div>
          {d.caption ? (
            <figcaption className="mt-2 text-[13px] text-[#617589]">{d.caption}</figcaption>
          ) : null}
        </figure>
      );
    }

    case "projectRef": {
      const d = block.data;
      if (!d.id) return null;
      return (
        <a
          href={`/projects/${d.id}`}
          className="mb-[22px] flex items-center gap-[14px] rounded-xl border border-gray-200 p-3 no-underline"
        >
          <img
            src={d.cover}
            alt=""
            className="h-[68px] w-24 shrink-0 rounded-[10px] bg-[#f0f2f4] object-cover"
          />
          <div className="min-w-0">
            <p className="text-[11px] font-bold uppercase tracking-[0.06em] text-[#9ca3af]">
              Проект в портфолио
            </p>
            <p className="mt-[3px] text-[15px] font-bold text-[#111418]">{d.name}</p>
            <p className="mt-0.5 text-[13px] text-[#617589]">{d.meta}</p>
          </div>
        </a>
      );
    }

    default:
      return null;
  }
}

/** Вся статья подряд. `anchors` — якоря заголовков по `block.id`. */
export function ArticleBlocks({
  blocks,
  anchors,
}: {
  blocks: ArticleBlock[];
  anchors?: Record<string, string>;
}) {
  return (
    <>
      {blocks.map((block) => (
        <ArticleBlockView key={block.id} block={block} anchorId={anchors?.[block.id]} />
      ))}
    </>
  );
}

/**
 * Есть ли снимок среди фото текста. Обложку почти всегда ставят из тех же
 * фото, и над статьёй она повторяла бы снимок, который читатель увидит через
 * абзац, — тогда её показывают только в карточке и превью ссылки.
 */
export function blocksShowPhoto(blocks: ArticleBlock[], url: string): boolean {
  return blocks.some(
    (block) =>
      (block.type === "image" && block.data.file.url === url) ||
      (block.type === "gallery" && block.data.images.includes(url)),
  );
}

/** Подпись вида блока — нужна редактору в шапке шторки и в панели действий. */
export function calloutHead(data: BlockData["callout"]): string {
  return data.title || CALLOUT_KINDS[data.kind].head;
}

export type { PersonRef };
