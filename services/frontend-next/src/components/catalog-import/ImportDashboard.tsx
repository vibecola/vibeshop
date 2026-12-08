"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon, type IconName } from "@/components/icons/Icon";
import { usePhone } from "@/components/cabinet/usePhone";
import { ExportSheet } from "@/components/catalog-import/ExportSheet";
import { ImportWizard } from "@/components/catalog-import/ImportWizard";
import { IssuesReport } from "@/components/catalog-import/IssuesReport";
import { RulePicker } from "@/components/catalog-import/RulePicker";
import {
  buildSourceActions,
  type SourceHandlers,
} from "@/components/catalog-import/source-actions";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  createFeed,
  deleteFeed,
  feedImporterName,
  feedsRefreshMs,
  feedTitle,
  fetchFeeds,
  isSyncing,
  scheduleLabel,
  syncFeedNow,
  updateFeed,
  type FeedSource,
} from "@/lib/catalog-feeds";
import {
  fetchImporters,
  fetchUploads,
  formatDate,
  formatNumber,
  isCancelled,
  isFailed,
  isTerminal,
  isValidateReady,
  OFFICIAL_FORMAT,
  pluralize,
  statusLine,
  userErrorText,
  type ImportFormat,
  type ImportJob,
} from "@/lib/catalog-import";
import type { ImportScope } from "@/lib/catalog-import-scope";
import { fetchMappings } from "@/lib/category-mappings";
import { fetchPlacementSummary } from "@/lib/category-placement";
import { productsInSectionsTitle } from "@/lib/category-placement-logic";
import {
  looksLikeFeedUrl,
  probeDetail,
  probeFeedUrl,
  probeVerdict,
  tellsFormat,
  type FeedProbe,
  type ProbeVerdict,
} from "@/lib/feed-probe";
import { codeAdvice, codeLabel } from "@/lib/import-codes";
import { photoStage } from "@/lib/photo-queue-logic";
import { countCompanyProducts } from "@/lib/products";

/**
 * Пульт каталога (NEC-544, направление B из макета).
 *
 * Порядок блоков сверху вниз отвечает на вопросы в том порядке, в каком они у
 * компании возникают: что сейчас на витрине → идёт ли работа → откуда мы берём
 * товары → что было раньше. Прежний экран начинался с мастера загрузки файла,
 * то есть с действия, которое нужно раз в месяц.
 *
 * Один на кабинет и админку, различие целиком в `ImportScope`. Раньше экранов
 * было два, и второй показывал только задачи: админ, пришедший разобраться,
 * почему у компании не обновляются товары, не видел ни одного источника —
 * то есть не видел ровно того, в чём беда и заключалась.
 *
 * `scope` приходит из серверного компонента и потому ссылочно постоянен: он
 * собирается один раз на серверный рендер и переживает любое число
 * перерисовок клиента. На нём и стоят зависимости эффектов.
 */

type Props = {
  scope: ImportScope;
  /** `?v=` для ссылки на шаблон: в браузере `assetQuery()` вернёт пустую строку. */
  assetVersion: string;
  /** Крошки над заголовком. Кабинету не нужны, админке нужны. */
  breadcrumbs?: React.ReactNode;
  /**
   * Строка под заголовком.
   *
   * Различается не оформлением, а лицом: компании экран говорит «ваши товары»,
   * админу — «товары компании». Одна фраза на оба случая звучала бы казённо в
   * кабинете и странно в админке.
   */
  intro: string;
};

