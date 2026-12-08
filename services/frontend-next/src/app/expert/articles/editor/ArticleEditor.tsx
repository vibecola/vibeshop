/* eslint-disable @next/next/no-img-element */
"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { ArticleBlocks, blocksShowPhoto } from "@/components/articles/ArticleBlocks";
import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  BLOCK_META,
  IMAGE_TYPES,
  articleFingerprint,
  createArticle,
  deleteArticle,
  fetchArticle,
  hasContent,
  parseBlocks,
  plural,
  readingMinutes,
  saveArticle,
  toContent,
  uploadArticleImage,
  type ArticleBlock,
  type BlockType,
} from "@/lib/articles";
import { plainText } from "@/lib/article-html";
import { articleEditHref, type ArticlesScope } from "@/lib/articles-scope";
import { articlePath } from "@/lib/public-url";

import {
  blankParagraph,
  duplicate,
  isEmptyParagraph,
  isTextBlock,
  storedBlocks,
  turnInto,
} from "./blockCatalog";
import { BlockFormSheet } from "./BlockFormSheet";
import { BlockMenu, TurnIntoGrid } from "./BlockMenu";
import { BlockPickerSheet } from "./BlockPickerSheet";
import { EditableBlock, isEmptyBlock } from "./EditableBlock";
import { EditorRail } from "./EditorRail";
import { InlineToolbar } from "./InlineToolbar";
import { PickerSheet } from "./PickerSheet";
import { PublishSheet } from "./PublishSheet";
import { focusAt, focusEnd, focusStart, RichRevision } from "./RichText";
import { SlashMenu } from "./SlashMenu";
import { PageColumn } from "@/components/cabinet/PageColumn";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";

/**
 * Редактор статьи.
 *
 * Экран — одна страница, а не форма из карточек «Заголовок», «Обложка»,
 * «Содержание». Обложка, заголовок и описание стоят в том порядке и том виде,
 * в каком их увидит читатель, потому что это и есть начало статьи; подписи над
 * полями сообщали бы очевидное, занимая на телефоне треть первого экрана.
 *
 * Черновик сохраняется сам. Кнопки «Сохранить» здесь нет намеренно: она
 * означала бы, что набранное можно потерять, а на телефоне уйти со страницы
 * можно жестом, не нажимая ничего. В шапке вместо неё стоит отметка о времени
 * последнего сохранения — единственное, что о сохранении нужно знать.
 *
 * Статья на сервере заводится не при открытии, а при первой правке: пустой
 * черновик, созданный «на всякий случай», всё равно попал бы в список, и
 * человек увидел бы там статью, которую не писал. Исключение — загрузка
 * фотографии: снимки регистрируются за статьёй, и без её номера их некуда
 * класть (`ensureArticle`).
 *
 * Нижняя панель кабинета на этом экране не нужна и её здесь нет: `ExpertShell`
 * её пока не показывает вовсе. Когда она появится, редактор обязан остаться
 * без неё — 56 точек внизу стоят ровно там, куда попадает палец при наборе.
 */

type Props = {
  /** Чьи ручки, чей ключ поиска и куда ведут ссылки. */
  scope: ArticlesScope;
  /** `null` — новая статья: черновик появится на сервере при первой правке. */
  initialId: number | null;
  /**
   * Автор статьи, каким он известен при открытии.
   *
   * У специалиста это имя из профиля, и поменять его отсюда нельзя: оно только
   * подписывает карточку предпросмотра. У статьи редакции автор — своё поле
   * (`ArticlesScope.authorField`), и здесь приезжает его начальное значение:
   * у новой статьи пустое, у открытой оно придёт с сервера.
   */
  authorName: string;
};

/** Через сколько после последнего нажатия уходит сохранение. */
const AUTOSAVE_DELAY = 1500;

type SaveState = "idle" | "saving" | "saved" | "error";

type FocusRequest = { id: string; at: "start" | "end" };

/**
 * Каретка в уже стоящий блок: в его первое поле с форматированием (начало)
 * или в последнее (конец). Через кадр — блок мог только что переставиться.
 */
function focusBlock(id: string, at: "start" | "end") {
  requestAnimationFrame(() => {
    const fields = document.querySelectorAll<HTMLElement>(`[data-block-id="${id}"] [data-rich]`);
    const node = at === "start" ? fields[0] : fields[fields.length - 1];
    if (node) (at === "start" ? focusStart : focusEnd)(node);
  });
}

function indexIn(blocks: ArticleBlock[], blockId: string): number {
  return blocks.findIndex((block) => block.id === blockId);
}

/** Есть ли у экрана поле слева под ручку блока — тот же порог, что `md:`. */
function useDesktop(): boolean {
  const [desktop, setDesktop] = useState(false);
  useEffect(() => {
    const query = window.matchMedia("(min-width: 768px)");
    const sync = () => setDesktop(query.matches);
    sync();
    query.addEventListener("change", sync);
    return () => query.removeEventListener("change", sync);
  }, []);
  return desktop;
}

