"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { Pagination } from "@/components/cabinet/Pagination";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { TransferPicker } from "@/components/ui/TransferPicker";
import {
  EMPTY_QUERY,
  deleteArticle,
  fetchArticle,
  hasActiveFilters,
  plural,
  saveArticle,
  searchArticles,
  transferArticle,
  type ArticleDoc,
  type ArticlesQuery,
  type StatusFilter,
} from "@/lib/articles";
import {
  articleEditHref,
  articleNewHref,
  type ArticlesScope,
} from "@/lib/articles-scope";

import { ArticleActionsSheet } from "./ArticleActionsSheet";
import { ArticleRow } from "./ArticleRow";
import type { ArticleHandlers } from "./actions";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Список статей — клиентская часть, одна на кабинет специалиста и на статьи
 * редакции в админке. Чьи статьи показывать, куда вести ссылки и есть ли у
 * статьи имя автора, экран не решает: это приезжает областью
 * (`lib/articles-scope.ts`).
 *
 * Три поведения перенесены из портфолио, потому что там они уже выяснены на
 * граблях: у каждого запроса свой номер и применяется только последний ответ;
 * скелетон показывается только на первой загрузке; «есть ли статьи вообще»
 * пересчитывается лишь при пустых фильтрах, иначе пустая выдача по слову в
 * поиске звала бы написать первую статью того, у кого их два десятка.
 *
 * Сводка (публикации, черновики, просмотры) приезжает вторым поиском в том же
 * пакете — см. `searchArticles`. Она стоит строкой под заголовком, а не тремя
 * карточками: на телефоне три карточки съедали верх экрана, а числа в них
 * читают раз в месяц.
 */


type ViewState = "loading" | "list" | "empty-initial" | "empty-filter" | "error";

const TABS: { key: StatusFilter; label: string }[] = [
  { key: "all", label: "Все" },
  { key: "published", label: "Опубликованные" },
  { key: "draft", label: "Черновики" },
];