export function ImportDashboard({ scope, assetVersion, breadcrumbs, intro }: Props) {
  const { companyId } = scope;
  const toast = useToast();
  const confirm = useConfirm();

  const [feeds, setFeeds] = useState<FeedSource[]>([]);
  const [jobs, setJobs] = useState<ImportJob[]>([]);
  const [importers, setImporters] = useState<ImportFormat[]>([OFFICIAL_FORMAT]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");
  /** Источник, чьи настройки открыты. `"new"` — форма заведения. */
  const [sheet, setSheet] = useState<FeedSource | "new" | null>(null);
  /** Источник, чьи правила разбора открыты. Только в админке (`canSetFeedRules`). */
  const [rules, setRules] = useState<FeedSource | null>(null);
  /** Открыт выбор «по ссылке / файлом». */
  const [adding, setAdding] = useState(false);
  /** Открыта выгрузка каталога в файл. */
  const [exporting, setExporting] = useState(false);
  const [wizard, setWizard] = useState<{ seq: number; jobId: string | null } | null>(null);
  const [report, setReport] = useState<ImportJob | null>(null);
  /*
   * Сколько товаров на витрине — из КАТАЛОГА, а не из отчёта импорта.
   *
   * Раньше плитка показывала `parsed_rows` последней задачи, и на компании с
   * двумя источниками это была прямая неправда: последним синхронизировался
   * фид на 27 позиций, а в каталоге лежало 240. Отчёт импорта отвечает на
   * вопрос «сколько строк прочиталось в этот раз», а плитка спрашивает
   * «сколько у меня товаров» — это разные числа, и совпадают они только у
   * компании с одним источником.
   *
   * `null` — посчитать не удалось. Ноль означал бы пустой каталог.
   */
  const [onShelf, setOnShelf] = useState<number | null>(null);
  /*
   * Сколько папок поставщика ждут ответа «куда класть».
   *
   * Считаем по самой очереди, а не по `pending_category_count` источников, и
   * это не лишний запрос. У ленты счётчик меряет СТРОКИ последнего импорта, и
   * товар, который тянут две ленты, посчитан там дважды; очередь считает ПАПКИ,
   * и папка одна. Возьми мы число у лент, пульт обещал бы одно, а экран очереди
   * показывал другое, и правым выглядел бы тот, кто громче.
   *
   * `null` — не посчитали. Ноль скрыл бы приглашение вовсе.
   */
  const [waitingFolders, setWaitingFolders] = useState<number | null>(null);

  /**
   * Товары, которые лежат в общих разделах, а не на полках.
   *
   * Считается рядом с очередью и по той же причине: после импорта в раздел
   * падают новинки смешанной папки, и позвать разложить их надо здесь, а не
   * ждать, пока компания сама откроет очередь. `null` — не посчитали.
   */
  const [inSections, setInSections] = useState<number | null>(null);

  /*
   * Один опрос на оба списка, а не два таймера.
   *
   * Источники и задачи описывают одно и то же событие с двух сторон: фид
   * «синхронизируется», потому что по нему идёт задача. Разъехавшись во
   * времени, два таймера рисовали бы кадр, в котором работа уже кончилась
   * вверху экрана и ещё идёт внизу.
   */
  // Частоту опроса решает СВЕЖИЙ список, а не тот, что был при постановке
  // таймера: иначе началась синхронизация — а следующий опрос всё равно через
  // пятнадцать секунд, и это ровно тот дедлок, который чинит NEC-541.
  const feedsRef = useRef<FeedSource[]>([]);
  feedsRef.current = feeds;

  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const alive = useRef(true);

  const load = useCallback(async () => {
    try {
      const [nextFeeds, active, completed] = await Promise.all([
        fetchFeeds(scope),
        fetchUploads(companyId, "active"),
        fetchUploads(companyId, "completed"),
      ]);
      if (!alive.current) return;
      setFeeds(nextFeeds);
      setJobs([...active, ...completed]);
      setError("");
    } catch (e) {
      if (!alive.current) return;
      // Экран не гасим: устаревшие числа честнее пустоты, и рядом с ними
      // стоит строка о том, что связи нет.
      setError(userErrorText(e instanceof Error ? e.message : e));
    } finally {
      if (alive.current) setLoaded(true);
    }
  }, [scope, companyId]);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      if (timer.current) clearTimeout(timer.current);
    };
  }, []);

  useEffect(() => {
    let stopped = false;

    const tick = async () => {
      await load();
      if (stopped || !alive.current) return;
      timer.current = setTimeout(tick, feedsRefreshMs(feedsRef.current));
    };
    void tick();

    return () => {
      stopped = true;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [load]);

  // «Обновлено» спрашивает про удачный прогон. Упавший тоже несёт сводку, и
  // без этого исключения плитка подписывала бы временем падения фразу
  // «каталог обновлён».
  const lastDone =
    jobs.find((job) => isTerminal(job) && !isFailed(job) && job.stats) ?? null;
  const lastDoneId = lastDone?.job_id ?? null;

  useEffect(() => {
    let stopped = false;
    // Без id: компанейский адрес, компанию берёт сессия. С id — админский,
    // и кабинету он ответил бы 403.
    void fetchImporters(scope.pathCompanyId).then((list) => {
      if (!stopped) setImporters(list);
    });
    return () => {
      stopped = true;
    };
  }, [scope]);

  /*
   * Витрина и очередь папок — итог прогона, поэтому пересчитываются на каждый
   * новый завершённый прогон, а не только при открытии экрана.
   *
   * Раньше оба числа читались один раз: синк, закончившийся при открытом
   * экране, заводил папку в очередь, а приглашение «папка ждёт ответа» так и не
   * появлялось до перезагрузки — и прогон с четырьмя отложенными товарами
   * выглядел прогоном, в котором ничего не произошло.
   */
  useEffect(() => {
    let stopped = false;
    void countCompanyProducts(scope.pathCompanyId).then((count) => {
      if (!stopped) setOnShelf(count);
    });
    void fetchMappings(scope)
      .then((list) => {
        if (!stopped) {
          setWaitingFolders(list.filter((row) => row.target_category_id == null).length);
        }
      })
      .catch(() => {
        if (!stopped) setWaitingFolders(null);
      });
    void fetchPlacementSummary(scope)
      .then((rows) => {
        if (!stopped) setInSections(rows.reduce((sum, row) => sum + row.products, 0));
      })
      .catch(() => {
        if (!stopped) setInSections(null);
      });
    return () => {
      stopped = true;
    };
  }, [scope, lastDoneId]);

  // Задача, дождавшаяся подтверждения, не терминальная, но и не «идёт сейчас»:
  // без этого исключения одна задача в `awaiting_apply` рисовала сразу две
  // карточки — «ждёт вашего подтверждения» и «идёт сейчас» с полосой на 100%.
  const waiting = jobs.find((job) => isValidateReady(job)) ?? null;
  const running = jobs.find((job) => !isTerminal(job) && !isValidateReady(job)) ?? null;
  /*
   * Компания, у которой ещё ничего не было: ни источника, ни одной загрузки.
   *
   * Ей не нужны три плитки с прочерками и пустой список источников: «Не
   * загрузилось: результат неизвестен» на первом же экране читается как
   * поломка. Ей нужен один вопрос, «как загрузить товары», и ответ на него
   * стоит на месте плиток. Карточка очереди категорий остаётся: это факт, а
   * не пустота.
   */
  const fresh = loaded && feeds.length === 0 && jobs.length === 0;

  const onSync = async (feed: FeedSource) => {
    try {
      await syncFeedNow(feed.id);
      toast("Синхронизация запущена");
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Не удалось запустить.", "error");
    }
  };

  const onDelete = async (feed: FeedSource) => {
    // Соседний источник с удалением пропавших — это механизм инцидента
    // NEC-540, а не теория. Список товаров, приехавших с этого источника,
    // удаляется вместе с ним (`feed_source_skus`, ON DELETE CASCADE), и с
    // этого момента соседняя выгрузка видит их как «пропавшие у меня».
    const neighbourDeletes = feeds.some(
      (item) => item.id !== feed.id && item.delete_missing,
    );
    const ok = await confirm({
      title: "Удалить источник?",
      message: neighbourDeletes
        ? "Товары, которые с него приехали, останутся в каталоге, но перестанут быть защищены. Другой ваш источник удаляет товары, пропавшие из своей выгрузки, и на ближайшей синхронизации уберёт их с витрины."
        : "Товары, которые с него приехали, останутся в каталоге. Обновляться они перестанут.",
      confirmLabel: "Удалить",
      danger: true,
    });
    if (!ok) return;
    try {
      await deleteFeed(feed.id);
      toast("Источник удалён");
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Не удалось удалить.", "error");
    }
  };

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-5 px-4 py-6">
      {breadcrumbs}

      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold leading-tight text-neutral-text sm:text-3xl">
            Импорт каталога
          </h1>
          <p className="mt-1 text-sm text-neutral-text-secondary">{intro}</p>
        </div>
        <div className="flex shrink-0 flex-wrap gap-2">
          {/* «Инструкция» на телефоне занимала место главной кнопки. Она нужна
              тому, кто ещё не решил, что делать, — то есть внутри выбора, а не
              рядом с ним. Выше 640px место есть, и лишнее нажатие там не надо. */}
          {scope.guideHref ? (
            <Link
              href={scope.guideHref}
              className="hidden h-11 items-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text shadow-sm hover:bg-gray-50 sm:inline-flex"
            >
              <Icon name="menu_book" className="text-xl" />
              Инструкция
            </Link>
          ) : null}
          {/* Выгрузка нужна тому, у кого каталог уже есть: новой компании
              кнопка «скачать пустоту» только мешала бы выбрать главное. */}
          {fresh ? null : (
            <button
              type="button"
              onClick={() => setExporting(true)}
              aria-label="Выгрузить каталог"
              className="inline-flex h-11 items-center gap-2 rounded-lg border border-neutral-border bg-white px-3 text-sm font-bold text-neutral-text shadow-sm hover:bg-gray-50 sm:px-4"
            >
              <Icon name="download" className="text-xl" />
              <span className="hidden sm:inline">Выгрузить</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => setAdding(true)}
            className="inline-flex h-11 items-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white shadow-sm hover:bg-primary/90"
          >
            <Icon name="add" className="text-xl" />
            Добавить товары
          </button>
        </div>
      </header>

      {error ? (
        <p className="flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">
          <Icon name="cloud_off" className="mt-0.5 shrink-0 text-base" />
          {error} Числа ниже могли устареть.
        </p>
      ) : null}

      {fresh ? (
        <StartScreen
          guideHref={scope.guideHref}
          onLink={() => setSheet("new")}
          onFile={() => setWizard({ seq: Date.now(), jobId: null })}
        />
      ) : (
        <Tiles
          job={lastDone}
          feeds={feeds}
          loaded={loaded}
          jobs={jobs}
          onShelf={onShelf}
          onOpenIssues={() => {
            const job = worstRunJob(feeds, jobs) ?? lastDone;
            if (job) setReport(job);
          }}
        />
      )}

      {waitingFolders ? (
        <FoldersWaiting count={waitingFolders} href={scope.mappingHref} />
      ) : null}

      {/* `?show=sections`: такие папки живут на вкладке «Разобрано», а очередь
          открывается на соседней. Карточка обязана привести к ним, а не к вкладке
          рядом с ними. */}
      {inSections ? <ProductsInSections count={inSections} href={`${scope.mappingHref}?show=sections`} /> : null}

      {waiting ? (
        <WaitingCard
          job={waiting}
          feed={feeds.find((item) => item.id === waiting.feed_source_id) ?? null}
          onOpen={() => setWizard({ seq: Date.now(), jobId: waiting.job_id })}
          onSync={() => {
            const feed = feeds.find((item) => item.id === waiting.feed_source_id);
            if (feed) void onSync(feed);
          }}
          onUpload={() => setWizard({ seq: Date.now(), jobId: null })}
        />
      ) : null}

      {running ? (
        <RunningCard
          job={running}
          feeds={feeds}
          onOpen={() => setWizard({ seq: Date.now(), jobId: running.job_id })}
        />
      ) : null}

      {fresh ? null : (
        <Sources
          feeds={feeds}
          jobs={jobs}
          loaded={loaded}
          scope={scope}
          onAdd={() => setAdding(true)}
          onSync={onSync}
          onIssues={(feed) => {
            const job = jobs.find((item) => item.job_id === feed.last_job_id);
            if (job) setReport(job);
          }}
          onUpload={() => setWizard({ seq: Date.now(), jobId: null })}
          handlers={{ onEdit: setSheet, onRules: setRules, onDelete: onDelete }}
        />
      )}

      <History jobs={jobs} feeds={feeds} onOpen={(job) => setWizard({ seq: Date.now(), jobId: job.job_id })} />

      {report ? (
        <IssuesReport
          job={report}
          mappingHref={scope.mappingHref}
          productsHref={scope.productsHref}
          onClose={() => setReport(null)}
        />
      ) : null}

      {sheet ? (
        <FeedSheet
          scope={scope}
          feed={sheet === "new" ? null : sheet}
          otherFeeds={feeds.filter((item) => sheet === "new" || item.id !== sheet.id).length}
          onClose={() => setSheet(null)}
          onSaved={async () => {
            setSheet(null);
            await load();
          }}
        />
      ) : null}

      {exporting ? <ExportSheet scope={scope} onClose={() => setExporting(false)} /> : null}

      <AddSheet
        open={adding}
        guideHref={scope.guideHref}
        onClose={() => setAdding(false)}
        onLink={() => {
          setAdding(false);
          setSheet("new");
        }}
        onFile={() => {
          setAdding(false);
          setWizard({ seq: Date.now(), jobId: null });
        }}
      />

      {/* Правила разбора источника (NEC-547). Шторка, а не отдельный экран:
          решение принимается по числам о ЭТОМ источнике, и уводить за ними на
          другой адрес значит терять то, из-за чего сюда пришли. */}
      {rules ? (
        <BottomSheet
          open
          onClose={() => setRules(null)}
          title="Правила разбора"
          subtitle={feedTitle(rules)}
        >
          <RulePicker
            feedSourceId={rules.id}
            disabled={false}
            onApplied={() => void load()}
          />
        </BottomSheet>
      ) : null}

      {wizard ? (
        <ImportWizard
          key={wizard.seq}
          scope={scope}
          importers={uploadableFormats(importers)}
          initialJobId={wizard.jobId}
          onClose={() => setWizard(null)}
          onJobUpdate={() => void load()}
          onJobsChanged={() => void load()}
          onDownloadTemplate={() => {
            window.location.href = `/static/templates/catalog-import-template.xlsx${assetVersion}`;
          }}
        />
      ) : null}
    </div>
  );
}

/**
 * Три числа, которые и есть ответ на «работает или нет».
 *
 * `null` здесь означает «сервер не считал», и рисовать вместо него ноль
 * нельзя: «на витрине 0 товаров» и «мы не знаем, сколько» — разные новости, и
 * первая заставит компанию искать пропажу, которой нет.
 */
function Tiles({
  job,
  feeds,
  loaded,
  jobs,
  onShelf,
  onOpenIssues,
}: {
  job: ImportJob | null;
  feeds: FeedSource[];
  loaded: boolean;
  jobs: ImportJob[];
  onShelf: number | null;
  onOpenIssues: () => void;
}) {
  const missed = missedTotal(feeds, jobs);
  const pending = pendingTotal(feeds, jobs);
  const reason = topReason(feeds, job);
  // Плитка открывает разбор, только если открывать есть что: кнопка, которая
  // показывает пустой отчёт, хуже неподвижного числа.
  const clickable = Boolean(missed && missed > 0);
  const Tag = clickable ? "button" : "div";

  if (!loaded) {
    return (
      <div className="grid gap-4 sm:grid-cols-3">
        {[0, 1, 2].map((i) => (
          <div key={i} className="h-28 animate-pulse rounded-xl bg-white" />
        ))}
      </div>
    );
  }

  return (
    // На телефоне плитки стоят строками, а не карточками: три карточки высотой
    // 112px занимали первый экран целиком, и «идёт сейчас» с источниками
    // оказывались ниже сгиба — то есть главный ответ экрана человек не видел
    // без прокрутки. Выше 640px места хватает, и карточки остаются.
    <div className="flex flex-col overflow-hidden rounded-xl border border-neutral-border bg-white shadow-sm sm:grid sm:grid-cols-3 sm:gap-4 sm:border-0 sm:bg-transparent sm:shadow-none">
      <div className="flex items-baseline gap-3 border-b border-gray-100 px-4 py-3 sm:block sm:rounded-xl sm:border sm:border-neutral-border sm:p-5 sm:shadow-sm">
        <div className="flex min-w-0 flex-1 items-center gap-2 text-[13px] font-bold text-neutral-text-secondary sm:flex-none">
          <Icon name="storefront" className="text-xl" />
          На витрине
        </div>
        <div
          data-testid="tile-on-shelf"
          className="text-xl font-bold leading-none tabular-nums sm:mt-2 sm:text-3xl"
        >
          {onShelf == null ? "—" : formatNumber(onShelf)}
        </div>
        <div className="hidden text-[13px] text-neutral-text-secondary sm:mt-1 sm:block">
          {onShelf == null
            ? "посчитать не удалось"
            : `${pluralize(onShelf, ["товар", "товара", "товаров"])} в каталоге`}
        </div>
      </div>

      <div className="flex items-baseline gap-3 border-b border-gray-100 px-4 py-3 sm:block sm:rounded-xl sm:border sm:border-neutral-border sm:p-5 sm:shadow-sm">
        <div className="flex min-w-0 flex-1 items-center gap-2 text-[13px] font-bold text-neutral-text-secondary sm:flex-none">
          <Icon name="sync" className="text-xl" />
          Обновлено
        </div>
        <div
          data-testid="tile-updated"
          className="shrink-0 text-right text-[15px] font-bold leading-tight sm:mt-2 sm:text-left sm:text-xl"
        >
          {job?.finished_at ? formatDate(job.finished_at) : "Ещё не обновлялось"}
        </div>
        <div className="hidden truncate text-[13px] text-neutral-text-secondary sm:mt-1 sm:block">
          {job ? jobSourceName(job, feeds) : "Добавьте источник или загрузите файл"}
        </div>
      </div>

      <Tag
        {...(clickable
          ? { type: "button" as const, onClick: onOpenIssues }
          : {})}
        className={`flex items-baseline gap-3 px-4 py-3 text-left sm:block sm:rounded-xl sm:border sm:p-5 sm:shadow-sm ${
          missed && missed > 0
            ? "bg-amber-50 sm:border-amber-200"
            : "sm:border-neutral-border sm:bg-white"
        }`}
      >
        <div
          className={`flex min-w-0 flex-1 items-center gap-2 text-[13px] font-bold sm:flex-none ${
            missed && missed > 0 ? "text-amber-700" : "text-neutral-text-secondary"
          }`}
        >
          <Icon name={missed && missed > 0 ? "warning" : "check_circle"} className="text-xl" />
          Не загрузилось
        </div>
        <div
          data-testid="tile-missed"
          className={`text-xl font-bold leading-none tabular-nums sm:mt-2 sm:text-3xl ${
            missed && missed > 0 ? "text-amber-900" : ""
          }`}
        >
          {missed == null ? "—" : formatNumber(missed)}
        </div>
        <div className="hidden text-[13px] text-neutral-text-secondary sm:mt-1 sm:block">
          {missed == null
            ? "результат последней синхронизации неизвестен"
            : missed === 0
              ? pending > 0
                ? `ошибок нет, ${formatNumber(pending)} ${pluralize(pending, ["товар ждёт", "товара ждут", "товаров ждут"])} категории`
                : "всё, что было в выгрузках, доехало"
              : `${reasonWording(reason)}. Посмотреть, какие`}
        </div>
      </Tag>
    </div>
  );
}

/**
 * Папки поставщика, для которых мы не знаем полку.
 *
 * Синим, а не жёлтым: это единственная строка на пульте, которая не про сбой.
 * Импорт прошёл, товары прочитаны, вопрос остался у нас к компании. Тем же
 * синим подписан третий исход в разборе ошибок, и цвет здесь несёт тот же
 * смысл, что и там.
 *
 * Приглашение стоит на пульте, а не только в разборе ошибок, по второму уроку
 * NEC-540: диагностика лежала в базе с первого дня и не доезжала до человека,
 * который мог её починить. За разбором ошибок ещё надо догадаться нажать.
 */
function FoldersWaiting({ count, href }: { count: number; href: string }) {
  return (
    <a
      href={href}
      className="flex items-start gap-3 rounded-xl border border-sky-200 bg-sky-50 p-3.5 hover:bg-sky-100/70"
    >
      <Icon name="category" className="mt-0.5 shrink-0 text-xl text-primary" />
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-bold text-neutral-text">
          {formatNumber(count)} {pluralize(count, ["папка", "папки", "папок"])} из вашей
          выгрузки {pluralize(count, ["ждёт", "ждут", "ждут"])} ответа
        </span>
        <span className="mt-0.5 block text-[13px] text-neutral-text-secondary">
          Это не ошибка. Товары уже у вас в каталоге, но не на витрине: скажите,
          на какую полку их положить, и все они, кроме черновиков, появятся у
          покупателей.
        </span>
      </span>
      <Icon name="arrow_forward" className="mt-0.5 shrink-0 text-xl text-primary" />
    </a>
  );
}

/**
 * Товары в общих разделах.
 *
 * Жёлтым, а не синим, как папки в очереди: те ждут ответа и на витрине их нет,
 * эти на витрине есть, но не там, где их ищут. Разные беды — разный цвет, и
 * слова в карточке называют разницу.
 */
function ProductsInSections({ count, href }: { count: number; href: string }) {
  return (
    <a
      href={href}
      className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-3.5 hover:bg-amber-100/70"
    >
      <Icon name="warning" className="mt-0.5 shrink-0 text-xl text-amber-600" />
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-bold text-neutral-text">{productsInSectionsTitle(count)}</span>
        <span className="mt-0.5 block text-[13px] text-neutral-text-secondary">
          Покупатели находят их только в разделе, а не на полках. Разложите их: для многих уже есть подсказка.
        </span>
      </span>
      <Icon name="arrow_forward" className="mt-0.5 shrink-0 text-xl text-primary" />
    </a>
  );
}

/** Проверенный, но не применённый импорт: ждёт не нас, а человека. */
/**
 * Проверка прошла, ждём подтверждения. Или не ждём: файла под ней уже нет.
 *
 * Второе состояние появилось не из аккуратности. Задача стоит в
 * `awaiting_apply` месяцами, а файл под ней исчезает — том пересоздали, каталог
 * загрузок завели заново. Карточка при этом выглядела как вчерашняя, кнопка
 * была на месте, и отказ приходил ПОСЛЕ нажатия, по-английски: «file expired».
 * Обещать действие, которое не может получиться, хуже, чем не обещать ничего.
 *
 * Совет при этом разный, и общим он быть не может. Задача из ленты приехала по
 * ссылке: компания её не загружала, и «загрузите файл заново» отправило бы её
 * искать файл, которого у неё нет. Там нужна новая синхронизация.
 */
function WaitingCard({
  job,
  feed,
  onOpen,
  onSync,
  onUpload,
}: {
  job: ImportJob;
  /** Лента, из которой приехала задача. `null` — загружали файлом. */
  feed: FeedSource | null;
  onOpen: () => void;
  onSync: () => void;
  onUpload: () => void;
}) {
  // `undefined` у старого ответа означает «не знаем», и пугать этим нельзя.
  if (job.file_available === false) {
    return (
      <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4">
        <Icon name="warning" className="mt-0.5 shrink-0 text-2xl text-amber-600" />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-bold text-neutral-text">Файл не найден</p>
          <p className="mt-0.5 text-[13px] text-neutral-text-secondary">
            Проверка прошла {formatDate(job.finished_at || job.created_at)}, но сам
            файл у нас больше не хранится. Подтверждать нечего.{" "}
            {feed
              ? "Обновите источник: мы скачаем выгрузку заново и проверим её."
              : "Загрузите файл заново."}
          </p>
          <button
            type="button"
            onClick={feed ? onSync : onUpload}
            className="mt-2 inline-flex h-10 items-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white"
          >
            <Icon name={feed ? "sync" : "upload_file"} className="text-lg" />
            {feed ? "Обновить источник" : "Загрузить заново"}
          </button>
        </div>
      </div>
    );
  }

  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex w-full items-center gap-3 rounded-xl border border-sky-200 bg-sky-50 p-4 text-left"
    >
      <Icon name="pending" className="text-2xl text-primary" />
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-bold text-neutral-text">
          Файл проверен, ждёт вашего подтверждения
        </span>
        <span className="block truncate text-sm text-neutral-text-secondary">
          {job.source_filename || "Импорт каталога"}
        </span>
      </span>
      <Icon name="chevron_right" className="text-xl text-neutral-text-secondary" />
    </button>
  );
}