export function ArticleEditor({ scope, initialId, authorName }: Props) {
  const router = useRouter();
  const showToast = useToast();
  const confirm = useConfirm();

  const [articleId, setArticleId] = useState<number | null>(initialId);
  const [loading, setLoading] = useState(initialId !== null);
  const [loadError, setLoadError] = useState("");

  const [author, setAuthor] = useState(authorName);
  /**
   * Поле «Автор» у этой статьи, а не у раздела.
   *
   * Админ правит и статьи специалистов, и у них имени автора нет: подписывает
   * их профиль. Новая статья админки всегда статья Благоустрой; открытая
   * решает по `created_by_admin`, пока она грузится, поля нет.
   */
  const [authorField, setAuthorField] = useState(
    initialId === null ? scope.authorField : null,
  );
  const [title, setTitle] = useState("");
  const [excerpt, setExcerpt] = useState("");
  const [coverImageId, setCoverImageId] = useState<number | null>(null);
  const [coverUrl, setCoverUrl] = useState<string | null>(null);
  const [coverBusy, setCoverBusy] = useState(false);
  const [isPublished, setIsPublished] = useState(false);
  // У новой статьи сразу есть строка для текста: в статью пишут, а не
  // выбирают «Абзац». На сервер пустая строка в конце не уезжает
  // (`storedBlocks`), поэтому и черновика она не заводит.
  const [blocks, setBlocks] = useState<ArticleBlock[]>(() =>
    initialId === null ? [blankParagraph()] : [],
  );

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [autoFocus, setAutoFocus] = useState<FocusRequest | null>(null);
  /** Меню «/»: под каким абзацем и что набрано после косой черты. */
  const [slash, setSlash] = useState<{ blockId: string; query: string } | null>(null);
  /** Абзац, в котором меню «/» закрыли Esc-ом: пока «/» на месте, не открывать снова. */
  const [slashDismissed, setSlashDismissed] = useState<string | null>(null);
  /** Меню блока у ручки (компьютер). */
  const [menuId, setMenuId] = useState<string | null>(null);
  /** Нижняя панель телефона показывает действия с блоком, а не набор. */
  const [actionMode, setActionMode] = useState(false);
  const [turnOpen, setTurnOpen] = useState(false);
  const [dropIndex, setDropIndex] = useState<number | null>(null);
  const dragId = useRef<string | null>(null);
  const blocksBox = useRef<HTMLDivElement>(null);
  const desktop = useDesktop();
  /**
   * Выделение нескольких блоков — по порядку статьи. Отдельно от `selectedId`:
   * тот — где каретка и чьи действия в панели, это — что удалить или
   * превратить разом.
   */
  const [picked, setPicked] = useState<string[]>([]);
  const pickedRef = useRef(picked);
  pickedRef.current = picked;
  /** От какого блока тянется выделение и где его другой конец (Shift+↑/↓). */
  const pickAnchor = useRef<string | null>(null);
  const pickHead = useRef<string | null>(null);
  /** Мышь тянет выделение через блоки: текст в это время не выделяется. */
  const [sweeping, setSweeping] = useState(false);
  /**
   * История для Ctrl+Z — снимки списка блоков до каждой правки.
   *
   * Родная отмена браузера знает только текст внутри одного поля: удалённый,
   * переставленный или вставленный блок она не вернёт, а после разреза абзаца
   * Enter-ом отменяет набор в половинке, не сам разрез. Поэтому Ctrl+Z в
   * статье отменяет по этим снимкам — и правки блоков, и набор. Набор
   * склеивается в один шаг, пока между нажатиями меньше секунды и пишут в
   * одном блоке: иначе отмена шла бы по букве.
   */
  const past = useRef<ArticleBlock[][]>([]);
  const future = useRef<ArticleBlock[][]>([]);
  const lastTyping = useRef<{ id: string; at: number } | null>(null);
  /** Номер отмены — поля с текстом перечитывают себя (`RichRevision`). */
  const [revision, setRevision] = useState(0);
  /** Строка с «/», которую поставил «+»: если меню закрыли, её не было. */
  const plusLine = useRef<string | null>(null);

  const [addOpen, setAddOpen] = useState(false);
  const [formBlockId, setFormBlockId] = useState<string | null>(null);
  const [pickBlockId, setPickBlockId] = useState<string | null>(null);
  const [publishOpen, setPublishOpen] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [publishBusy, setPublishBusy] = useState(false);

  const [saveState, setSaveState] = useState<SaveState>("idle");
  const [savedAt, setSavedAt] = useState<number | null>(null);
  const [savedAgo, setSavedAgo] = useState("");

  /**
   * Отпечаток того, что лежит на сервере (`articleFingerprint`).
   *
   * С ним сравнивается экран, и только разница считается несохранённой
   * правкой. У новой статьи это отпечаток пустого черновика, у открытой его
   * ставит загрузка, дальше — каждое удачное сохранение.
   */
  const [savedPrint, setSavedPrint] = useState(() =>
    articleFingerprint({
      title: "",
      excerpt: "",
      coverImageId: null,
      author: authorName,
      blocks: [],
    }),
  );

  const coverInput = useRef<HTMLInputElement>(null);
  const excerptRef = useRef<HTMLTextAreaElement>(null);
  const authorRef = useRef<HTMLInputElement>(null);

  /**
   * Имя автора требуется и не введено.
   *
   * Пока это так, на сервер не уходит ничего: `ArticleAdminCreate` требует
   * `author_name` непустым и ответил бы 422 на само создание черновика, а
   * `_check_publishable` добавил бы «имя автора» в список недостающего при
   * публикации. Набранное при этом не теряется, оно остаётся на экране и
   * доливается первым же сохранением после того, как имя появится.
   */
  const authorMissing = authorField !== null && author.trim() === "";

  // ── Загрузка ──────────────────────────────────────────────────────────────

  useEffect(() => {
    if (initialId === null) return;
    let alive = true;
    (async () => {
      try {
        const article = await fetchArticle(scope, initialId);
        if (!alive) return;
        // Имя автора у статьи редакции своё, и с сервера оно приезжает вместе
        // со статьёй. Там, где поля нет, значение пропа трогать нельзя: у
        // специалиста сервер отдаёт здесь `null`, и подпись предпросмотра
        // осталась бы пустой. Поле есть только у статьи Благоустрой: статью
        // специалиста, открытую из админки, подписывает его профиль.
        const ownAuthor = article.created_by_admin === true ? scope.authorField : null;
        const loadedAuthor = ownAuthor ? (article.author_name ?? "") : authorName;
        const loadedBlocks = parseBlocks(article.content);
        setAuthorField(ownAuthor);
        if (ownAuthor) setAuthor(loadedAuthor);
        setTitle(article.title);
        setExcerpt(article.excerpt);
        setCoverImageId(article.cover_image_id);
        setCoverUrl(article.cover_url);
        setIsPublished(article.is_published);
        setBlocks(loadedBlocks.length ? loadedBlocks : [blankParagraph()]);
        // Отпечаток берётся от разобранного документа, а не от строки ответа:
        // `parseBlocks` добирает недостающие поля старых статей значениями по
        // умолчанию, и сравнение с сырым ответом объявило бы правкой сам
        // разбор — у каждой статьи, написанной прежним редактором.
        setSavedPrint(
          articleFingerprint({
            title: article.title,
            excerpt: article.excerpt,
            coverImageId: article.cover_image_id,
            author: loadedAuthor,
            blocks: storedBlocks(loadedBlocks),
          }),
        );
        setLoading(false);
      } catch (error) {
        if (!alive) return;
        setLoadError((error as Error).message);
        setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, [initialId, scope, authorName]);

  // ── Сохранение ────────────────────────────────────────────────────────────

  /**
   * Свежее состояние для сохранения. Через ref, а не через зависимости
   * эффекта: иначе таймер автосохранения пересоздавался бы на каждый
   * набранный символ и не срабатывал бы никогда.
   */
  const snapshot = useRef({ title, excerpt, coverImageId, blocks, author });
  snapshot.current = { title, excerpt, coverImageId, blocks, author };

  /**
   * Несохранённая правка — это разница с сохранённым, а не память о нажатиях.
   *
   * Флага «трогали» здесь было мало, и врал он в сторону лишнего вопроса:
   * `RichText` сообщает о правке и на `blur`, то есть заход в абзац и уход из
   * него уже поднимали флаг; отменённая обратно правка его не опускала;
   * `moveBlock` у края списка поднимал его, не переставив ничего. Браузер после
   * любого из этого спрашивал, сохранять ли изменения, которых нет.
   *
   * Отпечаток считается на каждый кадр: это тот же `JSON.stringify`, что уже
   * уходит на сервер при сохранении. Через `ref` — таймер, `beforeunload` и
   * выход читают его из замыканий, созданных раньше текущего кадра.
   */
  const dirty = useRef(false);
  dirty.current =
    articleFingerprint({ ...snapshot.current, blocks: storedBlocks(blocks) }) !== savedPrint;

  const inFlight = useRef(false);
  const idPromise = useRef<Promise<number> | null>(null);

  /**
   * Номер статьи, создав её при необходимости.
   *
   * Обещание запоминается: загрузка двух фотографий подряд и автосохранение
   * могут дёрнуть это одновременно, и без общего обещания на сервере завелись
   * бы две статьи, из которых одна осталась бы навсегда пустой.
   */
  const ensureArticle = useCallback(async (): Promise<number> => {
    if (articleId !== null) return articleId;
    // Ручка редакции требует имя автора уже на создании, и без него черновика
    // не будет вовсе. Отказ здесь честнее 422 из глубины: тот же текст
    // показывает и подпись под полем.
    if (authorField && !snapshot.current.author.trim()) {
      throw new Error(authorField.missing);
    }
    if (!idPromise.current) {
      const seed = authorField
        ? { author_name: snapshot.current.author.trim() }
        : {};
      idPromise.current = createArticle(scope, seed).then((article) => {
        setArticleId(article.id);
        // Адрес меняем без перехода роутера: перерисовка редактора посреди
        // набора обнулила бы каретку и открытые шторки.
        window.history.replaceState(null, "", articleEditHref(scope, article.id));
        return article.id;
      });
    }
    return idPromise.current;
  }, [articleId, authorField, scope]);

  const persist = useCallback(async () => {
    if (inFlight.current) return;
    // Автосохранение молча ждёт имени автора и не трогает каретку: иначе
    // каждые AUTOSAVE_DELAY фокус прыгал бы из текста в поле автора прямо
    // посреди набора. Правка при этом остаётся неотправленной (`dirty`), и
    // уедет она первым же тиком после того, как имя появится.
    if (authorField && !snapshot.current.author.trim()) return;
    inFlight.current = true;
    setSaveState("saving");
    try {
      const id = await ensureArticle();
      const state = { ...snapshot.current, blocks: storedBlocks(snapshot.current.blocks) };
      await saveArticle(scope, id, {
        title: state.title,
        excerpt: state.excerpt,
        content: toContent(state.blocks),
        cover_image_id: state.coverImageId,
        // У статьи специалиста имени автора нет, и слать его нельзя: сервер
        // записал бы подпись поверх профиля.
        ...(authorField ? { author_name: state.author.trim() } : {}),
      });
      // Сохранённым объявляется ровно отправленное. Набранное за время
      // запроса в отпечаток не попадает и уедет следующим тиком.
      setSavedPrint(articleFingerprint(state));
      setSaveState("saved");
      setSavedAt(Date.now());
    } catch (error) {
      setSaveState("error");
      // Правка не потеряна: она осталась на экране, а отпечаток сервера не
      // сдвинулся — значит сохранение повторится само следующим тиком.
      showToast((error as Error).message, "error");
    } finally {
      inFlight.current = false;
    }
  }, [authorField, ensureArticle, scope, showToast]);

  useEffect(() => {
    if (loading) return;
    const timer = setInterval(() => {
      if (dirty.current && !inFlight.current) void persist();
    }, AUTOSAVE_DELAY);
    return () => clearInterval(timer);
  }, [loading, persist]);

  // Уход с несохранённой правкой спрашивает общая защита кабинета: своя
  // шторка на ссылки и «Назад», окно браузера только на закрытие вкладки.
  // Правка у статьи живёт до следующего тика автосохранения, поэтому
  // сторож взведён ровно на эти секунды.
  useUnsavedGuard(dirty.current);

  // А на закрытие вкладки сохранение отправляется сразу, пока браузер
  // спрашивает: без этого последняя секунда набора терялась бы.
  useEffect(() => {
    function onBeforeUnload() {
      if (dirty.current) void persist();
    }
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [persist]);

  // «Сохранено 2 мин назад» — пересчитывается раз в полминуты, а не каждый
  // кадр: точность до секунды здесь никому не нужна.
  useEffect(() => {
    function sync() {
      if (savedAt === null) {
        setSavedAgo("");
        return;
      }
      const minutes = Math.floor((Date.now() - savedAt) / 60000);
      setSavedAgo(minutes < 1 ? "только что" : `${minutes} мин назад`);
    }
    sync();
    const timer = setInterval(sync, 30000);
    return () => clearInterval(timer);
  }, [savedAt]);

  // ── Правки ────────────────────────────────────────────────────────────────

  /** Запомнить статью до правки, которую сейчас сделают. */
  const remember = useCallback(() => {
    const current = snapshot.current.blocks;
    if (past.current[past.current.length - 1] !== current) {
      past.current.push(current);
      if (past.current.length > 200) past.current.shift();
    }
    future.current = [];
    lastTyping.current = null;
  }, []);

  const patchBlock = useCallback(
    (blockId: string, data: ArticleBlock["data"]) => {
      const before = snapshot.current.blocks.find((block) => block.id === blockId);
      // Поле сообщает о себе и на `blur`, ничего не поменяв: такой «правки»
      // нет ни в истории, ни в состоянии.
      if (before && JSON.stringify(before.data) === JSON.stringify(data)) return;
      const now = Date.now();
      const typing = lastTyping.current;
      if (!typing || typing.id !== blockId || now - typing.at > 1000) remember();
      lastTyping.current = { id: blockId, at: now };
      setBlocks((prev) =>
        prev.map((block) =>
          block.id === blockId ? ({ ...block, data } as ArticleBlock) : block,
        ),
      );
    },
    [remember],
  );

  const undo = useCallback((redo: boolean) => {
    const from = redo ? future : past;
    const to = redo ? past : future;
    const target = from.current.pop();
    if (!target) return;
    to.current.push(snapshot.current.blocks);
    lastTyping.current = null;
    setBlocks(target);
    setRevision((n) => n + 1);
    setPicked([]);
    setSlash(null);
    setMenuId(null);
  }, []);

  // Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y — по коду клавиши, а не по букве: в
  // русской раскладке это «я» и «н». Поля вне блоков (заголовок статьи,
  // описание, автор, подписи) отменяют своё сами, как обычно.
  useEffect(() => {
    function isOwnField(node: Element | null): boolean {
      return !!node && (node.tagName === "INPUT" || node.tagName === "TEXTAREA");
    }
    function onKey(event: KeyboardEvent) {
      if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
      const redo = (event.code === "KeyZ" && event.shiftKey) || event.code === "KeyY";
      if (event.code !== "KeyZ" && !redo) return;
      if (isOwnField(document.activeElement)) return;
      // Открытая шторка или окно — отмена не их дело. Закрытые шторки
      // остаются в разметке (`inert`), их не считаем.
      const dialogs = Array.from(document.querySelectorAll("[role=dialog]"));
      if (dialogs.some((dialog) => !dialog.closest("[inert]"))) return;
      event.preventDefault();
      undo(redo);
    }
    // Отмена из меню браузера, жест «встряхнуть» и кнопка клавиатуры телефона
    // приходят не нажатием, а событием ввода.
    function onBeforeInput(event: InputEvent) {
      if (event.inputType !== "historyUndo" && event.inputType !== "historyRedo") return;
      if (!(event.target as Element | null)?.closest?.("[data-rich]")) return;
      event.preventDefault();
      undo(event.inputType === "historyRedo");
    }
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("beforeinput", onBeforeInput, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("beforeinput", onBeforeInput, true);
    };
  }, [undo]);

  /**
   * Заменить `count` блоков начиная с `index` на `next`. Если последним в
   * статье встал не текст — под ним появляется строка для набора: после фото
   * в конце статьи продолжают писать, а не ищут, куда нажать.
   */
  const splice = useCallback((index: number, count: number, next: ArticleBlock[]) => {
    remember();
    setBlocks((prev) => {
      const out = [...prev.slice(0, index), ...next, ...prev.slice(index + count)];
      const last = out[out.length - 1];
      if (!last || !isTextBlock(last)) out.push(blankParagraph());
      return out;
    });
  }, [remember]);

  /** Открыть то, чем блок заполняют: каретку, форму или выбор. */
  const openBlock = useCallback((block: ArticleBlock) => {
    const edit = BLOCK_META[block.type].edit;
    setSelectedId(block.id);
    if (edit === "inline") {
      setActionMode(false);
      setAutoFocus({ id: block.id, at: "end" });
    } else {
      setActionMode(true);
      if (edit === "sheet") setFormBlockId(block.id);
      else setPickBlockId(block.id);
    }
  }, []);

  /**
   * Новый блок — там, где человек сейчас.
   *
   * Стоит каретка в пустой строке — блок встаёт на её место: пустая строка и
   * есть «здесь». Иначе — сразу после выбранного блока, а без выбора — в конец.
   * Раньше быстрые кнопки ставили блок после когда-то выбранного, а кнопка «в
   * конец» сбрасывала выбор, и угадать, где окажется блок, было нельзя.
   */
  const insertBlock = useCallback(
    (type: BlockType) => {
      const current = snapshot.current.blocks;
      const block = BLOCK_META[type].blank();
      let index = current.findIndex((b) => b.id === selectedId);
      if (index === -1) index = current.length - 1;
      if (isEmptyParagraph(current[index])) splice(index, 1, [block]);
      else splice(index + 1, 0, [block]);
      openBlock(block);
    },
    [openBlock, selectedId, splice],
  );

  /** Текстовый блок другого вида с тем же текстом («Превратить в»). */
  const turnBlock = useCallback(
    (blockId: string, key: string) => {
      const index = indexIn(snapshot.current.blocks,blockId);
      const block = snapshot.current.blocks[index];
      if (!block) return;
      const next = turnInto(block, key);
      splice(index, 1, next);
      setAutoFocus({ id: next[0]!.id, at: "end" });
      focusBlock(next[0]!.id, "end");
    },
    [splice],
  );

  /** «## », «- », «> », «---» в начале абзаца. */
  const applyShortcut = useCallback(
    (blockId: string, key: string, rest: string) => {
      const index = indexIn(snapshot.current.blocks,blockId);
      if (index === -1) return;
      if (key === "delimiter") {
        const line = blankParagraph();
        splice(index, 1, [{ id: blockId, type: "delimiter", data: {} }, line]);
        setAutoFocus({ id: line.id, at: "end" });
        return;
      }
      const next = turnInto({ id: blockId, type: "paragraph", data: { text: rest } }, key);
      splice(index, 1, next);
      setAutoFocus({ id: next[0]!.id, at: "end" });
    },
    [splice],
  );

  /** Enter посреди абзаца: хвост после каретки уезжает в новый абзац ниже. */
  const splitBlock = useCallback(
    (blockId: string, head: string, tail: string) => {
      const index = indexIn(snapshot.current.blocks,blockId);
      const block = snapshot.current.blocks[index];
      if (!block) return;
      const line = blankParagraph(tail);
      const kept =
        block.type === "paragraph" || block.type === "header"
          ? ({ ...block, data: { ...block.data, text: head } } as ArticleBlock)
          : block;
      splice(index, 1, [kept, line]);
      setAutoFocus({ id: line.id, at: plainText(tail) ? "start" : "end" });
    },
    [splice],
  );

  /** Enter на пустом последнем пункте: список кончается, дальше абзац. */
  const exitList = useCallback(
    (blockId: string, items: unknown[]) => {
      const index = indexIn(snapshot.current.blocks,blockId);
      const block = snapshot.current.blocks[index];
      if (!block) return;
      const line = blankParagraph();
      const kept = { ...block, data: { ...block.data, items } } as ArticleBlock;
      splice(index, 1, items.length ? [kept, line] : [line]);
      setAutoFocus({ id: line.id, at: "end" });
    },
    [splice],
  );

  /** Вставили из буфера несколько абзацев: они встают блоками на место каретки. */
  const pasteBlocks = useCallback(
    (blockId: string, head: string, pasted: ArticleBlock[], tail: string) => {
      const index = indexIn(snapshot.current.blocks,blockId);
      const block = snapshot.current.blocks[index];
      if (!block || !pasted.length) return;
      const next: ArticleBlock[] = [];
      if (plainText(head)) {
        next.push({ ...block, data: { ...block.data, text: head } } as ArticleBlock);
      }
      next.push(...pasted);
      if (plainText(tail)) next.push(blankParagraph(tail));
      splice(index, 1, next);
      const last = next[next.length - 1]!;
      setSelectedId(last.id);
      setAutoFocus({ id: last.id, at: "end" });
    },
    [splice],
  );

  /**
   * Backspace в пустом блоке: блок уходит молча, каретка — в конец
   * предыдущего. Тоста здесь нет: пустая строка не потеря, а «Вернуть» под
   * каждым стёртым абзацем мешал бы печатать. Последний блок статьи не
   * убирается — в статье всегда есть куда писать.
   */
  const removeEmpty = useCallback((blockId: string) => {
    const current = snapshot.current.blocks;
    const index = current.findIndex((block) => block.id === blockId);
    if (index === -1 || current.length === 1) return;
    const prev = current[index - 1];
    const next = current[index + 1];
    remember();
    setBlocks((all) => all.filter((block) => block.id !== blockId));
    setSlash(null);
    if (prev && isTextBlock(prev)) {
      setSelectedId(prev.id);
      focusBlock(prev.id, "end");
    } else if (prev) {
      // Выше фото, товар, разделитель — их не стереть по букве. Backspace
      // выделяет такой блок, и следующий Backspace удаляет его целиком.
      setSelectedId(prev.id);
      pickAnchor.current = prev.id;
      pickHead.current = prev.id;
      setPicked([prev.id]);
    } else if (next) {
      setSelectedId(next.id);
      focusBlock(next.id, "start");
    }
  }, [remember]);

  const duplicateBlock = useCallback(
    (blockId: string) => {
      const index = indexIn(snapshot.current.blocks,blockId);
      const block = snapshot.current.blocks[index];
      if (!block) return;
      const copy = duplicate(block);
      splice(index + 1, 0, [copy]);
      setSelectedId(copy.id);
    },
    [splice],
  );

  /** Выбор в меню «/»: блок встаёт на место строки с косой чертой. */
  const pickFromSlash = useCallback(
    (type: BlockType) => {
      if (!slash) return;
      const index = indexIn(snapshot.current.blocks,slash.blockId);
      setSlash(null);
      if (index === -1) return;
      const block = BLOCK_META[type].blank();
      splice(index, 1, [block]);
      openBlock(block);
    },
    [openBlock, slash, splice],
  );

  /**
   * «+» на поле слева: пустая строка ниже и сразу меню «/» в ней. Если блок
   * сам пустая строка — меню открывается в нём.
   */
  const insertBelow = useCallback(
    (blockId: string) => {
      const index = indexIn(snapshot.current.blocks,blockId);
      const block = snapshot.current.blocks[index];
      if (!block) return;
      if (isEmptyParagraph(block)) {
        remember();
        lastTyping.current = { id: block.id, at: Date.now() };
        patchBlock(block.id, { text: "/" });
        plusLine.current = block.id;
        setSlash({ blockId: block.id, query: "" });
        setSlashDismissed(null);
        focusBlock(block.id, "end");
        return;
      }
      const line = blankParagraph("/");
      plusLine.current = line.id;
      splice(index + 1, 0, [line]);
      setSelectedId(line.id);
      setAutoFocus({ id: line.id, at: "end" });
      setSlash({ blockId: line.id, query: "" });
      setSlashDismissed(null);
    },
    [patchBlock, remember, splice],
  );

  /**
   * Меню «/» закрыли, ничего не выбрав. Строку, которую поставил «+», это
   * отменяет целиком: блок не выбрали — значит, его и не вставляли. Набранную
   * руками «/» Esc оставляет текстом, а щелчок мимо — просто закрывает меню.
   */
  const closeSlash = useCallback((blockId: string, outside: boolean) => {
    setSlash(null);
    setSlashDismissed(blockId);
    const block = snapshot.current.blocks.find((b) => b.id === blockId);
    const onlySlash = block?.type === "paragraph" && plainText(block.data.text) === "/";
    if (onlySlash && plusLine.current === blockId) {
      plusLine.current = null;
      const before = past.current.pop();
      if (before) {
        setBlocks(before);
        setRevision((n) => n + 1);
      }
      (document.activeElement as HTMLElement | null)?.blur();
      return;
    }
    if (outside) setSlashDismissed(null);
  }, []);

  /** Нажали под последним блоком — продолжить текст. */
  const continueWriting = useCallback(() => {
    const current = snapshot.current.blocks;
    const last = current[current.length - 1];
    if (last && isEmptyParagraph(last)) {
      setSelectedId(last.id);
      focusBlock(last.id, "end");
      return;
    }
    const line = blankParagraph();
    setBlocks((prev) => [...prev, line]);
    setSelectedId(line.id);
    setAutoFocus({ id: line.id, at: "end" });
  }, []);

  /** Что сказал абзац про «/» в своём начале. */
  const onSlash = useCallback(
    (blockId: string, query: string | null) => {
      if (query === null) {
        setSlash((current) => (current?.blockId === blockId ? null : current));
        setSlashDismissed((current) => (current === blockId ? null : current));
        return;
      }
      if (slashDismissed === blockId) return;
      setSlash({ blockId, query });
    },
    [slashDismissed],
  );

  /**
   * Удаление блока — одно касание, без вопроса, но с возвратом.
   *
   * Корзина стоит в ряду с «Выше» и «Ниже», и промах уносил целую таблицу
   * или смету без следа: общей отмены в редакторе нет. Спрашивать «точно?» на
   * каждом блоке значило бы мешать тем, кто не промахнулся. Тост держит
   * «Вернуть» семь секунд и ставит блок на прежнее место.
   */
  const removeBlock = useCallback(
    (blockId: string) => {
      // Блок ищется по `snapshot`, а тост зовётся здесь, а не внутри функции,
      // переданной в `setBlocks`: React вправе вызвать её дважды (и в строгом
      // режиме вызывает), и «Блок удалён» приходил парой от одного нажатия.
      const index = snapshot.current.blocks.findIndex((block) => block.id === blockId);
      if (index === -1) return;
      const removed = snapshot.current.blocks[index];
      remember();
      setBlocks((prev) => {
        const rest = prev.filter((block) => block.id !== blockId);
        return rest.length ? rest : [blankParagraph()];
      });
      setSelectedId(null);
      setActionMode(false);
      showToast("Блок удалён", {
        type: "info",
        action: {
          label: "Вернуть",
          onClick: () => {
            remember();
            setBlocks((current) => {
              if (current.some((block) => block.id === removed.id)) return current;
              const copy = [...current];
              copy.splice(Math.min(index, copy.length), 0, removed);
              return copy;
            });
          },
        },
      });
    },
    [remember, showToast],
  );

  const moveBlock = useCallback(
    (blockId: string, direction: -1 | 1) => {
      remember();
      setBlocks((prev) => {
        const index = prev.findIndex((block) => block.id === blockId);
        const target = index + direction;
        if (index === -1 || target < 0 || target >= prev.length) return prev;
        const next = [...prev];
        const [moved] = next.splice(index, 1);
        next.splice(target, 0, moved!);
        return next;
      });
    },
    [remember],
  );

  const closeMenu = useCallback(() => setMenuId(null), []);

  // ── Несколько блоков ──────────────────────────────────────────────────────

  /** Выделить блоки от `fromId` до `toId` включительно, в любом направлении. */
  const pickRange = useCallback((fromId: string, toId: string) => {
    const ids = snapshot.current.blocks.map((block) => block.id);
    const a = ids.indexOf(fromId);
    const b = ids.indexOf(toId);
    if (a === -1 || b === -1) return;
    pickAnchor.current = fromId;
    pickHead.current = toId;
    setPicked(ids.slice(Math.min(a, b), Math.max(a, b) + 1));
    // Каретка и выделение текста уходят: дальше клавиши действуют на блоки.
    setSlash(null);
    setMenuId(null);
    window.getSelection()?.removeAllRanges();
    const active = document.activeElement as HTMLElement | null;
    if (active?.closest("[data-block-id]")) active.blur();
  }, []);

  const clearPicked = useCallback(() => {
    setPicked([]);
    pickAnchor.current = null;
    pickHead.current = null;
  }, []);

  /** Удалить несколько блоков разом — с одним «Вернуть» на всех. */
  const removeMany = useCallback(
    (ids: string[]) => {
      const removed = snapshot.current.blocks
        .map((block, index) => ({ block, index }))
        .filter(({ block }) => ids.includes(block.id));
      if (!removed.length) return;
      remember();
      setBlocks((prev) => {
        const rest = prev.filter((block) => !ids.includes(block.id));
        return rest.length ? rest : [blankParagraph()];
      });
      clearPicked();
      setSelectedId(null);
      setActionMode(false);
      const n = removed.length;
      showToast(`${n === 1 ? "Блок удалён" : `Удалено ${n} ${plural(n, "блок", "блока", "блоков")}`}`, {
        type: "info",
        action: {
          label: "Вернуть",
          onClick: () => {
            remember();
            setBlocks((current) => {
              // Удалили всё — на месте статьи стояла одна пустая строка.
              const copy =
                current.length === 1 && isEmptyParagraph(current[0]) ? [] : [...current];
              for (const { block, index } of removed) {
                if (copy.some((b) => b.id === block.id)) continue;
                copy.splice(Math.min(index, copy.length), 0, block);
              }
              return copy;
            });
          },
        },
      });
    },
    [clearPicked, remember, showToast],
  );

  /**
   * «Превратить в» для нескольких блоков. В список и чек-лист они сливаются
   * в один: десять строк, ставших списком, — это один список из десяти
   * пунктов, а не десять списков по пункту. В остальное каждый превращается
   * сам по себе. Блоки не из текста (фото, товар) остаются как были.
   */
  const turnMany = useCallback(
    (ids: string[], key: string) => {
      const current = snapshot.current.blocks;
      const chosen = current.filter((block) => ids.includes(block.id) && isTextBlock(block));
      if (!chosen.length) return;
      let next: ArticleBlock[];
      if (key === "ul" || key === "ol" || key === "checklist") {
        const texts = chosen.flatMap((block) =>
          turnInto(block, "paragraph").map((p) => (p.data as { text: string }).text),
        );
        const merged = turnInto(
          { id: chosen[0]!.id, type: "list", data: { style: "unordered", items: texts } },
          key,
        );
        const drop = new Set(chosen.slice(1).map((block) => block.id));
        next = current
          .filter((block) => !drop.has(block.id))
          .flatMap((block) => (block.id === chosen[0]!.id ? merged : [block]));
      } else {
        const turned = new Set(chosen.map((block) => block.id));
        next = current.flatMap((block) => (turned.has(block.id) ? turnInto(block, key) : [block]));
      }
      remember();
      setBlocks(next);
      clearPicked();
    },
    [clearPicked, remember],
  );

  /**
   * Backspace в начале непустой строки.
   *
   * Выше абзац или заголовок — строки склеиваются, каретка встаёт на место
   * стыка: так стирают перенос в любом текстовом редакторе. Выше список,
   * цитата, врезка — каретка уходит в конец того блока (склеивать абзац со
   * списком не во что). Выше фото, товар, разделитель — блок выделяется, и
   * следующий Backspace удаляет его целиком: стереть его по букве нельзя, а
   * упираться в него молча значило бы, что Backspace сломался.
   */
  const backspaceStart = useCallback(
    (blockId: string, html: string) => {
      const current = snapshot.current.blocks;
      const index = indexIn(current, blockId);
      const prev = current[index - 1];
      if (!prev) return;
      if (prev.type === "paragraph" || prev.type === "header") {
        const probe = document.createElement("div");
        probe.innerHTML = prev.data.text;
        const offset = probe.textContent?.length ?? 0;
        const merged = { ...prev, data: { ...prev.data, text: prev.data.text + html } } as ArticleBlock;
        remember();
        setBlocks((all) =>
          all.filter((block) => block.id !== blockId).map((block) => (block.id === prev.id ? merged : block)),
        );
        setSelectedId(prev.id);
        requestAnimationFrame(() => {
          const node = document.querySelector<HTMLElement>(`[data-block-id="${prev.id}"] [data-rich]`);
          if (node) focusAt(node, offset);
        });
      } else if (isTextBlock(prev)) {
        setSelectedId(prev.id);
        focusBlock(prev.id, "end");
      } else {
        pickRange(prev.id, prev.id);
        setSelectedId(prev.id);
      }
    },
    [pickRange, remember],
  );

  /** Копия выделенного: текст для мессенджера и разметка для другого редактора. */
  const copyPicked = useCallback((event: ClipboardEvent) => {
    const ids = pickedRef.current;
    if (!ids.length || !event.clipboardData) return;
    const chosen = snapshot.current.blocks.filter((block) => ids.includes(block.id));
    const texts = chosen.flatMap((block) =>
      isTextBlock(block) ? turnInto(block, "paragraph").map((p) => (p.data as { text: string }).text) : [],
    );
    event.preventDefault();
    event.clipboardData.setData("text/plain", texts.map((t) => plainText(t)).join("\n\n"));
    event.clipboardData.setData("text/html", texts.map((t) => `<p>${t}</p>`).join(""));
  }, []);

  useEffect(() => {
    document.addEventListener("copy", copyPicked);
    return () => document.removeEventListener("copy", copyPicked);
  }, [copyPicked]);

  /**
   * Клавиши выделения.
   *
   * В тексте: Esc выделяет блок целиком, Ctrl+A на уже выделенном целиком
   * абзаце — все блоки статьи. При выделенных блоках: Backspace/Delete —
   * удалить, Shift+↑/↓ — расширить, ↑/↓ — соседний блок, Enter — вернуться в
   * текст, Esc — снять.
   */
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const active = document.activeElement as HTMLElement | null;
      const ids = snapshot.current.blocks.map((block) => block.id);
      const current = pickedRef.current;

      if (!current.length) {
        const host = active?.closest("[data-block-id]")?.getAttribute("data-block-id");
        if (!host || !active?.closest("[data-rich]")) return;
        if (event.key === "Escape") {
          event.preventDefault();
          pickRange(host, host);
          return;
        }
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a") {
          const text = active.textContent?.trim() ?? "";
          const chosen = window.getSelection()?.toString().trim() ?? "";
          if (text && chosen.length >= text.length) {
            event.preventDefault();
            pickRange(ids[0]!, ids[ids.length - 1]!);
          }
        }
        return;
      }

      // Нажатие, которое само только что выделило блок (Backspace у фото),
      // доходит сюда же — и удалило бы его сразу, без второго нажатия.
      if (event.defaultPrevented) return;
      // Поле ввода вне блоков (автор, заголовок) клавиши блоков не трогают.
      if (active && (active.tagName === "INPUT" || active.tagName === "TEXTAREA" || active.isContentEditable)) {
        return;
      }
      if (event.key === "Backspace" || event.key === "Delete") {
        event.preventDefault();
        removeMany(current);
      } else if (event.key === "Escape") {
        event.preventDefault();
        clearPicked();
      } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a") {
        event.preventDefault();
        pickRange(ids[0]!, ids[ids.length - 1]!);
      } else if (event.key === "ArrowUp" || event.key === "ArrowDown") {
        event.preventDefault();
        const head = ids.indexOf(pickHead.current ?? current[current.length - 1]!);
        const target = ids[Math.max(0, Math.min(ids.length - 1, head + (event.key === "ArrowUp" ? -1 : 1)))]!;
        if (event.shiftKey) pickRange(pickAnchor.current ?? target, target);
        else pickRange(target, target);
      } else if (event.key === "Enter" && current.length === 1) {
        event.preventDefault();
        const id = current[0]!;
        clearPicked();
        setSelectedId(id);
        focusBlock(id, "end");
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [clearPicked, pickRange, removeMany]);

  // Щелчок мышью мимо блоков и панели выделения снимает выделение.
  useEffect(() => {
    if (!picked.length) return;
    function onDown(event: PointerEvent) {
      if (event.pointerType !== "mouse" || !desktop) return;
      const target = event.target as Element;
      if (blocksBox.current?.contains(target) || target.closest("[data-multibar], [role=dialog]")) return;
      clearPicked();
    }
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
  }, [picked.length, clearPicked, desktop]);

  /** Номер блока на высоте `y`: выше первого — первый, ниже последнего — последний. */
  function blockIndexAtY(y: number): number {
    const nodes = blocksBox.current?.querySelectorAll<HTMLElement>(":scope > [data-block-id]") ?? [];
    if (!nodes.length) return -1;
    for (let i = 0; i < nodes.length; i += 1) {
      if (y < nodes[i]!.getBoundingClientRect().bottom) return i;
    }
    return nodes.length - 1;
  }

  /**
   * Мышь: начали выделять текст в одном блоке и потянули в другой — выделение
   * переходит на блоки целиком. Поле с текстом у каждого блока своё, и
   * выделить текст через границу двух блоков браузер не даёт; без этого
   * десять абзацев удаляли бы по одному.
   */
  function startSweep(event: React.PointerEvent) {
    if (event.pointerType !== "mouse" || event.button !== 0) return;
    // Узкий экран в режиме «Выбрать несколько»: нажатие отмечает блок
    // (`onTogglePick`), а не начинает выделение заново.
    if (!desktop && pickedRef.current.length) return;
    const target = event.target as Element;
    if (target.closest("[data-gutter], [role=menu], [role=listbox]")) return;
    const ids = snapshot.current.blocks.map((block) => block.id);
    const start = blockIndexAtY(event.clientY);
    if (start === -1) return;
    if (event.shiftKey && pickAnchor.current) {
      event.preventDefault();
      pickRange(pickAnchor.current, ids[start]!);
      return;
    }
    if (pickedRef.current.length) clearPicked();
    let crossed = false;
    const move = (ev: PointerEvent) => {
      const index = blockIndexAtY(ev.clientY);
      if (index === -1 || (index === start && !crossed)) return;
      if (!crossed) {
        crossed = true;
        setSweeping(true);
      }
      pickRange(ids[start]!, ids[index]!);
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      setSweeping(false);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up, { once: true });
  }

  /** Перетаскивание: блок встаёт перед блоком с номером `target` (длина — в конец). */
  const moveTo = useCallback((blockId: string, target: number) => {
    remember();
    setBlocks((prev) => {
      const index = prev.findIndex((block) => block.id === blockId);
      if (index === -1 || target === index || target === index + 1) return prev;
      const next = [...prev];
      const [moved] = next.splice(index, 1);
      next.splice(target > index ? target - 1 : target, 0, moved!);
      return next;
    });
  }, [remember]);

  // Alt+↑ / Alt+↓ двигают блок, в котором стоит каретка или который выбран.
  // Переставленный узел теряет фокус, поэтому каретка возвращается следом.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (!event.altKey || (event.key !== "ArrowUp" && event.key !== "ArrowDown")) return;
      const host = (document.activeElement as HTMLElement | null)?.closest("[data-block-id]");
      const id = host?.getAttribute("data-block-id") ?? selectedId;
      if (!id) return;
      event.preventDefault();
      moveBlock(id, event.key === "ArrowUp" ? -1 : 1);
      if (host) focusBlock(id, "end");
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [moveBlock, selectedId]);

  /** Куда встанет перетаскиваемый блок: перед ближайшим по высоте. */
  function dropTarget(clientY: number): number {
    const nodes = blocksBox.current?.querySelectorAll<HTMLElement>(":scope > [data-block-id]") ?? [];
    let target = nodes.length;
    for (let i = 0; i < nodes.length; i += 1) {
      const rect = nodes[i]!.getBoundingClientRect();
      if (clientY < rect.top + rect.height / 2) {
        target = i;
        break;
      }
    }
    return target;
  }

  /** Линия, куда встанет блок, — в координатах коробки с блоками. */
  function dropLineTop(target: number): number {
    const box = blocksBox.current;
    const nodes = box?.querySelectorAll<HTMLElement>(":scope > [data-block-id]") ?? [];
    if (!box || !nodes.length) return 0;
    const node = nodes[Math.min(target, nodes.length - 1)]!;
    return target >= nodes.length ? node.offsetTop + node.offsetHeight : node.offsetTop - 4;
  }

  /** Абзац становится заголовком и обратно — из панели над выделением. */
  const toggleHeading = useCallback(
    (blockId: string) => {
      remember();
      setBlocks((prev) =>
        prev.map((block) => {
          if (block.id !== blockId) return block;
          if (block.type === "paragraph") {
            return { id: block.id, type: "header", data: { text: block.data.text, level: 2 } };
          }
          if (block.type === "header") {
            return { id: block.id, type: "paragraph", data: { text: block.data.text } };
          }
          return block;
        }),
      );
    },
    [remember],
  );

  const upload = useCallback(
    async (file: File): Promise<string> => {
      const id = await ensureArticle();
      const image = await uploadArticleImage(scope, id, file);
      return image.image_url;
    },
    [ensureArticle, scope],
  );

  async function pickCover(file: File | undefined) {
    if (!file) return;
    setCoverBusy(true);
    try {
      const id = await ensureArticle();
      const image = await uploadArticleImage(scope, id, file);
      setCoverImageId(image.id);
      setCoverUrl(image.image_url);
    } catch (error) {
      showToast((error as Error).message, "error");
    } finally {
      setCoverBusy(false);
      if (coverInput.current) coverInput.current.value = "";
    }
  }

  // ── Публикация ────────────────────────────────────────────────────────────

  async function setPublished(next: boolean) {
    setPublishBusy(true);
    try {
      // Сначала долить набранное: сервер проверяет готовность по тому, что у
      // него лежит, и без этого «Опубликовать» сразу после набора заголовка
      // ответил бы, что заголовка нет.
      if (dirty.current) await persist();
      const id = await ensureArticle();
      await saveArticle(scope, id, { is_published: next });
      setIsPublished(next);
      setPublishOpen(false);
      showToast(next ? "Статья опубликована" : "Статья снята с публикации", "success");
    } catch (error) {
      showToast((error as Error).message, "error");
    } finally {
      setPublishBusy(false);
    }
  }

  async function leave() {
    // Уйти молча нельзя, пока черновика на сервере ещё нет.
    //
    // `persist` при пустом авторе сознательно не отправляет ничего: иначе
    // автосохранение дёргало бы фокус в поле автора посреди набора. У выхода
    // та же ветка оборачивается тихой потерей. Админ пишет статью целиком,
    // жмёт стрелку назад, и набранное не уезжает никуда: статьи на сервере не
    // существует, а создать её без имени автора ручка редакции не даёт.
    // Единственным сигналом была янтарная отметка в шапке.
    if (dirty.current && authorField && !snapshot.current.author.trim()) {
      const ok = await confirm({
        title: "Статья не сохранена",
        message: `${authorField.missing}: без него черновик не создать. Если уйти сейчас, набранный текст пропадёт.`,
        confirmLabel: "Уйти и потерять",
        cancelLabel: "Остаться",
        danger: true,
        icon: "warning",
      });
      if (!ok) return;
      router.push(scope.listHref);
      return;
    }

    if (dirty.current) await persist();
    router.push(scope.listHref);
  }

  async function removeArticle() {
    const ok = await confirm({
      title: "Удалить статью?",
      message: "Черновик и все загруженные фотографии будут удалены. Отменить это нельзя.",
      confirmLabel: "Удалить",
      danger: true,
      icon: "delete",
    });
    if (!ok) return;
    try {
      if (articleId !== null) await deleteArticle(scope, articleId);
      // Сохранять больше нечего и некуда: отпечаток сервера сдвигаем к экрану,
      // иначе таймер успел бы дёрнуть PATCH по удалённой статье.
      setSavedPrint(
        articleFingerprint({ ...snapshot.current, blocks: storedBlocks(snapshot.current.blocks) }),
      );
      router.push(scope.listHref);
    } catch (error) {
      showToast((error as Error).message, "error");
    }
  }

  // ── Разметка ──────────────────────────────────────────────────────────────

  const formBlock = blocks.find((block) => block.id === formBlockId) ?? null;
  const pickBlock = blocks.find((block) => block.id === pickBlockId) ?? null;
  /** То, что уедет на сервер, — по нему же готовность, предпросмотр и время чтения. */
  const stored = storedBlocks(blocks);
  const minutes = readingMinutes(title, stored);
  const selectedIndex = blocks.findIndex((block) => block.id === selectedId);
  const selectedBlock = selectedIndex === -1 ? null : blocks[selectedIndex]!;
  const pickedSet = new Set(picked);
  const pickedBlocks = blocks.filter((block) => pickedSet.has(block.id));
  const pickedText = pickedBlocks.find((block) => isTextBlock(block)) ?? null;
  const multiBar = picked.length ? (
    <MultiBar
      count={picked.length}
      canTurn={pickedText !== null}
      onTurn={() => setTurnOpen(true)}
      onRemove={() => removeMany(picked)}
      onClear={clearPicked}
    />
  ) : null;

  if (loadError) {
    return (
      <PageColumn width="narrow" className="items-center justify-center text-center">
        <Icon name="error" className="text-5xl text-red-400" />
        <p className="font-semibold text-neutral-text dark:text-white">{loadError}</p>
        <button
          type="button"
          onClick={() => router.push(scope.listHref)}
          className="min-h-11 text-sm font-semibold text-primary"
        >
          Ко всем статьям
        </button>
      </PageColumn>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* Шапка липнет к верху области прокрутки. Своей безопасной зоны сверху
          ей не нужно: её держит колонка вокруг <main>. */}
      <div className="sticky top-0 z-20 flex h-[52px] shrink-0 items-center gap-1 border-b border-gray-100 bg-white/95 pl-1 pr-2 backdrop-blur dark:border-gray-700 dark:bg-[#101922]/95">
        <button
          type="button"
          onClick={leave}
          aria-label="Ко всем статьям"
          className="flex size-11 items-center justify-center rounded-lg text-neutral-text-secondary"
        >
          <Icon name="arrow_back" className="text-2xl" />
        </button>

        <div className="min-w-0 flex-1 text-[13px] text-neutral-text-secondary">
          <SaveBadge
            state={saveState}
            ago={savedAgo}
            dirty={dirty.current}
            blocked={authorMissing && authorField ? authorField.missing : ""}
          />
        </div>

        {/* Публичная страница есть только у опубликованной статьи: у черновика
            ссылка вела бы в 404. Новая вкладка, а не переход: редактор с
            несохранённым набором должен остаться на месте. Слова в адресе
            берутся из заголовка на экране; разойдись они с сохранённым,
            страница сама переадресует на правильный адрес по номеру. На сайте
            статья обновляется с задержкой до пяти минут (кэш страницы). */}
        {isPublished && articleId !== null ? (
          <a
            href={articlePath(articleId, title)}
            target="_blank"
            rel="noopener"
            aria-label="Открыть на сайте"
            title="Открыть на сайте"
            className="flex size-11 items-center justify-center rounded-lg text-neutral-text-secondary"
          >
            <Icon name="open_in_new" className="text-[22px]" />
          </a>
        ) : null}

        <button
          type="button"
          onClick={() => setPreviewOpen(true)}
          aria-label="Посмотреть как читатель"
          className="flex size-11 items-center justify-center rounded-lg text-neutral-text-secondary"
        >
          <Icon name="visibility" className="text-[22px]" />
        </button>

        <button
          type="button"
          onClick={() => setPublishOpen(true)}
          className={`flex h-9 items-center gap-1.5 rounded-lg px-3.5 text-sm font-bold transition-colors ${
            isPublished
              ? "bg-primary/10 text-primary"
              : "bg-primary text-white hover:bg-primary-dark"
          }`}
        >
          {isPublished ? (
            <>
              <Icon name="check_circle" className="text-[18px]" />
              Опубликована
            </>
          ) : (
            "Опубликовать"
          )}
        </button>
      </div>

      {/* На компьютере справа панель статьи, а у текста поле слева под
          ручку блока (`md:pl-14`): без него «+» и ⋮⋮ уезжали бы за край. */}
      <div className="mx-auto flex w-full max-w-[1180px] flex-1 items-start gap-8 px-4 pt-4 md:px-8">
      <div className="mx-auto w-full min-w-0 max-w-page-narrow flex-1 md:pl-14">
        {loading ? (
          <div className="flex animate-pulse flex-col gap-4">
            <div className="h-40 rounded-xl bg-gray-200 dark:bg-gray-700" />
            <div className="h-8 w-3/4 rounded bg-gray-200 dark:bg-gray-700" />
            <div className="h-4 w-full rounded bg-gray-200 dark:bg-gray-700" />
            <div className="h-4 w-5/6 rounded bg-gray-200 dark:bg-gray-700" />
          </div>
        ) : (
          <>
            <input
              ref={coverInput}
              type="file"
              accept={IMAGE_TYPES}
              className="hidden"
              onChange={(event) => pickCover(event.target.files?.[0])}
            />

            {coverUrl ? (
              <div className="relative mx-auto w-fit max-w-full">
                <img
                  src={coverUrl}
                  alt=""
                  className="block h-auto max-h-[480px] w-auto max-w-full rounded-xl"
                />
                <div className="absolute bottom-2 right-2 flex gap-2">
                  <button
                    type="button"
                    onClick={() => coverInput.current?.click()}
                    className="flex h-10 items-center gap-1.5 rounded-lg bg-white/95 px-3 text-[13px] font-bold text-neutral-text shadow-sm"
                  >
                    <Icon name="edit" className="text-[18px]" />
                    Заменить
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      // Файл на сервере остаётся, поэтому вернуть обложку
                      // можно той же парой id и адреса, без новой загрузки.
                      const previous = { id: coverImageId, url: coverUrl };
                      setCoverImageId(null);
                      setCoverUrl(null);
                      showToast("Обложка убрана", {
                        type: "info",
                        action: {
                          label: "Вернуть",
                          onClick: () => {
                            setCoverImageId(previous.id);
                            setCoverUrl(previous.url);
                          },
                        },
                      });
                    }}
                    aria-label="Убрать обложку"
                    className="flex size-10 items-center justify-center rounded-lg bg-white/95 text-red-500 shadow-sm"
                  >
                    <Icon name="delete" className="text-[18px]" />
                  </button>
                </div>
              </div>
            ) : (
              <button
                type="button"
                disabled={coverBusy}
                onClick={() => coverInput.current?.click()}
                className="flex h-40 w-full flex-col items-center justify-center gap-1.5 rounded-xl border border-dashed border-gray-300 bg-[#f6f7f8] disabled:opacity-60 dark:border-gray-600 dark:bg-gray-800"
              >
                <Icon
                  name={coverBusy ? "hourglass_empty" : "add_photo_alternate"}
                  className="text-[32px] text-gray-400"
                />
                <span className="text-sm font-bold text-gray-600 dark:text-gray-300">
                  {coverBusy ? "Загружаем обложку" : "Добавить обложку"}
                </span>
                <span className="text-xs text-gray-400">
                  Нужна для публикации. JPG, PNG или WebP до 10 МБ
                </span>
              </button>
            )}

            {/* Автор стоит над заголовком, потому что там же он стоит и в
                статье: подпись читают до текста. Поле есть только там, где имя
                автора принадлежит статье, а не профилю. */}
            {authorField ? (
              <div className="mt-4">
                <label
                  htmlFor="article-author"
                  className="mb-1 block text-[11px] font-bold uppercase tracking-[0.04em] text-gray-400"
                >
                  {authorField.label}
                </label>
                <input
                  id="article-author"
                  ref={authorRef}
                  value={author}
                  maxLength={200}
                  onChange={(event) => setAuthor(event.target.value)}
                  placeholder={authorField.placeholder}
                  className={`flex h-11 w-full items-center rounded-lg border-none bg-[#f0f2f4] px-3 text-[15px] text-neutral-text placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary dark:bg-gray-800 dark:text-white ${
                    authorMissing ? "ring-2 ring-amber-400" : ""
                  }`}
                />
                <p
                  className={`mt-1 text-xs ${
                    authorMissing ? "text-amber-600" : "text-neutral-text-secondary"
                  }`}
                >
                  {authorMissing ? authorField.missing : authorField.hint}
                </p>
              </div>
            ) : scope.authorField ? (
              // Раздел с полем автора открыл статью, у которой его нет: это
              // статья специалиста в админке. Молчать нельзя: правку увидят
              // под его именем.
              <p className="mt-4 rounded-lg bg-[#f0f2f4] px-3 py-2.5 text-[13px] text-neutral-text-secondary dark:bg-gray-800 dark:text-gray-400">
                Это статья специалиста. Читатели видят её под его именем из профиля.
              </p>
            ) : null}

            <AutoTextarea
              value={title}
              onChange={setTitle}
              placeholder="Заголовок статьи"
              maxLength={200}
              className="mt-4 w-full resize-none border-none bg-transparent p-0 text-2xl font-bold leading-[1.2] tracking-tight text-neutral-text placeholder:text-gray-400 focus:ring-0 dark:text-white"
            />

            <AutoTextarea
              ref={excerptRef}
              value={excerpt}
              onChange={setExcerpt}
              placeholder="Краткое описание. Одно или два предложения для списка статей"
              maxLength={240}
              className="mt-2 w-full resize-none border-none bg-transparent p-0 text-[15px] leading-[1.5] text-neutral-text placeholder:text-gray-400 focus:ring-0 dark:text-gray-200"
            />

            <p className="mt-2.5 text-xs text-neutral-text-secondary">
              {[isPublished ? "Опубликована" : "Черновик", minutes ? `${minutes} мин чтения` : ""]
                .filter(Boolean)
                .join(" · ")}
            </p>

            <div className="my-3.5 h-px bg-[#eef1f4] dark:bg-gray-700" />

            <RichRevision.Provider value={revision}>
            <div
              ref={blocksBox}
              className={`relative ${sweeping ? "select-none" : ""}`}
              onPointerDown={startSweep}
              onDragOver={(event) => {
                if (!dragId.current) return;
                event.preventDefault();
                event.dataTransfer.dropEffect = "move";
                setDropIndex(dropTarget(event.clientY));
              }}
              onDrop={(event) => {
                if (!dragId.current) return;
                event.preventDefault();
                moveTo(dragId.current, dropTarget(event.clientY));
                dragId.current = null;
                setDropIndex(null);
              }}
            >
              {blocks.map((block, index) => (
                <EditableBlock
                  key={block.id}
                  block={block}
                  selected={selectedId === block.id}
                  autoFocus={autoFocus?.id === block.id ? autoFocus.at : false}
                  placeholder={
                    desktop
                      ? "Пишите текст или наберите «/», чтобы вставить блок"
                      : "Пишите текст. Фото и другие блоки — кнопкой +"
                  }
                  onSelect={() => {
                    setSelectedId(block.id);
                    if (menuId !== block.id) setMenuId(null);
                    setActionMode(
                      BLOCK_META[block.type].edit !== "inline" || block.type === "image",
                    );
                  }}
                  patch={(data) => patchBlock(block.id, data)}
                  onSplit={(head, tail) => splitBlock(block.id, head, tail)}
                  onExitList={(items) => exitList(block.id, items)}
                  onRemoveEmpty={() => removeEmpty(block.id)}
                  onBackspaceStart={(html) => backspaceStart(block.id, html)}
                  onPasteBlocks={(head, pasted, tail) => pasteBlocks(block.id, head, pasted, tail)}
                  onShortcut={(key, rest) => applyShortcut(block.id, key, rest)}
                  onSlash={(query) => onSlash(block.id, query)}
                  onEdit={() =>
                    BLOCK_META[block.type].edit === "picker"
                      ? setPickBlockId(block.id)
                      : setFormBlockId(block.id)
                  }
                  onInsertBelow={() => insertBelow(block.id)}
                  onHandleClick={(shift) => {
                    // Shift+щелчок по ручке — выделить от выбранного до этого.
                    const anchor = pickAnchor.current ?? selectedId;
                    if (shift && anchor) {
                      pickRange(anchor, block.id);
                      return;
                    }
                    clearPicked();
                    setSelectedId(block.id);
                    setMenuId((current) => (current === block.id ? null : block.id));
                  }}
                  picked={pickedSet.has(block.id)}
                  picking={!desktop && picked.length > 0}
                  onTogglePick={() =>
                    setPicked((current) => {
                      const ids = blocks.map((b) => b.id);
                      const next = current.includes(block.id)
                        ? current.filter((id) => id !== block.id)
                        : [...current, block.id];
                      return ids.filter((id) => next.includes(id));
                    })
                  }
                  onDragStart={() => {
                    dragId.current = block.id;
                    setMenuId(null);
                  }}
                  onDragEnd={() => {
                    dragId.current = null;
                    setDropIndex(null);
                  }}
                  menuOpen={menuId === block.id}
                  overlay={
                    slash?.blockId === block.id ? (
                      <SlashMenu
                        query={slash.query}
                        onPick={pickFromSlash}
                        onDismiss={() => closeSlash(block.id, false)}
                        onOutside={() => closeSlash(block.id, true)}
                      />
                    ) : menuId === block.id ? (
                      <BlockMenu
                        block={block}
                        first={index === 0}
                        last={index === blocks.length - 1}
                        onClose={closeMenu}
                        onTurn={(key) => turnBlock(block.id, key)}
                        onEdit={() =>
                          BLOCK_META[block.type].edit === "picker"
                            ? setPickBlockId(block.id)
                            : setFormBlockId(block.id)
                        }
                        onDuplicate={() => duplicateBlock(block.id)}
                        onMove={(direction) => moveBlock(block.id, direction)}
                        onRemove={() => removeBlock(block.id)}
                      />
                    ) : null
                  }
                />
              ))}

              {dropIndex !== null ? (
                <div
                  aria-hidden
                  className="pointer-events-none absolute -left-14 right-0 h-0.5 rounded bg-primary"
                  style={{ top: dropLineTop(dropIndex) }}
                />
              ) : null}
            </div>
            </RichRevision.Provider>

            {/* Под последним блоком — продолжение текста, а не кнопка «Добавить
                блок»: нажатие ставит каретку в новую строку, как в любом
                текстовом редакторе. */}
            <button
              type="button"
              onClick={continueWriting}
              aria-label="Продолжить текст"
              className="mb-6 block h-24 w-full cursor-text"
            />

            {articleId !== null ? (
              <div className="mb-8 flex justify-center border-t border-gray-100 pt-5 dark:border-gray-700">
                <button
                  type="button"
                  onClick={removeArticle}
                  className="min-h-11 text-sm font-semibold text-red-500"
                >
                  Удалить статью
                </button>
              </div>
            ) : null}
          </>
        )}
      </div>

      {!loading ? (
        <EditorRail
          blocks={stored}
          ready={{
            title: title.trim() !== "",
            cover: coverUrl !== null,
            content: hasContent(stored),
            author: authorField === null || author.trim() !== "",
            authorRequired: authorField !== null,
          }}
          minutes={minutes}
          onOpenPublish={() => setPublishOpen(true)}
          onJump={(blockId) =>
            document
              .querySelector(`[data-block-id="${blockId}"]`)
              ?.scrollIntoView({ behavior: "smooth", block: "center" })
          }
        />
      ) : null}
      </div>

      {/* Нижняя панель телефона. Пока пишут — вставка и начертание под
          пальцем; выбран блок — его действия. На компьютере её нет: там у
          блока ручка слева и меню «/». Панель `sticky`, а не `fixed`: область
          прокрутки кабинета уже укорочена снизу, и `fixed` встал бы мимо её
          края. */}
      {/* Выделено несколько блоков — на компьютере панель всплывает над
          низом экрана, а не встаёт в поток: текст под ней не двигается. */}
      {multiBar ? (
        <div className="pointer-events-none sticky bottom-5 z-30 hidden justify-center md:flex">
          <div className="pointer-events-auto rounded-xl bg-neutral-text p-1.5 text-white shadow-[0_12px_32px_rgba(17,20,24,.25)]">
            {multiBar}
          </div>
        </div>
      ) : null}

      {!loading ? (
        <div className="sticky bottom-0 z-20 shrink-0 border-t border-gray-200 bg-white px-1.5 pb-[env(safe-area-inset-bottom)] md:hidden dark:border-gray-700 dark:bg-[#101922]">
          {multiBar ? (
            <div className="my-1.5 rounded-xl bg-neutral-text p-1 text-white">{multiBar}</div>
          ) : actionMode && selectedBlock ? (
            <BlockActions
              block={selectedBlock}
              position={selectedIndex + 1}
              total={blocks.length}
              onMove={(direction) => moveBlock(selectedBlock.id, direction)}
              onSecondary={() =>
                isTextBlock(selectedBlock)
                  ? setTurnOpen(true)
                  : BLOCK_META[selectedBlock.type].edit === "picker"
                    ? setPickBlockId(selectedBlock.id)
                    : setFormBlockId(selectedBlock.id)
              }
              onDuplicate={() => duplicateBlock(selectedBlock.id)}
              onRemove={() => removeBlock(selectedBlock.id)}
              onDone={() => {
                setActionMode(false);
                setSelectedId(null);
              }}
              onPickMany={() => {
                setActionMode(false);
                pickRange(selectedBlock.id, selectedBlock.id);
              }}
            />
          ) : (
            <TypingBar
              onAdd={() => setAddOpen(true)}
              onPhoto={() => insertBlock("image")}
              onHeading={() =>
                selectedBlock && isTextBlock(selectedBlock)
                  ? turnBlock(
                      selectedBlock.id,
                      selectedBlock.type === "header" && selectedBlock.data.level === 2 ? "paragraph" : "h2",
                    )
                  : insertBlock("header")
              }
              onList={() =>
                selectedBlock && isTextBlock(selectedBlock)
                  ? turnBlock(
                      selectedBlock.id,
                      selectedBlock.type === "list" ? "paragraph" : "ul",
                    )
                  : insertBlock("list")
              }
              onActions={selectedBlock ? () => setActionMode(true) : undefined}
            />
          )}
        </div>
      ) : null}

      <BottomSheet
        open={turnOpen && (picked.length > 0 ? pickedText !== null : selectedBlock !== null)}
        onClose={() => setTurnOpen(false)}
        title={picked.length > 1 ? `Вид блоков: ${picked.length}` : "Вид блока"}
        subtitle={
          picked.length > 1 ? "В список и чек-лист строки сольются в один блок" : undefined
        }
      >
        {picked.length > 0 && pickedText ? (
          <TurnIntoGrid
            block={pickedText}
            large
            onTurn={(key) => {
              setTurnOpen(false);
              turnMany(picked, key);
            }}
          />
        ) : selectedBlock ? (
          <TurnIntoGrid
            block={selectedBlock}
            large
            onTurn={(key) => {
              setTurnOpen(false);
              setActionMode(false);
              turnBlock(selectedBlock.id, key);
            }}
          />
        ) : null}
      </BottomSheet>

      <InlineToolbar onToggleHeading={toggleHeading} />

      <BlockPickerSheet
        open={addOpen}
        onClose={() => setAddOpen(false)}
        onPick={insertBlock}
        title={
          selectedBlock && !isEmptyParagraph(selectedBlock)
            ? `Вставить после: ${BLOCK_META[selectedBlock.type].label.toLowerCase()}`
            : "Вставить блок"
        }
      />

      <BlockFormSheet
        block={formBlock}
        patch={patchBlock}
        onClose={() => setFormBlockId(null)}
        upload={upload}
      />

      <PickerSheet
        scope={scope}
        block={pickBlock}
        patch={patchBlock}
        onClose={() => setPickBlockId(null)}
        articleId={articleId}
      />

      <PublishSheet
        open={publishOpen}
        onClose={() => setPublishOpen(false)}
        busy={publishBusy}
        state={{
          title,
          excerpt,
          coverUrl,
          blocks: stored,
          readingMinutes: minutes,
          contentReady: hasContent(stored),
          isPublished,
          authorName: author,
          authorRequired: authorField !== null,
        }}
        onPublish={() => setPublished(true)}
        onUnpublish={() => setPublished(false)}
        onPreview={() => setPreviewOpen(true)}
        onFocusExcerpt={() => excerptRef.current?.focus()}
        onFocusAuthor={() => authorRef.current?.focus()}
      />

      <BottomSheet
        open={previewOpen}
        onClose={() => setPreviewOpen(false)}
        title="Как увидит читатель"
        subtitle={minutes ? `${minutes} мин чтения` : undefined}
      >
        {coverUrl && !blocksShowPhoto(stored, coverUrl) ? (
          <img
            src={coverUrl}
            alt=""
            className="mx-auto mb-4 block h-auto max-h-[75svh] w-auto max-w-full rounded-xl"
          />
        ) : null}
        <h1 className="mb-4 text-2xl font-bold leading-tight text-[#111418]">
          {title.trim() || "Без названия"}
        </h1>
        <ArticleBlocks blocks={stored.filter((block) => !isEmptyBlock(block))} />
        {!stored.length ? (
          <p className="py-6 text-center text-sm text-neutral-text-secondary">
            Пока пусто. Добавьте блоки, и здесь появится то, что увидит читатель.
          </p>
        ) : null}
      </BottomSheet>
    </div>
  );
}

