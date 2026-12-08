"use client";

import { useState } from "react";

import type {
  BranchHit,
  Highlight,
  SearchCompany,
  SearchProduct,
  SearchProject,
  SearchSpecialist,
} from "@/lib/app-search";
import { DASH, plural } from "@/lib/format";

import type { SecondaryKind } from "./branches";

/**
 * Карточки выдачи вкладок «Компании», «Специалисты», «Проекты» и короткая
 * товарная для вкладки «Все». Полная товарная карточка с сериями компаний
 * живёт в `ProductsTab`: ей нужны соседи по выдаче, этим — нет.
 *
 * Картинки — обычный img, а не next/image: файлы лежат в Object Storage, чей
 * хост в remotePatterns не заведён.
 */

const PROJECT_TYPES: Record<string, string> = {
  design_project: "Дизайн-проект",
  architectural_solution: "Архитектура",
  landscape_project: "Ландшафт",
};

const FIELD_TITLES: Record<string, string> = {
  full_name: "имя",
  specializations: "специализации",
  company_name: "компания",
  about: "о себе",
  name: "название",
  specialist_name: "автор",
  description: "описание",
};

/** Сниппет Typesense размечен `<mark>`; разбираем руками, а не вставляем HTML. */
function Marked({ text }: { text: string }) {
  const parts = text.split(/<\/?mark>/);
  return (
    <>
      {parts.map((part, index) =>
        index % 2 === 1 ? (
          <mark key={index} className="rounded-sm bg-yellow-200 px-0.5 text-neutral-text">
            {part}
          </mark>
        ) : (
          <span key={index}>{part}</span>
        ),
      )}
    </>
  );
}

/** Почему документ нашёлся: поле и совпавший кусок. Есть не у всех веток. */
function Matches({ highlights }: { highlights?: Highlight[] }) {
  const rows = (highlights ?? [])
    .map((row) => ({ field: row.field, text: row.snippet ?? row.snippets?.[0] ?? "" }))
    .filter((row) => row.text);
  if (rows.length === 0) return null;
  return (
    <ul className="flex flex-col gap-0.5 text-[12px] leading-snug text-neutral-text-secondary">
      {rows.slice(0, 3).map((row) => (
        <li key={row.field} className="line-clamp-2">
          <span className="font-semibold">{FIELD_TITLES[row.field] ?? row.field}:</span>{" "}
          <Marked text={row.text} />
        </li>
      ))}
    </ul>
  );
}

function Picture({ src, round = false }: { src?: string; round?: boolean }) {
  return (
    <span
      className={`grid size-14 shrink-0 place-items-center overflow-hidden bg-gray-100 text-[10px] text-neutral-text-secondary ${
        round ? "rounded-full" : "rounded-lg"
      }`}
    >
      {src ? <img src={src} alt="" loading="lazy" className="h-full w-full object-cover" /> : "Нет фото"}
    </span>
  );
}

function Tag({ children }: { children: React.ReactNode }) {
  return (
    <span className="rounded-md bg-gray-100 px-1.5 py-0.5 text-[11px] text-neutral-text-secondary">
      {children}
    </span>
  );
}