/**
 * Живая фаза вместо плашки статуса (NEC-541).
 *
 * Фазы выводятся из порядка, а не из отдельных событий, и это главное: разбор
 * фида Tilda в проде занимает 400 мс, то есть между двумя опросами. Считая
 * фазу пройденной по тому, что началась следующая, короткая фаза оставляет
 * видимый след — «прошла», а не «ничего не произошло».
 */
function RunningCard({
  job,
  feeds,
  onOpen,
}: {
  job: ImportJob;
  feeds: FeedSource[];
  onOpen: () => void;
}) {
  const steps = runSteps(job);
  return (
    <section className="rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 text-base font-bold">
          <span className="relative flex size-2.5">
            <span className="absolute inline-flex size-full animate-ping rounded-full bg-primary opacity-60" />
            <span className="relative inline-flex size-2.5 rounded-full bg-primary" />
          </span>
          Идёт сейчас
        </h2>
        <button
          type="button"
          onClick={onOpen}
          className="text-sm font-bold text-primary hover:underline"
        >
          Подробно
        </button>
      </div>

      <p className="mt-2 truncate text-sm text-neutral-text">
        {jobSourceName(job, feeds)}
      </p>

      <div className="mt-3 h-2 overflow-hidden rounded-full bg-gray-100">
        <div
          className="h-full rounded-full bg-primary transition-all duration-drift"
          style={{ width: `${job.progress}%` }}
        />
      </div>

      <ol className="mt-3 flex flex-wrap items-center gap-1.5">
        {steps.map((step) => (
          <li
            key={step.label}
            data-testid="run-step"
            // Состояние отдельным атрибутом: «шаг виден» и «шаг идёт сейчас»
            // без него неразличимы, а NEC-541 ровно про второе.
            data-state={step.state}
            className={`inline-flex h-7 items-center gap-1.5 rounded-full px-2.5 text-xs font-bold ${
              step.state === "done"
                ? "bg-emerald-50 text-emerald-700"
                : step.state === "now"
                  ? "bg-primary/10 text-primary"
                  : "bg-gray-100 text-gray-400"
            }`}
          >
            {/* Ветками, а не выражением в `name={…}`: генератор карты значков
                берёт оттуда все строки подряд и принял бы состояние «done» за
                имя значка. */}
            {step.state === "done" ? (
              <Icon name="check" className="text-sm" />
            ) : step.state === "now" ? (
              <Icon name="sync" className="text-sm" />
            ) : (
              <Icon name="more_horiz" className="text-sm" />
            )}
            {step.label}
          </li>
        ))}
      </ol>

      <p className="mt-2 text-xs text-neutral-text-secondary">{statusLine(job)}</p>
    </section>
  );
}