function SaveBadge({
  state,
  ago,
  dirty,
  blocked,
}: {
  state: SaveState;
  ago: string;
  /** На экране есть то, чего нет на сервере. */
  dirty: boolean;
  /** Почему сохранение стоит на месте. Пусто — значит идёт как обычно. */
  blocked: string;
}) {
  // Отметка о сохранении обязана говорить правду: «черновик сохраняется сам»
  // при незаполненном авторе было бы обещанием, которого никто не выполнит.
  if (blocked) return <span className="text-amber-600">{blocked}</span>;
  if (state === "saving") {
    return (
      <span className="flex items-center gap-1.5">
        <span className="inline-block size-3 animate-spin rounded-full border-2 border-gray-300 border-t-primary" />
        Сохраняем
      </span>
    );
  }
  if (state === "error") {
    return <span className="text-red-500">Не сохранилось</span>;
  }
  // «Сохранено» — пока экран и сервер совпадают. Набранное поверх сохранения
  // возвращает отметку к обещанию сохранить, а не оставляет галочку над
  // неотправленным текстом.
  if (state === "saved" && !dirty) {
    return (
      <span className="flex items-center gap-1.5">
        <Icon name="check" className="text-base text-green-600" />
        Сохранено {ago}
      </span>
    );
  }
  return <span>Черновик сохраняется сам</span>;
}