function Shell({
  position,
  dupe,
  document,
  children,
}: {
  position?: number;
  dupe?: boolean;
  document: Record<string, unknown>;
  children: React.ReactNode;
}) {
  const [raw, setRaw] = useState(false);
  return (
    <article
      className={`flex min-w-0 flex-col gap-2 rounded-xl border bg-white p-3 shadow-sm ${
        dupe ? "border-red-500 ring-1 ring-red-500" : "border-neutral-border"
      }`}
    >
      {children}
      <div className="mt-auto flex items-center gap-3 text-[11px] text-neutral-text-secondary">
        {position !== undefined ? <span className="tabular-nums">#{position}</span> : null}
        <span>id {String(document.id ?? DASH)}</span>
        {dupe ? <span className="font-bold text-red-600">повтор</span> : null}
        <button
          type="button"
          onClick={() => setRaw((value) => !value)}
          className="ml-auto inline-flex h-9 items-center rounded-md border border-neutral-border px-2.5 hover:bg-gray-50 md:h-auto md:px-2 md:py-0.5"
        >
          JSON
        </button>
      </div>
      {raw ? (
        <pre className="max-h-80 overflow-auto rounded-lg bg-gray-900 p-2.5 text-[11px] text-gray-200">
          {JSON.stringify(document, null, 2)}
        </pre>
      ) : null}
    </article>
  );
}

type CardProps = { hit: BranchHit; position?: number; dupe?: boolean };

function CompanyCard({ hit, position, dupe }: CardProps) {
  const company = hit.document as SearchCompany;
  return (
    <Shell position={position} dupe={dupe} document={hit.document}>
      <div className="flex min-w-0 items-start gap-3">
        <Picture src={company.logo_thumbnail} />
        <div className="min-w-0">
          <p className="font-semibold leading-snug text-neutral-text">
            {company.priority_rank !== undefined ? (
              <span title={`Приоритет ${company.priority_rank}`}>★ </span>
            ) : null}
            {company.name}
          </p>
          <div className="mt-1 flex flex-wrap gap-1">
            {company.is_nationwide ? <Tag>вся Россия</Tag> : null}
            {company.city_ids?.length ? <Tag>города: {company.city_ids.join(", ")}</Tag> : null}
          </div>
        </div>
      </div>
      {company.description ? (
        <p className="line-clamp-3 text-[13px] text-neutral-text-secondary">{company.description}</p>
      ) : null}
      <MatchedProducts hit={hit} />
    </Shell>
  );
}

/**
 * Почему компания в выдаче: найденные запросом товары, как их нарисует полоса
 * карточки в приложении. Нет ни товаров, ни счётчика — компания нашлась по
 * названию; счётчик без товаров — у найденных нет картинок, и приложение
 * покажет ассортимент.
 */
function MatchedProducts({ hit }: { hit: BranchHit }) {
  const products = hit.matched_products ?? [];
  const count = hit.matched_count ?? 0;
  if (!count) {
    return hit.matched_products ? (
      <p className="text-[12px] text-neutral-text-secondary">Нашлась по названию</p>
    ) : null;
  }
  return (
    <div className="flex flex-col gap-1.5">
      <p className="text-[12px] text-neutral-text-secondary">
        По запросу — {plural(count, "товар", "товара", "товаров")}
        {products.length ? null : ", у найденных нет фото"}
      </p>
      {products.length ? (
        <div className="grid grid-cols-3 gap-1.5">
          {products.map((product) => (
            <figure key={product.id} className="min-w-0" title={product.name}>
              <img
                src={product.image_thumbnail}
                alt=""
                loading="lazy"
                className="aspect-square w-full rounded-md bg-gray-100 object-cover"
              />
              <figcaption className="mt-0.5 line-clamp-2 text-[11px] leading-tight text-neutral-text-secondary">
                {product.name}
              </figcaption>
            </figure>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function SpecialistCard({ hit, position, dupe }: CardProps) {
  const person = hit.document as SearchSpecialist;
  return (
    <Shell position={position} dupe={dupe} document={hit.document}>
      <div className="flex min-w-0 items-start gap-3">
        <Picture src={person.avatar_thumbnail} round />
        <div className="min-w-0">
          <p className="font-semibold leading-snug text-neutral-text">
            {person.priority_rank !== undefined ? (
              <span title={`Приоритет ${person.priority_rank}`}>★ </span>
            ) : null}
            {person.full_name}
          </p>
          <p className="text-[13px] text-neutral-text-secondary">
            {[person.role, person.company_name].filter(Boolean).join(" · ") || DASH}
          </p>
          <div className="mt-1 flex flex-wrap gap-1">
            <Tag>стаж {person.experience_years}</Tag>
            <Tag>проектов {person.projects_count}</Tag>
            {person.is_nationwide ? <Tag>вся Россия</Tag> : null}
          </div>
        </div>
      </div>
      {person.specializations?.length ? (
        <p className="line-clamp-2 text-[13px] text-neutral-text-secondary">
          {person.specializations.join(", ")}
        </p>
      ) : null}
      <Matches highlights={hit.highlights} />
    </Shell>
  );
}

function ProjectCard({ hit, position, dupe }: CardProps) {
  const project = hit.document as SearchProject;
  return (
    <Shell position={position} dupe={dupe} document={hit.document}>
      <div className="flex min-w-0 items-start gap-3">
        <Picture src={project.thumbnail_url} />
        <div className="min-w-0">
          <p className="line-clamp-2 font-semibold leading-snug text-neutral-text">{project.name}</p>
          <p className="truncate text-[13px] text-neutral-text-secondary">
            {project.specialist_name || DASH}
          </p>
          <div className="mt-1 flex flex-wrap gap-1">
            <Tag>{project.is_idea ? "Идея" : (PROJECT_TYPES[project.type] ?? project.type) || "Проект"}</Tag>
            {project.product_count ? <Tag>товаров {project.product_count}</Tag> : null}
          </div>
        </div>
      </div>
      <Matches highlights={hit.highlights} />
    </Shell>
  );
}

export function SecondaryCard({ kind, ...props }: CardProps & { kind: SecondaryKind }) {
  if (kind === "companies") return <CompanyCard {...props} />;
  if (kind === "specialists") return <SpecialistCard {...props} />;
  return <ProjectCard {...props} />;
}

export function MiniProductCard({ hit }: { hit: BranchHit }) {
  const product = hit.document as SearchProduct;
  return (
    <Shell document={hit.document}>
      <div className="flex min-w-0 items-start gap-3">
        <Picture src={product.image_thumbnail} />
        <div className="min-w-0">
          <p className="line-clamp-2 font-semibold leading-snug text-neutral-text">{product.name}</p>
          <p className="text-[13px] text-neutral-text">
            {product.price > 0
              ? `${product.price.toLocaleString("ru-RU", { maximumFractionDigits: 2 })} ₽`
              : "Цена не указана"}
          </p>
          <p className="truncate text-[13px] text-neutral-text-secondary">
            {product.company_name || DASH} · {product.category_name || "Без категории"}
          </p>
        </div>
      </div>
    </Shell>
  );
}