type StepState = "done" | "now" | "wait";

export function runSteps(job: ImportJob): { label: string; state: StepState }[] {
  const status = String(job.status ?? "").toLowerCase();
  const phase = String(job.phase ?? "").toLowerCase();
  const images = status === "downloading_images";
  const applying = phase === "apply" || images;

  const parsed = job.stats?.parsedRows;
  const at = (index: number): StepState => {
    const current = images ? 3 : applying ? 2 : status === "queued" ? 0 : 1;
    if (index < current) return "done";
    return index === current ? "now" : "wait";
  };

  return [
    { label: "Получили файл", state: at(0) },
    {
      label: parsed != null ? `Разобрали ${formatNumber(parsed)}` : "Разбираем",
      state: at(1),
    },
    { label: "Пишем в каталог", state: at(2) },
    { label: "Фотографии", state: at(3) },
  ];
}

/** Идущая задача источника, самая свежая. У ленты их бывает две: проверка и запись. */
function activeJobOf(feed: FeedSource, jobs: ImportJob[]): ImportJob | null {
  return (
    jobs
      .filter((job) => job.feed_source_id === feed.id && !isTerminal(job))
      .sort((a, b) => String(b.created_at ?? "").localeCompare(String(a.created_at ?? "")))[0] ??
    null
  );
}

/**
 * Что сейчас происходит с источником — словами.
 *
 * Раньше на месте этого было одно крутящееся «Синхронизация» от нажатия до
 * конца, и по нему нельзя было понять, идёт ли работа вообще: скачивание Tilda
 * или Transistor длится минуты, и всё это время карточка не менялась. Шаги
 * берутся из двух мест: до появления задачи — из статуса источника (очередь
 * планировщика, скачивание), после — из самой задачи.
 */
export function feedStage(feed: FeedSource, job: ImportJob | null): string | null {
  if (job) {
    const status = String(job.status ?? "").toLowerCase();
    if (status === "downloading_images") return photoStage(job.image_tasks);
    if (job.queue_position || status === "queued") return "Ждём очереди";
    if (String(job.phase ?? "").toLowerCase() === "apply") {
      if (String(job.step ?? "").toLowerCase() === "finalizing") return "Завершаем";
      return job.progress > 0 && job.progress < 100
        ? `Записываем товары · ${job.progress}%`
        : "Записываем товары";
    }
    return "Проверяем товары";
  }
  switch (feed.last_sync_status) {
    case "queued":
      return "Скоро начнём";
    case "downloading":
      return "Получаем товары";
    case "running":
      return "Обрабатываем товары";
    default:
      return null;
  }
}

function Sources({
  feeds,
  jobs,
  loaded,
  scope,
  onAdd,
  onSync,
  onIssues,
  onUpload,
  handlers,
}: {
  feeds: FeedSource[];
  jobs: ImportJob[];
  loaded: boolean;
  scope: ImportScope;
  onAdd: () => void;
  onSync: (feed: FeedSource) => void;
  onIssues: (feed: FeedSource) => void;
  onUpload: () => void;
  handlers: SourceHandlers;
}) {
  // Шторка действий одна на весь список, а не своя у каждой строки: закрытая
  // шторка не размонтируется (жест доводит её до края сам), и десять
  // источников означали бы десять невидимых оверлеев в разметке.
  const [actionsFor, setActionsFor] = useState<FeedSource | null>(null);

  return (
    <section>
      <h2 className="mb-2.5 flex items-center gap-2 text-base font-bold">
        Источники
        {loaded ? (
          <span className="font-normal text-neutral-text-secondary">· {feeds.length}</span>
        ) : null}
      </h2>

      <div className="overflow-hidden rounded-xl border border-neutral-border bg-white shadow-sm">
        {loaded && feeds.length === 0 ? (
          <div className="p-6 text-center">
            {/* Сюда попадает компания, которая грузила товары таблицей, а
                ссылки не заводила. Совсем пустой кабинет видит стартовый
                экран, не этот блок. */}
            <p className="text-sm text-neutral-text">
              Источников по ссылке пока нет.
            </p>
            <p className="mt-1 text-sm text-neutral-text-secondary">
              Товары загружались таблицей. Если у магазина есть выгрузка, добавьте
              ссылку: товары будут обновляться сами.
            </p>
            <div className="mt-4 flex justify-center">
              <button
                type="button"
                onClick={onAdd}
                className="inline-flex h-11 items-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white"
              >
                <Icon name="add" className="text-xl" />
                Добавить товары
              </button>
            </div>
          </div>
        ) : null}

        {feeds.map((feed) => (
          <SourceRow
            key={feed.id}
            feed={feed}
            job={activeJobOf(feed, jobs)}
            scope={scope}
            onSync={() => onSync(feed)}
            onMore={() => setActionsFor(feed)}
            onIssues={() => onIssues(feed)}
            handlers={handlers}
          />
        ))}

        {loaded && feeds.length > 0 ? (
          <div className="flex flex-wrap gap-2 border-t border-gray-100 p-3">
            <button
              type="button"
              onClick={onUpload}
              className="inline-flex h-10 items-center gap-2 rounded-lg border border-neutral-border px-3 text-sm font-bold text-neutral-text hover:bg-gray-50"
            >
              <Icon name="upload_file" className="text-lg" />
              Загрузить файлом
            </button>
            <span className="self-center text-[13px] text-neutral-text-secondary">
              Разово, без расписания.
            </span>
          </div>
        ) : null}
      </div>

      <SourceActionsSheet
        feed={actionsFor}
        scope={scope}
        handlers={handlers}
        onClose={() => setActionsFor(null)}
      />
    </section>
  );
}

/**
 * Действия над источником на телефоне.
 *
 * Открывается из «ещё» в строке: четыре квадратные кнопки рядом с названием на
 * 360px переносятся на вторую строку и стоят там без подписей, то есть человек
 * выбирает действие по картинке. Набор берётся из `buildSourceActions`, а не
 * собирается здесь заново.
 */