/**
 * Панель над клавиатурой, пока пишут: вставка, частые блоки и начертание.
 *
 * «Раздел» и «Список» превращают абзац, в котором стоит каретка, а не
 * вставляют новый блок: написали строку — сделали её заголовком, как в
 * заметках телефона. Повторное нажатие возвращает абзац.
 *
 * `pointerdown` гасится, чтобы кнопка не забирала фокус у текста: иначе
 * клавиатура пряталась бы на каждом «Ж», а начертание применялось к пустоте.
 */
function TypingBar({
  onAdd,
  onPhoto,
  onHeading,
  onList,
  onActions,
}: {
  onAdd: () => void;
  onPhoto: () => void;
  onHeading: () => void;
  onList: () => void;
  onActions?: () => void;
}) {
  const key =
    "flex size-11 shrink-0 items-center justify-center rounded-[10px] text-neutral-text active:bg-[#eef1f4] dark:text-white dark:active:bg-gray-700";
  const keep = (event: React.PointerEvent) => event.preventDefault();
  return (
    <div role="toolbar" aria-label="Блоки и оформление" className="flex h-[52px] items-center gap-0.5">
      <button
        type="button"
        onPointerDown={keep}
        onClick={onAdd}
        aria-label="Вставить блок"
        className="flex size-11 shrink-0 items-center justify-center rounded-[10px] bg-primary-dark text-white"
      >
        <Icon name="add" className="text-[22px]" />
      </button>
      <button type="button" onPointerDown={keep} onClick={onPhoto} aria-label="Фото" className={key}>
        <Icon name="image" className="text-[22px]" />
      </button>
      <button type="button" onPointerDown={keep} onClick={onHeading} aria-label="Сделать разделом" className={`${key} text-base font-bold`}>
        H
      </button>
      <button type="button" onPointerDown={keep} onClick={onList} aria-label="Сделать списком" className={key}>
        <Icon name={BLOCK_META.list.icon} className="text-[22px]" />
      </button>
      <span className="mx-0.5 h-6 w-px shrink-0 bg-gray-200 dark:bg-gray-700" />
      <button
        type="button"
        onPointerDown={keep}
        onClick={() => document.execCommand("bold")}
        aria-label="Жирный"
        className={`${key} w-10 text-[17px] font-bold`}
      >
        Ж
      </button>
      <button
        type="button"
        onPointerDown={keep}
        onClick={() => document.execCommand("italic")}
        aria-label="Курсив"
        className={`${key} w-10 text-[17px] italic`}
      >
        К
      </button>
      <span className="flex-1" />
      <button
        type="button"
        onPointerDown={keep}
        onClick={onActions}
        disabled={!onActions}
        aria-label="Действия с блоком"
        className={`${key} disabled:opacity-30`}
      >
        <Icon name="more_horiz" className="text-[22px]" />
      </button>
    </div>
  );
}