export function ArticlesClient({ scope }: { scope: ArticlesScope }) {
  const router = useRouter();
  const showToast = useToast();
  const confirm = useConfirm();
  const phone = usePhone();

  const [query, setQuery] = useState<ArticlesQuery>(EMPTY_QUERY);
  const [searchText, setSearchText] = useState("");
  const [articles, setArticles] = useState<ArticleDoc[]>([]);
  const [stats, setStats] = useState({ published: 0, drafts: 0, views: 0 });
  const [totalPages, setTotalPages] = useState(1);
  const [view, setView] = useState<ViewState>("loading");
  const [menuFor, setMenuFor] = useState<ArticleDoc | null>(null);
  const [transferFor, setTransferFor] = useState<ArticleDoc | null>(null);

  const firstLoad = useRef(true);
  const hasAny = useRef(false);
  const requestId = useRef(0);
  const [reloadTick, setReloadTick] = useState(0);

  const runSearch = useCallback(
    async (current: ArticlesQuery) => {
      const id = ++requestId.current;
      if (firstLoad.current) setView("loading");

      try {
        const page = await searchArticles(scope, current);
        if (id !== requestId.current) return;

        setArticles(page.articles);
        setStats(page.stats);
        setTotalPages(page.totalPages);

        const filtersActive = hasActiveFilters(current);
        if (page.articles.length > 0) hasAny.current = true;
        else if (!filtersActive && current.page === 1) hasAny.current = false;

        if (page.articles.length === 0) {
          setView(!hasAny.current && !filtersActive ? "empty-initial" : "empty-filter");
        } else {
          setView("list");
        }
        firstLoad.current = false;
      } catch {
        if (id !== requestId.current) return;
        setView("error");
      }
    },
    [scope],
  );

  useEffect(() => {
    runSearch(query);
  }, [query, reloadTick, runSearch]);

  // Пауза перед поиском — те же 300 мс, что были в articles-list.js.
  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery((prev) =>
        prev.search === searchText.trim()
          ? prev
          : { ...prev, search: searchText.trim(), page: 1 },
      );
    }, 300);
    return () => clearTimeout(timer);
  }, [searchText]);

  /**
   * Фора на синхронизацию индекса: api-server пишет в Typesense
   * fire-and-forget, и сразу после PATCH оттуда приезжает ещё старый документ.
   * Число то же, что у роликов (`SYNC_LAG` в lib/videos.ts).
   */
  const reloadSoon = useCallback(() => {
    setTimeout(() => setReloadTick((n) => n + 1), 900);
  }, []);

  const handlers: ArticleHandlers = {
    onEdit: (article) => router.push(articleEditHref(scope, article.id)),

    onOpen: (article) => window.open(`/articles/${article.id}`, "_blank", "noopener"),

    onTransfer: (article) => setTransferFor(article),

    onShare: async (article) => {
      // Постоянная ссылка лежит у статьи (`share_url`), а в индексе поиска её
      // нет — за ней приходится сходить. Адрес по id тоже открывается, но он
      // длиннее и завязан на внутренний номер.
      let url = `${window.location.origin}/articles/${article.id}`;
      try {
        const detail = await fetchArticle(scope, Number(article.id));
        if (detail.share_url) url = detail.share_url;
      } catch {
        /* ссылка по id всё равно рабочая — молча оставляем её */
      }
      try {
        await navigator.clipboard.writeText(url);
        showToast("Ссылка скопирована", "success");
      } catch {
        showToast(url, "info");
      }
    },

    onUnpublish: async (article) => {
      const ok = await confirm({
        title: "Снять с публикации?",
        message: "Статья станет черновиком, и ссылка на неё перестанет открываться.",
        confirmLabel: "Снять",
        icon: "visibility_off",
      });
      if (!ok) return;
      try {
        await saveArticle(scope, Number(article.id), { is_published: false });
        showToast("Статья снята с публикации", "success");
        reloadSoon();
      } catch (error) {
        showToast((error as Error).message, "error");
      }
    },

    onDelete: async (article) => {
      const ok = await confirm({
        title: "Удалить статью?",
        message: `«${article.title?.trim() || "Без названия"}» и все её фотографии будут удалены. Отменить это нельзя.`,
        confirmLabel: "Удалить",
        danger: true,
        icon: "delete",
      });
      if (!ok) return;
      try {
        await deleteArticle(scope, Number(article.id));
        // Строку убираем сразу: ждать переиндексации, глядя на удалённую
        // статью, значит нажать «удалить» второй раз.
        setArticles((prev) => prev.filter((a) => a.id !== article.id));
        showToast("Статья удалена", "success");
        reloadSoon();
      } catch (error) {
        showToast((error as Error).message, "error");
      }
    },
  };

  function goToPage(page: number) {
    if (page < 1 || page > totalPages) return;
    setQuery((prev) => ({ ...prev, page }));
    // Прокручивается <main>, а не окно: так устроена оболочка кабинета.
    const main = document.querySelector("main");
    if (main) main.scrollTo({ top: 0, behavior: "smooth" });
  }

  const summary = [
    `${stats.published} ${plural(stats.published, "опубликована", "опубликованы", "опубликовано")}`,
    `${stats.drafts} ${plural(stats.drafts, "черновик", "черновика", "черновиков")}`,
    `${stats.views.toLocaleString("ru-RU")} ${plural(stats.views, "просмотр", "просмотра", "просмотров")}`,
  ].join(" · ");

  const newArticleLabel = "Новая статья";

  return (
    <PageColumn className="relative">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-start">
        <div className="min-w-0">
          <h1 className="text-[28px] font-bold leading-tight tracking-tight text-neutral-text md:text-4xl dark:text-white">
            {scope.title}
          </h1>
          <p className="mt-1 text-[13px] leading-normal text-neutral-text-secondary dark:text-gray-400">
            {view === "loading" ? "Загружаем список" : summary}
          </p>
          {/* Справка живёт рядом со списком, а не только в пустом экране: за
              разбором блоков возвращаются и на пятой статье, а найти его
              оказывалось негде. Там, где её отсюда не открыть, ссылки нет
              вовсе: кнопка, ведущая на чужой гейт, хуже её отсутствия. */}
          {scope.guideHref ? (
            <Link
              href={scope.guideHref}
              className="-ml-1 mt-1.5 inline-flex h-9 items-center gap-1.5 rounded-lg px-1 text-[13px] font-bold text-primary transition-colors md:hover:text-primary-dark"
            >
              <Icon name="help" className="text-lg" />
              Как писать статьи
            </Link>
          ) : null}
        </div>

        {/* Кнопка стоит либо в шапке, либо плавающей над списком — но одна.
            Выбор деревом, а не медиазапросом: спрятать CSS-ом умеет, а
            перенести нет, и две кнопки означали бы две правды о том, что
            нажали. */}
        {!phone ? (
          <button
            type="button"
            onClick={() => router.push(articleNewHref(scope))}
            className="flex h-10 shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-all hover:bg-primary-dark active:scale-95"
          >
            <Icon name="add" className="text-xl" />
            {newArticleLabel}
          </button>
        ) : null}
      </div>

      {/* Чьи статьи: вкладки есть только там, где авторы разные. */}
      {scope.authorTabs.length > 1 ? (
        <div className="flex gap-1 rounded-lg bg-[#f0f2f4] p-1 dark:bg-gray-800">
          {scope.authorTabs.map((tab) => {
            const active = query.author === tab.key;
            return (
              <button
                key={tab.key}
                type="button"
                onClick={() => setQuery((prev) => ({ ...prev, author: tab.key, page: 1 }))}
                className={`h-9 flex-1 rounded-md text-sm transition-all ${
                  active
                    ? "bg-white font-bold text-primary shadow-sm dark:bg-gray-700"
                    : "font-medium text-gray-600 dark:text-gray-400"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>
      ) : null}

      <label className="flex h-11 items-center gap-2.5 rounded-lg bg-[#f0f2f4] px-3 dark:bg-gray-800">
        <Icon name="search" className="text-xl text-gray-400" />
        <input
          value={searchText}
          onChange={(event) => setSearchText(event.target.value)}
          type="search"
          placeholder={scope.searchPlaceholder}
          className="min-w-0 flex-1 border-none bg-transparent p-0 text-[15px] text-neutral-text placeholder:text-gray-500 focus:ring-0 dark:text-white"
        />
      </label>

      <div className="flex gap-1 rounded-lg bg-[#f0f2f4] p-1 dark:bg-gray-800">
        {TABS.map((tab) => {
          const active = query.status === tab.key;
          return (
            <button
              key={tab.key}
              type="button"
              onClick={() => setQuery((prev) => ({ ...prev, status: tab.key, page: 1 }))}
              className={`h-9 flex-1 rounded-md text-sm transition-all ${
                active
                  ? "bg-white font-bold text-primary shadow-sm dark:bg-gray-700"
                  : "font-medium text-gray-600 dark:text-gray-400"
              }`}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      {view === "loading" ? (
        <div className="rounded-xl border border-gray-100 bg-white shadow-sm dark:border-gray-700 dark:bg-[#1a2632]">
          {Array.from({ length: 4 }).map((_, index) => (
            <div
              key={index}
              className="flex animate-pulse items-center gap-3 border-b border-gray-100 p-3 last:border-b-0 dark:border-gray-700"
            >
              <div className="h-[66px] w-[88px] shrink-0 rounded-lg bg-gray-200 dark:bg-gray-700" />
              <div className="flex-1 space-y-2">
                <div className="h-4 w-3/4 rounded bg-gray-200 dark:bg-gray-700" />
                <div className="h-3 w-1/2 rounded bg-gray-200 dark:bg-gray-700" />
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {view === "list" ? (
        <div className="rounded-xl border border-gray-100 bg-white shadow-sm dark:border-gray-700 dark:bg-[#1a2632]">
          {articles.map((article) => (
            <ArticleRow key={article.id} scope={scope} article={article} onMenu={setMenuFor} />
          ))}
        </div>
      ) : null}

      {view === "empty-initial" ? (
        <div className="flex flex-col items-center justify-center gap-5 py-16 text-center">
          <div className="flex size-24 items-center justify-center rounded-2xl bg-[#f0f2f4] dark:bg-gray-800">
            <Icon name="article" className="text-[52px] text-gray-300 dark:text-gray-600" />
          </div>
          <div className="flex flex-col gap-2">
            <p className="text-xl font-bold text-neutral-text dark:text-white">
              {scope.emptyTitle}
            </p>
            <p className="max-w-sm text-sm text-neutral-text-secondary dark:text-gray-400">
              {scope.emptyLead}
            </p>
          </div>
          <button
            type="button"
            onClick={() => router.push(articleNewHref(scope))}
            className="flex h-11 items-center justify-center gap-2 rounded-lg bg-primary px-6 text-sm font-bold text-white shadow-sm transition-all hover:bg-primary-dark active:scale-95"
          >
            <Icon name="add" className="text-xl" />
            Написать первую статью
          </button>
          {scope.guideHref ? (
            <Link
              href={scope.guideHref}
              className="inline-flex h-9 items-center gap-1.5 text-sm font-bold text-primary transition-colors md:hover:text-primary-dark"
            >
              <Icon name="help" className="text-lg" />
              Сначала прочитать, как это делается
            </Link>
          ) : null}
        </div>
      ) : null}

      {view === "empty-filter" ? (
        <div className="flex flex-col items-center justify-center gap-4 py-14 text-center">
          <Icon name="search_off" className="text-[52px] text-gray-300 dark:text-gray-600" />
          <div className="flex flex-col gap-1">
            <p className="font-semibold text-neutral-text dark:text-white">Ничего не нашлось</p>
            <p className="text-sm text-neutral-text-secondary dark:text-gray-400">
              Измените запрос или сбросьте фильтры.
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              setSearchText("");
              setQuery(EMPTY_QUERY);
            }}
            className="min-h-11 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
          >
            Сбросить фильтры
          </button>
        </div>
      ) : null}

      {view === "error" ? (
        <div className="flex flex-col items-center justify-center gap-4 py-14 text-center">
          <Icon name="error" className="text-5xl text-red-400" />
          <div className="flex flex-col gap-1">
            <p className="font-semibold text-neutral-text dark:text-white">
              Не удалось загрузить статьи
            </p>
            <p className="text-sm text-neutral-text-secondary dark:text-gray-400">
              Проверьте соединение и попробуйте снова.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setReloadTick((n) => n + 1)}
            className="flex min-h-11 items-center gap-2 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
          >
            <Icon name="refresh" className="text-lg" />
            Повторить
          </button>
        </div>
      ) : null}

      {/* Общая разметка страниц: на телефоне «Назад · 3 из 12 · Далее»
          вместо ряда номеров по 40px, как у портфолио. */}
      {view === "list" ? (
        <Pagination page={query.page} totalPages={totalPages} onChange={goToPage} className="pt-2" />
      ) : null}

      {/* Плавающая кнопка стоит на нижнем краю области прокрутки, а не окна:
          `fixed bottom-0` на iPhone отмеряется от layout viewport, замеренного
          при видимых панелях браузера, и кнопка зависла бы над их высотой. */}
      {phone ? (
        <button
          type="button"
          onClick={() => router.push(articleNewHref(scope))}
          className="sticky bottom-4 z-10 ml-auto flex h-12 items-center gap-2 rounded-full bg-primary pl-4 pr-5 text-sm font-bold text-white shadow-[0_6px_16px_rgba(19,127,236,.35)] transition-transform active:scale-95"
        >
          <Icon name="add" className="text-[22px]" />
          {newArticleLabel}
        </button>
      ) : null}

      <ArticleActionsSheet
        scope={scope}
        article={menuFor}
        onClose={() => setMenuFor(null)}
        handlers={handlers}
      />

      {/* Передача владения. Шторка выбора получателя общая с админскими
          роликами (`components/ui/TransferPicker`), и держать её здесь можно
          только потому, что вне области `canTransfer` она никогда не
          открывается. */}
      <TransferPicker
        open={transferFor !== null}
        onClose={() => setTransferFor(null)}
        title="Передать статью эксперту"
        subtitle={
          transferFor
            ? `«${transferFor.title?.trim() || "Без названия"}» перейдёт эксперту: он станет её автором и сможет править её в своём кабинете. Из статей Благоустрой она пропадёт.`
            : ""
        }
        types={["specialist"]}
        onTransfer={async (target) => {
          if (!transferFor) return;
          await transferArticle(scope, Number(transferFor.id), target.id);
          showToast(`Статья передана: ${target.name}`, "success");
          // Шторку закрывает она сама (`onClose` после удачной передачи), и
          // закрывать её здесь вторым способом значит завести второго хозяина
          // у одного состояния.
          reloadSoon();
        }}
      />
    </PageColumn>
  );
}