function SourceActionsSheet({
  feed,
  scope,
  handlers,
  onClose,
}: {
  feed: FeedSource | null;
  scope: ImportScope;
  handlers: SourceHandlers;
  onClose: () => void;
}) {
  // Пока шторка уезжает вниз, в пропе уже `null`, а на экране она ещё видна —
  // держим последний источник, иначе из-под пальца уезжала бы пустая рамка.
  const shown = useRef<FeedSource | null>(null);
  if (feed) shown.current = feed;
  const current = feed ?? shown.current;
  const actions = current ? buildSourceActions(current, scope, handlers) : [];

  return (
    <BottomSheet
      open={feed !== null}
      onClose={onClose}
      title={current ? feedTitle(current) : ""}
      subtitle={current ? feedImporterName(current.importer_slug) : undefined}
    >
      <ul className="-mx-1 flex flex-col">
        {actions.map((action) => (
          <li key={action.key}>
            <button
              type="button"
              onClick={() => {
                onClose();
                action.run();
              }}
              className={`flex min-h-[52px] w-full items-center gap-3 rounded-xl px-3 py-2 text-left text-[15px] font-semibold transition-colors active:bg-gray-100 ${
                action.danger ? "text-red-600" : "text-neutral-text"
              }`}
            >
              <Icon
                name={action.icon}
                className={`text-[22px] ${
                  action.danger ? "text-red-500" : "text-neutral-text-secondary"
                }`}
              />
              {action.label}
            </button>
          </li>
        ))}
      </ul>
    </BottomSheet>
  );
}

/**
 * Что пошло не так на последней синхронизации — словами, а не текстом воркера.
 *
 * `last_sync_error` собирается на сервере для лога: «Не удалось распарсить ни
 * одной строки: у всех 223 строк — цена — цена пуста», «parser yml accepts
 * .yml, .xml, received .json». Компания читала это как есть и без единого
 * следующего шага. Причина с кодом у нас уже есть — по ней и говорим.
 */
function SyncError({
  feed,
  onOpenIssues,
}: {
  feed: FeedSource;
  onOpenIssues: () => void;
}) {
  const top = feed.parse_reasons.slice().sort((a, b) => b.count - a.count)[0];
  if (!top) {
    return (
      <p className="mt-1 line-clamp-2 text-[13px] text-rose-700">
        {feed.last_sync_error}
      </p>
    );
  }

  return (
    <div className="mt-1 text-[13px] text-rose-700">
      <p>
        {formatNumber(top.count)}{" "}
        {pluralize(top.count, ["товар", "товара", "товаров"])} не загрузились:{" "}
        {codeLabel(top.code).toLowerCase()}.
      </p>
      {feed.last_job_id ? (
        <button
          type="button"
          onClick={onOpenIssues}
          className="mt-0.5 font-bold text-primary"
        >
          Посмотреть, какие
        </button>
      ) : null}
    </div>
  );
}

/**
 * Строка источника.
 *
 * Действий у неё три-четыре, а места в строке на телефоне нет: четыре
 * квадратные кнопки рядом с названием на 360px переносятся на вторую строку и
 * стоят там без подписей. Поэтому на телефоне видна одна «Синхронизировать» и
 * «ещё», а остальное уезжает в шторку. Набор для обоих способов один
 * (`buildSourceActions`): разойдясь, они дали бы на телефоне действие, которого
 * нет на компьютере.
 */
function SourceRow({
  feed,
  job,
  scope,
  onSync,
  onMore,
  onIssues,
  handlers,
}: {
  feed: FeedSource;
  job: ImportJob | null;
  scope: ImportScope;
  onSync: () => void;
  onMore: () => void;
  onIssues: () => void;
  handlers: SourceHandlers;
}) {
  const phone = usePhone();
  const syncing = isSyncing(feed);
  // Шаг показываем и тогда, когда источник уже отчитался: фото грузятся после
  // записи товаров, а источник к этому моменту уже «ok».
  const stage = feedStage(feed, job) ?? (syncing ? "Синхронизация" : null);
  const actions = buildSourceActions(feed, scope, handlers);

  return (
    <div className="flex flex-wrap items-center gap-3 border-b border-gray-100 p-4 last:border-b-0">
      <span className="flex size-10 shrink-0 items-center justify-center rounded-[10px] bg-primary/10 text-primary">
        <Icon name="link" className="text-[22px]" />
      </span>

      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-bold text-neutral-text">
          {feedTitle(feed)}
        </div>
        <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-neutral-text-secondary">
          <span>{feedImporterName(feed.importer_slug)}</span>
          <span aria-hidden>·</span>
          <span>{scheduleLabel(feed)}</span>
          {feed.delete_missing ? (
            <>
              <span aria-hidden>·</span>
              <span>Удаляем пропавшие из выгрузки</span>
            </>
          ) : null}
        </div>
        {feed.last_sync_error ? (
          <SyncError feed={feed} onOpenIssues={onIssues} />
        ) : null}
      </div>

      <div className="flex shrink-0 items-center gap-1.5">
        {stage ? (
          <span
            data-testid="feed-stage"
            className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-primary/10 px-3 text-[13px] font-bold text-primary"
          >
            <Icon name="sync" className="animate-spin text-base" />
            {stage}
          </span>
        ) : null}
        {syncing ? null : (
          <button
            type="button"
            onClick={onSync}
            title="Синхронизировать сейчас" aria-label="Синхронизировать сейчас"
            className="inline-flex size-9 items-center justify-center rounded-lg border border-neutral-border text-neutral-text hover:bg-gray-50 disabled:opacity-40"
          >
            <Icon name="sync" className="text-lg" />
          </button>
        )}
        {phone ? (
          <button
            type="button"
            onClick={onMore}
            title="Ещё" aria-label="Ещё"
            className="inline-flex size-9 items-center justify-center rounded-lg border border-neutral-border text-neutral-text"
          >
            <Icon name="more_horiz" className="text-lg" />
          </button>
        ) : (
          actions.map((action) => (
            <button
              key={action.key}
              type="button"
              onClick={action.run}
              title={action.label}
              className={`inline-flex size-9 items-center justify-center rounded-lg border border-neutral-border hover:bg-gray-50 ${
                action.danger ? "text-rose-700 hover:bg-rose-50" : "text-neutral-text"
              }`}
            >
              <Icon name={action.icon} className="text-lg" />
            </button>
          ))
        )}
      </div>
    </div>
  );
}

/**
 * История импортов.
 *
 * Тип источника и парсер стоят в строке (NEC-543): без них «Импорт 2 сентября»
 * не отличить от соседнего, а компания с несколькими источниками не понимает,
 * какой из них сработал.
 */
function History({
  jobs,
  feeds,
  onOpen,
}: {
  jobs: ImportJob[];
  feeds: FeedSource[];
  onOpen: (job: ImportJob) => void;
}) {
  const done = jobs.filter((job) => isTerminal(job)).slice(0, 8);
  if (done.length === 0) return null;

  return (
    <section>
      <h2 className="mb-2.5 text-base font-bold">Последние импорты</h2>
      <div className="overflow-hidden rounded-xl border border-neutral-border bg-white shadow-sm">
        {done.map((job) => (
          <button
            key={job.job_id}
            type="button"
            onClick={() => onOpen(job)}
            className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 border-b border-gray-100 p-3 text-left last:border-b-0 hover:bg-gray-50"
          >
            <Icon name={job.source_filename ? "description" : "link"} className="shrink-0 text-lg text-neutral-text-secondary" />
            <span className="min-w-0 flex-1 truncate text-sm text-neutral-text">
              {jobSourceName(job, feeds)}
            </span>
            <span className="shrink-0 text-[13px] text-neutral-text-secondary">
              {formatDate(job.finished_at)}
            </span>
            <span className="w-full pl-7 text-[13px] text-neutral-text-secondary sm:w-auto sm:pl-0">
              {resultLine(job)}
            </span>
          </button>
        ))}
      </div>
    </section>
  );
}

/**
 * Имя источника задачи: сначала лента, потом файл (NEC-543).
 *
 * Порядок важен и был обратным. У задачи, скачавшей фид по ссылке,
 * `source_filename` тоже заполнен — именем ВРЕМЕННОГО файла
 * (`getproductslist.json`, `drive-manifest.json`), и история показывала
 * компании служебные имена вместо её собственных источников.
 */
function jobSourceName(job: ImportJob, feeds: FeedSource[]): string {
  const feed = feeds.find(
    (item) =>
      (job.feed_source_id && item.id === job.feed_source_id) ||
      item.last_job_id === job.job_id,
  );
  if (feed) return feedTitle(feed);
  if (job.source_filename) return job.source_filename;
  return feedImporterName(job.importer_slug);
}

/**
 * Сколько товаров не доехало у источника на его последнем прогоне.
 *
 * Меряем `stats.errors` (серверный `error_count`): это строки, которые не
 * разобрались, ПЛЮС товары, которые каталог не принял. Именно столько товаров
 * человек не найдёт у себя на витрине.
 *
 * Возвращаемые значения различают три разных ответа, и путать их нельзя:
 *   0    — источник синхронизировался, всё доехало;
 *   null — синхронизация была, а результата мы не знаем (задача не в списке
 *          или у неё нет сводки);
 *   0 при `last_job_id === null` — источник ещё ни разу не запускался, и
 *          не доехать было нечему.
 */