/**
 * Действия с выбранным блоком — на месте панели набора, а не под блоком:
 * текст статьи не сдвигается, когда блок выбирают.
 */
function BlockActions({
  block,
  position,
  total,
  onMove,
  onSecondary,
  onDuplicate,
  onRemove,
  onDone,
  onPickMany,
}: {
  block: ArticleBlock;
  position: number;
  total: number;
  onMove: (direction: -1 | 1) => void;
  /** «Вид» у текстового блока, «Изменить» у остальных. */
  onSecondary: () => void;
  onDuplicate: () => void;
  onRemove: () => void;
  onDone: () => void;
  /** Перейти к выбору нескольких блоков касаниями. */
  onPickMany: () => void;
}) {
  const text = isTextBlock(block);
  const action =
    "flex h-14 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 rounded-[10px] text-[12px] text-neutral-text active:bg-[#eef1f4] disabled:opacity-30 dark:text-white dark:active:bg-gray-700";
  return (
    <div className="pb-1">
      <div className="flex items-center justify-between px-2 pt-1 text-[13px] text-neutral-text-secondary">
        <span className="min-w-0 truncate">
          {BLOCK_META[block.type].label} · {position} из {total}
        </span>
        <span className="flex shrink-0">
          <button type="button" onClick={onPickMany} className="h-9 px-2 text-sm font-semibold text-neutral-text dark:text-white">
            Выбрать несколько
          </button>
          <button type="button" onClick={onDone} className="h-9 px-2 text-sm font-bold text-primary-dark dark:text-primary">
            Готово
          </button>
        </span>
      </div>
      <div role="toolbar" aria-label="Действия с блоком" className="flex gap-0.5">
        <button type="button" disabled={position === 1} onClick={() => onMove(-1)} className={action}>
          <Icon name="arrow_upward" className="text-[22px]" />
          Выше
        </button>
        <button type="button" disabled={position === total} onClick={() => onMove(1)} className={action}>
          <Icon name="arrow_downward" className="text-[22px]" />
          Ниже
        </button>
        <button type="button" onClick={onSecondary} className={action}>
          <Icon name={text ? "title" : "edit"} className="text-[22px]" />
          {text ? "Вид" : "Изменить"}
        </button>
        <button type="button" onClick={onDuplicate} className={action}>
          <Icon name="content_copy" className="text-[22px]" />
          Копия
        </button>
        <button type="button" onClick={onRemove} className={`${action} text-red-600 dark:text-red-400`}>
          <Icon name="delete" className="text-[22px]" />
          Удалить
        </button>
      </div>
    </div>
  );
}