function feedMissed(feed: FeedSource, jobs: ImportJob[]): number | null {
  if (!feed.last_job_id) return 0;
  const job = jobs.find((item) => item.job_id === feed.last_job_id);
  return job?.stats?.errors ?? null;
}

/**
 * Сколько товаров не загрузилось — по ВСЕМ источникам, а не по последнему.
 *
 * Считать по последней задаче нельзя: у компании с двумя источниками последним
 * синхронизировался тот, у которого всё в порядке, и экран рапортовал «все
 * товары на месте», пока во втором лежало пятнадцать непринятых товаров.
 *
 * Считать по `parse_reasons` источника тоже нельзя, и это отдельная ловушка:
 * пустой список означает не «ошибок нет», а «причины не сохранены» — задачи,
 * прошедшие до NEC-548, не несут их вовсе. Ноль вместо неизвестного здесь
 * ровно та ложь, от которой весь этот экран и написан.
 *
 * Хоть один источник с неизвестным результатом — и общее число неизвестно:
 * сумма без него занижает, а занижать «не загрузилось» нельзя.
 */
function missedTotal(feeds: FeedSource[], jobs: ImportJob[]): number | null {
  let total = 0;
  for (const feed of feeds) {
    const missed = feedMissed(feed, jobs);
    if (missed == null) return null;
    total += missed;
  }
  // Ручная загрузка считается ВСЕГДА, а не только когда источников нет. Прежде
  // первый же заведённый источник прятал её ошибки: компания загружала прайс
  // файлом, двадцать товаров не проходили, а плитка показывала ноль.
  const manual = lastManualJob(jobs);
  if (manual) {
    const missed = manual.stats?.errors;
    if (missed == null) return null;
    total += missed;
  }
  return feeds.length === 0 && !manual ? null : total;
}

/**
 * Сколько товаров последних прогонов ждут категории — по тем же задачам, что
 * и `missedTotal`.
 *
 * Отдельно от «не загрузилось», а не внутри: это не сбой, и жёлтая плитка с
 * ними врала бы в другую сторону. Но и «всё доехало» при них — неправда:
 * товары прочитаны, а на витрине их нет. Неизвестный результат здесь
 * пропускаем — число идёт только в подпись, и занизить её не страшно.
 */
function pendingTotal(feeds: FeedSource[], jobs: ImportJob[]): number {
  let total = 0;
  for (const feed of feeds) {
    if (!feed.last_job_id) continue;
    const job = jobs.find((item) => item.job_id === feed.last_job_id);
    total += job?.stats?.pendingCategory ?? 0;
  }
  total += lastManualJob(jobs)?.stats?.pendingCategory ?? 0;
  return total;
}

/** Последняя завершённая загрузка файлом: у неё нет источника. */
function lastManualJob(jobs: ImportJob[]): ImportJob | null {
  return jobs.find((job) => isTerminal(job) && !job.feed_source_id) ?? null;
}

/**
 * Подпись причины на плитке: человеческое название по коду.
 *
 * `reason` с сервера — формулировка ПАРСЕРА («цена — цена пуста»), и на самой
 * заметной плитке экрана она читалась как заикание. Код у причины есть, и
 * словарь названий один на кабинет, админку и отчёт.
 */
function reasonWording(reason: { code: string; reason: string } | null): string {
  if (!reason) return "разберём причину";
  const label = codeLabel(reason.code);
  return label === reason.code ? reason.reason : label;
}

/** Самая массовая причина по всем источникам: ей и подписана плитка. */
function topReason(feeds: FeedSource[], job: ImportJob | null) {
  const all = [
    ...feeds.flatMap((feed) => feed.parse_reasons),
    ...(job?.stats?.parseReasons ?? []),
  ];
  return all.slice().sort((a, b) => b.count - a.count)[0] ?? null;
}

/**
 * Задача, чей разбор откроет плитка: прогон самого проблемного источника.
 *
 * Открывать последнюю задачу нельзя по той же причине, по какой нельзя по ней
 * считать: у неё может не быть ни одной ошибки, и человек, нажавший на «5 не
 * загрузилось», увидел бы пустой отчёт.
 */
function worstRunJob(feeds: FeedSource[], jobs: ImportJob[]): ImportJob | null {
  const worst = feeds
    .map((feed) => ({ feed, missed: feedMissed(feed, jobs) ?? 0 }))
    .filter((item) => item.missed > 0)
    .sort((a, b) => b.missed - a.missed)[0];
  const worstJob = worst?.feed.last_job_id
    ? (jobs.find((job) => job.job_id === worst.feed.last_job_id) ?? null)
    : null;

  // Ручная загрузка участвует в счёте наравне с источниками, значит и открывать
  // разбор должна она, когда проблема у неё.
  const manual = lastManualJob(jobs);
  const manualMissed = manual?.stats?.errors ?? 0;
  if (manualMissed > (worst?.missed ?? 0)) return manual;
  return worstJob;
}

/**
 * Строка исхода в истории.
 *
 * Исход называется словами, а не только числами. Прогон, где не записалось
 * ничего, раньше подписывался «Каталог не менялся» — тем же самым, чем удачный
 * импорт без новых товаров. Это два разных факта, и компания по строке их не
 * различала.
 */
function resultLine(job: ImportJob): string {
  const stats = job.stats;
  const missed = stats?.errors ?? 0;
  const missedPart = missed
    ? `${formatNumber(missed)} ${pluralize(missed, ["не загрузился", "не загрузились", "не загрузились"])}`
    : "";

  if (isFailed(job)) {
    return missedPart ? `Импорт не прошёл: ${missedPart}` : "Импорт не прошёл";
  }
  if (isCancelled(job)) return "Импорт отменён";
  if (!stats) return statusLine(job);

  const parts: string[] = [];
  if (stats.created) parts.push(`${formatNumber(stats.created)} новых`);
  if (stats.updated) parts.push(`${formatNumber(stats.updated)} обновлено`);
  if (stats.deleted) parts.push(`${formatNumber(stats.deleted)} удалено`);
  // Без этого прогон, где все товары ждут полки, подписывался «Каталог не
  // менялся» — как будто в выгрузке ничего нового не было.
  if (stats.pendingCategory) {
    parts.push(
      `${formatNumber(stats.pendingCategory)} ${pluralize(stats.pendingCategory, ["товар ждёт", "товара ждут", "товаров ждут"])} категории`,
    );
  }
  if (missedPart) parts.push(missedPart);
  // Упавшие фото строки не портят, и без этой части история писала «2 новых»
  // над импортом, где ни одно фото не загрузилось.
  const photosFailed = Number(job.image_tasks?.failed ?? 0);
  if (photosFailed) {
    parts.push(
      `${formatNumber(photosFailed)} фото не ${pluralize(photosFailed, ["загрузилось", "загрузились", "загрузились"])}`,
    );
  }
  if (parts.length === 0) return "Каталог не менялся";
  return parts.join(", ");
}

/**
 * Два способа добавить товары, одними словами на стартовом экране и в шторке.
 *
 * Тексты лежат в одном месте намеренно: стартовый экран и шторка отвечают на
 * один вопрос, и две формулировки разошлись бы на первой же правке. Слова
 * честные: по ссылке мы читаем Tilda и YML, и это сказано до того, как человек
 * пошёл искать ссылку. Прежняя подпись «со своего сайта, по ссылке» обещала
 * прочитать любой сайт, и человек вставлял адрес каталога магазина.
 */
const ADD_WAYS = {
  link: {
    icon: "link",
    title: "По ссылке на выгрузку магазина",
    text: "Читаем каталог Tilda и YML-файл для Яндекс.Маркета. Товары будут обновляться сами.",
  },
  file: {
    icon: "upload_file",
    title: "Таблицей Excel по нашему шаблону",
    text: "Скачайте шаблон, заполните, загрузите. Подходит всем. Обновлять придётся вручную.",
  },
  other: "Не уверены, что у вас за формат? Вставьте ссылку: проба скажет, читаем мы её или нет.",
} as const;

/**
 * Стартовый экран: компания, у которой ещё ничего не было.
 *
 * Стоит на месте плиток и списка источников. Человек пришёл «загрузить
 * товары» и не знает ни слова «источник», ни разницы между ссылкой и файлом.
 * Поэтому один вопрос про результат и два ответа, а не пустой список с
 * кнопкой. Третья строка про «другой формат» ведёт в ту же форму ссылки:
 * проба ответит про формат до того, как что-то сохранится.
 */
function StartScreen({
  guideHref,
  onLink,
  onFile,
}: {
  guideHref: string | null;
  onLink: () => void;
  onFile: () => void;
}) {
  return (
    <section className="rounded-xl border border-neutral-border bg-white p-5 shadow-sm sm:p-6">
      <h2 className="text-lg font-bold text-neutral-text">Как загрузить товары?</h2>
      <p className="mt-1 text-sm text-neutral-text-secondary">
        Выберите, откуда мы их возьмём. Способ можно поменять в любой момент.
      </p>
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <AddChoice {...ADD_WAYS.link} onClick={onLink} />
        <AddChoice {...ADD_WAYS.file} onClick={onFile} />
      </div>
      <button
        type="button"
        onClick={onLink}
        className="mt-3 text-left text-[13px] text-neutral-text-secondary hover:text-neutral-text"
      >
        {ADD_WAYS.other}
      </button>
      {guideHref ? (
        <Link href={guideHref} className="mt-3 block text-sm font-bold text-primary">
          Подробная инструкция
        </Link>
      ) : null}
    </section>
  );
}

/**
 * С чего начать: ссылка или файл.
 *
 * Человек, который пришёл «загрузить товары», не знает, что такое источник, и
 * не знает, что ему нужно. Две кнопки на экране — «Добавить источник» вверху и
 * «Загрузить файлом» внизу — заставляли выбирать между словами, а не между
 * способами: он жал главную, попадал в форму со ссылкой и уходил искать, где
 * же файл. Теперь одна кнопка и один вопрос, заданный про результат.
 *
 * Порядок не случаен: ссылка сверху, потому что она работает каждый день, а
 * файл — раз в месяц.
 */
function AddSheet({
  open,
  guideHref,
  onClose,
  onLink,
  onFile,
}: {
  open: boolean;
  /** `null` в админке: инструкция — страница кабинета компании. */
  guideHref: string | null;
  onClose: () => void;
  onLink: () => void;
  onFile: () => void;
}) {
  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Добавить товары"
      subtitle="Ссылкой, чтобы обновлялись сами, или таблицей"
    >
      <div className="flex flex-col gap-3">
        <AddChoice {...ADD_WAYS.link} onClick={onLink} />
        <AddChoice {...ADD_WAYS.file} onClick={onFile} />
        <button
          type="button"
          onClick={onLink}
          className="text-left text-[13px] text-neutral-text-secondary hover:text-neutral-text"
        >
          {ADD_WAYS.other}
        </button>
        {guideHref ? (
          <Link href={guideHref} className="self-start text-sm font-bold text-primary">
            Подробная инструкция
          </Link>
        ) : null}
      </div>
    </BottomSheet>
  );
}

function AddChoice({
  icon,
  title,
  text,
  onClick,
}: {
  icon: IconName;
  title: string;
  text: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex items-start gap-3 rounded-xl border border-neutral-border bg-white p-4 text-left transition-colors hover:border-primary/40 hover:bg-primary/[0.03]"
    >
      <span className="flex size-10 shrink-0 items-center justify-center rounded-[10px] bg-primary/10 text-primary">
        <Icon name={icon} className="text-[22px]" />
      </span>
      <span className="min-w-0">
        <span className="block text-sm font-bold text-neutral-text">{title}</span>
        <span className="mt-0.5 block text-[13px] text-neutral-text-secondary">
          {text}
        </span>
      </span>
    </button>
  );
}

/**
 * Форматы, которые мастер файла вправе предложить.
 *
 * Сервер отдаёт все парсеры, выданные компании, в том числе те, что приезжают
 * только по ссылке: `apphome_commerceml` читает папку Google Диска, файлом его
 * не загрузить. Такой формат в мастере файла был карточкой «Свой формат», а
 * за ней стоял тупик «этот формат приезжает по ссылке». Выбор, который нельзя
 * довести до конца, хуже его отсутствия.
 */
function uploadableFormats(formats: ImportFormat[]): ImportFormat[] {
  const uploadable = formats.filter((format) => format.upload_extensions.length > 0);
  return uploadable.length ? uploadable : [OFFICIAL_FORMAT];
}

/**
 * Пауза после последней клавиши. Ссылку набирают и правят руками, и запрос на
 * каждый символ означал бы десяток запросов про один адрес.
 */
const DETECT_DELAY_MS = 600;

type UrlProbe = {
  /** Ответ про ту ссылку, что сейчас в поле. Про прежнюю — не считается. */
  verdict: ProbeVerdict | null;
  /** Улика с сервера, отдельной строкой. */
  detail: string | null;
  /** Формат узнан, товары ещё не считали. */
  known: boolean;
  /** Товары посчитаны. */
  counted: boolean;
  /** Идёт проверка по кнопке. */
  busy: boolean;
  /** Идёт тихий шаг «что это за формат». */
  detecting: boolean;
  /** Проверить по кнопке: формат, потом счёт товаров. */
  check: () => Promise<void>;
};

/**
 * Проба ссылки прямо в форме источника (NEC-545).
 *
 * Вопроса два, и первый экран задаёт сам. «Что это за формат» отвечается по
 * первым килобайтам файла, то есть быстро, и ждать ради него нажатия незачем:
 * ссылку вставили, через полсекунды под полем стоит «Узнали формат: каталог
 * Tilda». Человек видит, что мы прочитали его магазин, ещё ничего не нажав, а
 * незнакомый формат виден до сохранения, а не после первого прогона.
 *
 * «Сколько там товаров» остаётся на кнопке. Полный ответ качает фид целиком и
 * разбирает его: до полуминуты, а на фиде в полсотни мегабайт это ещё и
 * трафик, которого никто не просил.
 *
 * Автоматический шаг молчит о том, что ссылка не открылась. В поле может
 * лежать недописанный адрес, и «ссылка не открылась» посреди набора — новость
 * о нашей поспешности, которую человек прочитает как свою ошибку. Про
 * недоступность отвечает кнопка, когда её нажмут.
 *
 * Ответ пробы решает, какая кнопка стоит в подвале формы: пока формат не
 * узнан, сохранять нечего. Раньше «Добавить» была активна всегда, и адрес
 * страницы магазина, про который проба промолчала, становился источником,
 * который сутки падал и уезжал в заявку.
 */