/**
 * Панель выделенных блоков: сколько выбрано и что с ними сделать разом.
 * Тёмная, как панель над выделенным текстом, — это тот же жест, только
 * над блоками.
 */
function MultiBar({
  count,
  canTurn,
  onTurn,
  onRemove,
  onClear,
}: {
  count: number;
  canTurn: boolean;
  onTurn: () => void;
  onRemove: () => void;
  onClear: () => void;
}) {
  const button =
    "flex h-10 items-center gap-1.5 rounded-lg px-3 text-sm font-semibold text-white hover:bg-white/10 active:bg-white/20";
  return (
    <div data-multibar role="toolbar" aria-label="Выделенные блоки" className="flex items-center gap-0.5">
      <span className="whitespace-nowrap px-2.5 text-sm text-white/80" aria-live="polite">
        Выбрано {count} {plural(count, "блок", "блока", "блоков")}
      </span>
      <span className="flex-1" />
      {canTurn ? (
        <button type="button" onClick={onTurn} className={button}>
          <Icon name="title" className="text-lg" />
          Вид
        </button>
      ) : null}
      <button type="button" onClick={onRemove} className={`${button} text-red-300`}>
        <Icon name="delete" className="text-lg" />
        Удалить
      </button>
      <button type="button" onClick={onClear} aria-label="Снять выделение" className={`${button} px-2.5`}>
        <Icon name="close" className="text-lg" />
      </button>
    </div>
  );
}

/**
 * Поле, растущее по содержимому. Заголовок статьи бывает в две строки, и
 * полоса прокрутки внутри поля на телефоне прячет ровно то, что набирают.
 */
const AutoTextarea = function AutoTextarea({
  ref,
  value,
  onChange,
  placeholder,
  maxLength,
  className,
}: {
  ref?: React.Ref<HTMLTextAreaElement>;
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  maxLength: number;
  className: string;
}) {
  const inner = useRef<HTMLTextAreaElement>(null);

  useLayoutEffect(() => {
    const node = inner.current;
    if (!node) return;
    node.style.height = "auto";
    node.style.height = `${node.scrollHeight}px`;
  }, [value]);

  return (
    <textarea
      ref={(node) => {
        inner.current = node;
        if (typeof ref === "function") ref(node);
        else if (ref) (ref as React.RefObject<HTMLTextAreaElement | null>).current = node;
      }}
      rows={1}
      value={value}
      maxLength={maxLength}
      placeholder={placeholder}
      onChange={(event) => onChange(event.target.value)}
      className={className}
    />
  );
};