function useUrlProbe(scope: ImportScope, url: string, enabled: boolean): UrlProbe {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [detecting, setDetecting] = useState(false);
  const [probe, setProbe] = useState<FeedProbe | null>(null);
  const running = useRef<AbortController | null>(null);
  /**
   * Идёт ли проверка по кнопке — в ref, а не только в state.
   *
   * Подсказка формата ставится по таймеру в момент ввода и срабатывает уже
   * после нажатия «Проверить ссылку». Она обрывала запущенную проверку своим
   * `abort()`, а та в `finally` не гасила `busy` (её же и отменили) — кнопка
   * оставалась крутиться навсегда, и второй шаг с числами не уходил вовсе.
   * Фоновая любезность не должна отменять то, что человек попросил сам.
   */
  const busyRef = useRef(false);

  const typed = url.trim();

  useEffect(() => () => running.current?.abort(), []);

  useEffect(() => {
    if (!enabled || busyRef.current || !looksLikeFeedUrl(typed)) return;
    const timer = setTimeout(() => {
      // Проверку могли нажать за эти 600 мс — тогда подсказка не нужна и,
      // главное, не должна обрывать чужой запрос.
      if (busyRef.current) return;
      void (async () => {
        running.current?.abort();
        const controller = new AbortController();
        running.current = controller;
        setDetecting(true);
        try {
          const answer = await probeFeedUrl(scope, typed, {
            formatOnly: true,
            signal: controller.signal,
          });
          if (!controller.signal.aborted && tellsFormat(answer)) setProbe(answer);
        } catch {
          // Шаг, которого никто не просил, тостами не сорит.
        } finally {
          if (!controller.signal.aborted) setDetecting(false);
        }
      })();
    }, DETECT_DELAY_MS);
    return () => clearTimeout(timer);
    // Зависимость — адрес ручки, а не сам `scope`: объект приезжает пропом с
    // сервера, и пересозданный на перерисовке он гонял бы пробу заново.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scope.probeEndpoint, typed, enabled]);

  // Ответ мог прийти про ссылку, которую с тех пор поправили ещё раз.
  const answered = probe && probe.url === typed ? probe : null;
  const known = answered !== null && !answered.reason;
  const counted = known && answered.stage === "full";

  const check = async () => {
    if (!typed) return;
    running.current?.abort();
    const controller = new AbortController();
    running.current = controller;
    busyRef.current = true;
    setBusy(true);
    try {
      // Формат мог узнаться сам, пока ссылку вставляли: второй раз тот же
      // вопрос не задаём.
      if (!known) {
        const format = await probeFeedUrl(scope, typed, {
          formatOnly: true,
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        setProbe(format);
        if (format.reason) return;
      }
      const full = await probeFeedUrl(scope, typed, { signal: controller.signal });
      if (!controller.signal.aborted) setProbe(full);
    } catch (error) {
      if (!controller.signal.aborted) {
        toast(error instanceof Error ? error.message : "Не удалось проверить.", "error");
      }
    } finally {
      // Не `if (!aborted)`: отменённая проверка тоже кончилась, и кнопка
      // обязана перестать крутиться. Молчим только когда место занял кто-то
      // новее — он выключит её сам.
      if (running.current === controller) {
        busyRef.current = false;
        setBusy(false);
      }
    }
  };

  return {
    verdict: answered ? probeVerdict(answered, { counting: busy }) : null,
    detail: answered ? probeDetail(answered) : null,
    known,
    counted,
    busy,
    detecting,
    check,
  };
}

/** Строка под полем: что мы узнали про ссылку. */
function ProbeLine({ probe }: { probe: UrlProbe }) {
  const { verdict, detail, detecting, busy, known, counted, check } = probe;
  if (!verdict) {
    return detecting ? (
      <span className="text-xs text-neutral-text-secondary">Смотрим, что по ссылке…</span>
    ) : null;
  }
  const line = [`${verdict.title}.`, verdict.text, detail].filter(Boolean).join(" ");
  return (
    <span className="flex flex-col gap-1">
      <span
        className={`text-xs ${
          verdict.tone === "ok"
            ? "text-emerald-700"
            : verdict.tone === "warn"
              ? "text-amber-700"
              : "text-rose-700"
        }`}
      >
        {line}
      </span>
      {/* Счёт товаров по желанию: формат уже узнан, сохранить можно и так. */}
      {known && !counted && !busy ? (
        <button
          type="button"
          onClick={() => void check()}
          className="self-start text-xs font-bold text-primary"
        >
          Посчитать товары
        </button>
      ) : null}
    </span>
  );
}

/** Готовые интервалы. Не единственно возможные: свой добавляется пунктом. */
const INTERVAL_OPTIONS = [
  { hours: 6, label: "Каждые 6 часов" },
  { hours: 12, label: "Каждые 12 часов" },
  { hours: 24, label: "Раз в сутки" },
  { hours: 72, label: "Раз в трое суток" },
] as const;

/**
 * Форма источника — шторка снизу на телефоне, диалог выше 768px.
 *
 * Одна на заведение и на правку. Формат определяет сервер по самой ссылке,
 * и форма не заставляет его выбирать. Но какие ссылки мы читаем, сказано над
 * полем: без этого человек вставлял адрес каталога магазина и ждал, что
 * товары «подтянутся сами».
 *
 * Кнопка в подвале одна, и её роль решает проба. Пока формат не узнан, это
 * «Проверить ссылку»; узнали и читаем — «Добавить». Ссылка, по которой мы
 * выгрузку не читаем, источником не становится: сохранить её значило бы
 * завести молчащий источник и оставить компанию ждать неизвестно чего.
 *
 * Расписание и удаление пропавших появляются после удачной пробы. Новичок
 * получал галочку «удалять пропавшие» первым же экраном, и ссылка на одну
 * категорию с этой галочкой стирала остальной каталог. Теперь галочка
 * включена по умолчанию только у первого источника: у второго каталог уже
 * приезжает откуда-то ещё, и удалять «пропавшие» из частичной выгрузки значит
 * удалять чужое.
 *
 * Своей рамки не заводит: `BottomSheet` уже держит и жест, и оба состояния.
 */
function FeedSheet({
  scope,
  feed,
  otherFeeds,
  onClose,
  onSaved,
}: {
  scope: ImportScope;
  /** `null` — заводим новый источник. */
  feed: FeedSource | null;
  /** Сколько у компании ДРУГИХ источников: от этого зависит галочка удаления. */
  otherFeeds: number;
  onClose: () => void;
  onSaved: () => void | Promise<void>;
}) {
  const toast = useToast();
  const [url, setUrl] = useState(feed?.raw_url || feed?.url || "");
  const [title, setTitle] = useState(feed?.title || "");
  const [hours, setHours] = useState(feed?.interval_hours ?? 24);
  const [enabled, setEnabled] = useState(feed?.enabled ?? true);
  const [deleteMissing, setDeleteMissing] = useState(
    feed?.delete_missing ?? otherFeeds === 0,
  );
  const [saving, setSaving] = useState(false);

  // Ссылку шлём, только если её ПРАВДА поменяли. Сервер на каждый присланный
  // url заново определяет парсер по автодетекту и переписывает raw_url: правка
  // одного лишь интервала возвращала бы источник, которому парсер поставили
  // руками, к угаданному.
  const changed = !feed || url.trim() !== (feed.raw_url || feed.url);
  const probe = useUrlProbe(scope, url, changed);
  const typed = url.trim();

  // Что делает кнопка в подвале. У работающего источника с прежней ссылкой
  // ответ уже есть, он в последнем прогоне, и проверять заново нечего.
  const exit = changed ? (probe.verdict?.exit ?? null) : "save";
  const needsCheck = exit === null || exit === "fix";
  const showSettings = !needsCheck;

  const submit = async () => {
    if (!typed) {
      toast("Вставьте ссылку на выгрузку.", "error");
      return;
    }
    setSaving(true);
    try {
      const draft = {
        ...(changed ? { url: typed } : {}),
        title: title.trim() || null,
        interval_hours: hours,
        enabled,
        delete_missing: deleteMissing,
      };
      if (feed) {
        await updateFeed(feed.id, draft);
        toast("Источник сохранён");
      } else {
        await createFeed(scope, { ...draft, url: typed });
        // Первый синк сервер ставит сам, и сказать об этом надо сразу: иначе
        // человек ищет, где нажать «загрузить».
        toast("Источник добавлен. Начинаем загрузку товаров");
      }
      await onSaved();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Не удалось сохранить.", "error");
    } finally {
      setSaving(false);
    }
  };

  const buttonLabel = needsCheck
    ? probe.busy
      ? probe.known
        ? "Считаем…"
        : "Смотрим, что по ссылке…"
      : "Проверить ссылку"
    : feed
      ? "Сохранить"
      : "Добавить";

  return (
    <BottomSheet
      open
      onClose={onClose}
      title={feed ? "Настройки источника" : "Товары по ссылке"}
      subtitle="Мы будем ходить по этой ссылке сами и обновлять товары"
      footer={
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => void (needsCheck ? probe.check() : submit())}
            disabled={saving || probe.busy || (needsCheck && !typed)}
            className="h-12 flex-1 rounded-lg bg-primary text-sm font-bold text-white disabled:opacity-40"
          >
            {buttonLabel}
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-4">
        {changed ? (
          <div className="rounded-lg bg-slate-50 px-3 py-2.5 text-[13px] text-neutral-text">
            <p>
              Подходит ссылка на выгрузку: <b>каталог Tilda</b> или{" "}
              <b>YML-файл для Яндекс.Маркета</b>. Адрес обычной страницы сайта не
              подойдёт.
            </p>
            {scope.guideHref ? (
              <Link
                href={`${scope.guideHref}#link`}
                className="mt-1 inline-block font-bold text-primary"
              >
                Где взять ссылку
              </Link>
            ) : null}
          </div>
        ) : null}

        <label className="flex flex-col gap-1 text-sm">
          <span className="text-xs font-bold uppercase tracking-wider text-neutral-text-secondary">
            Ссылка на выгрузку
          </span>
          <input
            value={url}
            onChange={(event) => setUrl(event.target.value)}
            inputMode="url"
            placeholder="https://…"
            className="h-11 rounded-lg border border-neutral-border bg-white px-3 text-sm"
          />
          {/* Ответ пробы стоит под НОВОЙ и под изменённой ссылкой. У
              работающего источника ответ уже есть, он в его последнем прогоне. */}
          {changed ? <ProbeLine probe={probe} /> : null}
          <span className="text-xs text-neutral-text-secondary">
            Один магазин, один источник. Несколько ссылок на один и тот же каталог
            начинают удалять товары друг друга.
          </span>
        </label>

        {showSettings ? (
          <>
            <label className="flex flex-col gap-1 text-sm">
              <span className="text-xs font-bold uppercase tracking-wider text-neutral-text-secondary">
                Название
              </span>
              <input
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                maxLength={120}
                placeholder="Например: весь магазин"
                className="h-11 rounded-lg border border-neutral-border bg-white px-3 text-sm"
              />
            </label>

            <label className="flex flex-col gap-1 text-sm">
              <span className="text-xs font-bold uppercase tracking-wider text-neutral-text-secondary">
                Как часто проверять
              </span>
              <select
                value={enabled ? String(hours) : "manual"}
                onChange={(event) => {
                  if (event.target.value === "manual") {
                    setEnabled(false);
                    return;
                  }
                  setEnabled(true);
                  setHours(Number(event.target.value));
                }}
                className="h-11 rounded-lg border border-neutral-border bg-white px-3 text-sm"
              >
                {/* Интервал источника может не совпасть ни с одним пунктом: его
                    ставят и через API, и через админку. Пункт со своим значением
                    добавляется сюда же, иначе select показывал бы «6 часов» при
                    48 в состоянии и молча сохранял 48. */}
                {INTERVAL_OPTIONS.some((option) => option.hours === hours) ? null : (
                  <option value={String(hours)}>{`Каждые ${hours} ч.`}</option>
                )}
                {INTERVAL_OPTIONS.map((option) => (
                  <option key={option.hours} value={String(option.hours)}>
                    {option.label}
                  </option>
                ))}
                <option value="manual">Только по кнопке</option>
              </select>
            </label>

            <label className="flex items-start gap-2.5 text-sm">
              <input
                type="checkbox"
                checked={deleteMissing}
                onChange={(event) => setDeleteMissing(event.target.checked)}
                className="mt-0.5 size-4 shrink-0 accent-primary"
              />
              <span>
                <span className="font-bold">Удалять товары, пропавшие из выгрузки</span>
                <span className="mt-0.5 block text-[13px] text-neutral-text-secondary">
                  {otherFeeds > 0 && !feed
                    ? "У вас уже есть источник, поэтому выключено. Включайте, только если по этой ссылке лежит весь каталог: иначе товары из других источников исчезнут с витрины."
                    : "Оставьте включённым, если по этой ссылке лежит весь ваш каталог. Если только часть, выключите: остальные товары исчезнут с витрины."}
                </span>
              </span>
            </label>
          </>
        ) : null}
      </div>
    </BottomSheet>
  );
}
