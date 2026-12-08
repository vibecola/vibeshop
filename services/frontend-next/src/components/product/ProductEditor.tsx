"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

// Стили пикера категорий, поповеров и баннера вариантов. Импорт живёт здесь, а
// не в globals.css: правила нужны только двум страницам редактора.
import "@/app/product-editor.css";

import { useCabinetUser } from "@/components/cabinet/CabinetUserProvider";
import { useAutoGrow } from "@/components/cabinet/useAutoGrow";
import { useMainScrolled } from "@/components/cabinet/useMainScrolled";
import { usePhone } from "@/components/cabinet/usePhone";
import { PublishButtons } from "@/components/cabinet/PublishButtons";
import { FieldError, focusField } from "@/components/cabinet/FieldError";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";
import { followFolder, placementEndpointForCompany } from "@/lib/category-placement";
import {
  createProduct,
  deleteProduct,
  attachProductImages,
  deleteProductImage,
  fetchGroupCategorySource,
  fetchGroupProducts,
  fetchProduct,
  fetchVariationAxes,
  reorderProductImages,
  stripHtml,
  toNumber,
  ungroupProduct,
  updateGroupCategory,
  updateProduct,
  uploadProductImageFile,
  type Category,
  type GroupCategorySource,
  type Product,
  type ProductPayload,
  type ProductVariantShort,
} from "@/lib/product";
import {
  cabinetProductScope,
  productHref,
  productQualityEndpoint,
  type ProductScope,
} from "@/lib/product-scope";

import {
  AttributesEditor,
  collectAttributes,
  newAttributeRow,
  type AttributeRow,
} from "./AttributesEditor";
import {
  CategoryPicker,
  findWithAncestors,
  type CategorySelection,
} from "./CategoryPicker";
import { HiddenNotice } from "@/components/cabinet/HiddenNotice";
import {
  companyHiddenReasons,
  productHiddenReasons,
  type CompanyVisibility,
  type HiddenReason,
} from "@/lib/visibility";
import { CategorySourceNote } from "./CategorySourceNote";
import { InfoPopover } from "@/components/cabinet/InfoPopover";
import { ProductQualityCard } from "./ProductQualityCard";
import { PhotoUploader, type EditorPhoto } from "./PhotoUploader";
import { kept } from "@/lib/pending-delete";
import { VariantsPanel } from "./VariantsPanel";

/**
 * Добавление и редактирование товара — порт edit-product.js (2606 строк).
 *
 * Страница одна на два режима: адрес `/add-product` и `/edit-product/{id}`
 * различаются только тем, есть ли уже товар. После первого сохранения режим
 * меняется на месте — форма не перезагружается, адрес подменяется
 * `history.replaceState`. Это не косметика: перезагрузка потеряла бы
 * несохранённые фотографии, которые как раз в этот момент уходят на сервер.
 *
 * Что здесь важно и легко сломать:
 *
 * - **Публикация — отдельный запрос в самом конце.** api-server проверяет
 *   готовность товара (есть фото, заполнены оси вариации) в момент публикации,
 *   поэтому сначала товар сохраняется черновиком, потом уезжают фотографии, и
 *   только потом приходит `is_published: true`. Иначе товар с фотографиями
 *   всё равно оставался бы в черновиках.
 * - **Сервер вправе отказать в публикации молча** — вернуть 200 и
 *   `is_published: false`. Это не ошибка, а «товар не готов», и человеку надо
 *   сказать, чего не хватает, а не показать «сохранено».
 * - **Черновик формы в localStorage.** Ключ у нового товара привязан к
 *   компании: без этого черновик всплывал бы в форме другого аккаунта.
 *
 * Форма одна и на кабинет компании, и на админку
 * (`/admin/companies/{id}/products/{id}`). Различия — адреса ручек и ссылок —
 * приезжают областью `lib/product-scope.ts`, а не флагом «я админка»: в Jinja
 * это был именно флаг, и он успел расползтись по восьми `if (isAdmin)` внутри
 * общего скрипта.
 */

const DRAFT_PREFIX = "buildshop_draft_product";

type Mode = "create" | "edit";

type Props = {
  mode: Mode;
  /** Загруженный на сервере товар — в режиме редактирования. */
  initial: Product | null;
  /** ?group_id= — создаём новый вариант в существующей группе. */
  presetGroupId: number | null;
  /**
   * ?from= — товар той же группы, с которого начинают новый вариант
   * (`lib/variant-template.ts`). Его поля встают в форму, кроме того, чем
   * варианты обязаны различаться.
   */
  template?: Product | null;
  /** Дерево категорий с сервера; `null` — грузить из браузера. */
  categories?: Category[] | null;
  /** Чей товар правим: адреса ручек и ссылок. По умолчанию кабинет компании. */
  scope?: ProductScope;
  /**
   * Карточка компании для объяснения «почему товар не видят» (NEC-412).
   * Не передана — берётся компания кабинета из `useCabinetUser`. Админке её
   * отдаёт страница: у админа в кабинетном контексте компании нет.
   */
  company?: CompanyVisibility | null;
};

type FormState = {
  name: string;
  brand: string;
  sku: string;
  price: string;
  oldPrice: string;
  description: string;
  aboutProduct: string;
  equipment: string;
  warranty: string;
  extraInfo: string;
  quantity: string;
  unit: string;
  isPublished: boolean;
  isCustom: boolean;
};

const EMPTY_FORM: FormState = {
  name: "",
  brand: "",
  sku: "",
  price: "",
  oldPrice: "",
  description: "",
  aboutProduct: "",
  equipment: "",
  warranty: "",
  extraInfo: "",
  quantity: "",
  unit: "",
  isPublished: false,
  isCustom: false,
};

function formFromProduct(p: Product): FormState {
  return {
    name: p.name || "",
    brand: p.brand || "",
    sku: p.sku || "",
    price: toNumber(p.price) != null ? String(toNumber(p.price)) : "",
    oldPrice: toNumber(p.old_price) != null ? String(toNumber(p.old_price)) : "",
    // Старое описание приходит с HTML-разметкой: поле осталось от прежнего
    // редактора, и показывать теги в textarea незачем.
    description: stripHtml(p.description || ""),
    aboutProduct: p.about_product || "",
    equipment: p.equipment || "",
    warranty: p.warranty || "",
    extraInfo: p.extra_info || "",
    quantity: toNumber(p.quantity) != null ? String(toNumber(p.quantity)) : "",
    unit: p.unit || "",
    isPublished: p.is_published !== false,
    isCustom: !!p.is_custom,
  };
}

function attrsFromProduct(p: Product): AttributeRow[] {
  return [...(p.attributes ?? [])]
    .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0))
    .map((a) => newAttributeRow(a.attribute_name, a.display_value));
}

/**
 * Отпечаток состояния формы: по нему гаснут «Сохранить» и «Отмена».
 *
 * Функция чистая и живёт снаружи компонента не для красоты. Сохранение меняет
 * состояние по ходу дела — загруженные фотографии получают настоящие `id`
 * вместо `new:blob:…`, — и снимать отпечаток из замыкания обработчика нельзя:
 * он взят до загрузки и разойдётся с тем, что осталось на экране. Кнопка тогда
 * загорается сразу после успешного сохранения, будто ничего не сохранилось.
 */
function makeSignature(state: {
  form: FormState;
  attrs: AttributeRow[];
  photos: EditorPhoto[];
  axes: string[];
  categoryId: number | null;
}): string {
  return JSON.stringify({
    form: state.form,
    attrs: collectAttributes(state.attrs),
    attrOrder: state.attrs.map((a) => a.name.trim()).filter(Boolean),
    // Серые (помеченные к удалению) в снимок не входят: удалённое сохранённое
    // фото — изменение, добавленный и тут же удалённый файл — нет.
    photos: kept(state.photos).map((p) => p.id ?? `new:${p.url}`),
    axes: [...state.axes].sort(),
    categoryId: state.categoryId,
  });
}

/**
 * Форма нового варианта, заполненная полями соседа по группе.
 *
 * Не копируется то, что у варианта своё: артикул (он называет именно этот
 * товар), значения признаков различия (краска 5 л, скопированная с 1 л,
 * получила бы «Объём: 1 л») и фотографии. Сами строки признаков остаются
 * пустыми на своих местах: без значения вариант не опубликуется, и пустая
 * строка показывает, что заполнить. Публикация тоже не копируется: без
 * фотографий сервер новый товар всё равно не выпустит.
 */
function variantFormFrom(p: Product): FormState {
  return { ...formFromProduct(p), sku: "", isPublished: false };
}

function variantAttrsFrom(p: Product): AttributeRow[] {
  const axes = new Set(
    (p.attributes ?? []).filter((a) => a.is_variation_axis).map((a) => a.attribute_name),
  );
  return attrsFromProduct(p).map((row) =>
    axes.has(row.name) ? { ...row, value: "" } : row,
  );
}

function photosFromProduct(p: Product): EditorPhoto[] {
  return [...(p.images ?? [])]
    .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0))
    .map((img) => ({ id: img.id, url: img.image_url }));
}

export function ProductEditor({
  mode,
  initial,
  presetGroupId,
  template = null,
  categories,
  scope = cabinetProductScope(),
  company: companyProp,
}: Props) {
  // Образец значим только для нового товара: у существующего поля свои.
  const variantOf = initial ? null : template;
  const toast = useToast();
  const confirm = useConfirm();
  const { company, track } = useCabinetUser();
  const visibilityCompany = companyProp !== undefined ? companyProp : company;

  const [isEdit, setIsEdit] = useState(mode === "edit");
  const [productId, setProductId] = useState<number | null>(initial?.id ?? null);
  const [form, setForm] = useState<FormState>(() =>
    initial ? formFromProduct(initial) : variantOf ? variantFormFrom(variantOf) : EMPTY_FORM,
  );
  const [photos, setPhotos] = useState<EditorPhoto[]>(initial ? photosFromProduct(initial) : []);
  const [attrs, setAttrs] = useState<AttributeRow[]>(() =>
    initial ? attrsFromProduct(initial) : variantOf ? variantAttrsFrom(variantOf) : [],
  );
  const [categoryId, setCategoryId] = useState<number | null>(initial?.category_id ?? null);
  // Кто поставил категорию группе: папка выгрузки или человек. `null` — не знаем
  // (новый товар, ответ не пришёл), тогда подписи нет.
  const [categorySource, setCategorySource] = useState<GroupCategorySource | null>(null);
  const [followingFolder, setFollowingFolder] = useState(false);
  const [openPickerSignal, setOpenPickerSignal] = useState(0);

  const [groupId, setGroupId] = useState<number | null>(
    initial?.product_group_id ?? presetGroupId ?? null,
  );
  const [variants, setVariants] = useState<ProductVariantShort[]>(initial?.variants ?? []);
  const [axes, setAxes] = useState<string[]>(
    ((initial ?? variantOf)?.attributes ?? [])
      .filter((a) => a.is_variation_axis)
      .map((a) => a.attribute_name),
  );

  const [saving, setSaving] = useState<string | null>(null);
  /**
   * Ошибки полей, которые сохранение проверяет само: название и категория.
   * Живут под полем, а не в тосте: тост гас через четыре секунды, поле
   * оставалось таким же, как соседние, и на длинной форме телефона его
   * приходилось искать. Снимаются первым же изменением поля.
   */
  const [fieldErrors, setFieldErrors] = useState<{ name?: string; category?: string }>({});
  const [draftRestored, setDraftRestored] = useState(false);
  // Счётчик удачных сохранений: по нему карточка балла перечитывает пересчёт.
  const [savedCount, setSavedCount] = useState(0);

  /**
   * Полоса на телефоне одна на оба состояния: пока страница не прокручена, это
   * обычная ссылка «Все товары» под краем экрана; уехал заголовок — та же
   * полоса липнет к верху, получает фон и берёт в себя название товара со
   * значком состояния. Двумя полосами это разъехалось бы на первой же правке
   * отступа, как и на `/products`.
   *
   * Сигналов при этом два, и путать их нельзя:
   *
   *  • **фон** — как только под полосу что-то поехало (`useMainScrolled`).
   *    Пока фона нет, заголовок проезжает под прозрачной полосой и печатается
   *    поверх ссылки «Все товары» буквой на букву;
   *  • **название** — только когда заголовок ушёл совсем (`headerGone`), иначе
   *    имя товара стояло бы на экране дважды в шестидесяти пикселях друг от
   *    друга.
   *
   * Порог второго — замер, а не число: числом это была бы высота полосы,
   * записанная второй раз рядом с CSS.
   */
  const scrolled = useMainScrolled();
  // На телефоне фото стоят в форме сразу за описанием, на широком экране —
  // в правой колонке. Это перенос узла, а не показ и скрытие: две копии
  // загрузчика означали бы два места, куда кладут одни и те же файлы.
  const phone = usePhone();
  const legacyDescriptionRef = useAutoGrow(form.description);
  const topbarRef = useRef<HTMLDivElement>(null);
  const headerEndRef = useRef<HTMLDivElement>(null);
  const [headerGone, setHeaderGone] = useState(false);

  useEffect(() => {
    const sentinel = headerEndRef.current;
    const bar = topbarRef.current;
    if (!sentinel || !bar) return;
    // Куда полоса встанет, прилипнув: верх области прокрутки плюс её
    // собственная высота. Верх области прокрутки — это верх `<main>`: верхнюю
    // безопасную зону держит колонка вокруг него, а не он сам (см.
    // `CabinetChrome`), поэтому прибавлять к замеру больше нечего.
    const main = bar.closest("main");
    const mainTop = main?.getBoundingClientRect().top ?? 0;
    const top = Math.round(mainTop + bar.getBoundingClientRect().height);
    const observer = new IntersectionObserver(
      ([entry]) => setHeaderGone(!entry.isIntersecting),
      { rootMargin: `-${top}px 0px 0px 0px` },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, []);

  /** Снимок сохранённого состояния: по нему считаются изменения и делается откат. */
  const savedRef = useRef<Product | null>(initial);

  useEffect(() => {
    if (!initial || !groupId) {
      setCategorySource(null);
      return;
    }
    let stopped = false;
    void fetchGroupCategorySource(groupId).then((info) => {
      if (!stopped) setCategorySource(info);
    });
    return () => {
      stopped = true;
    };
  }, [initial, groupId]);

  async function followFolderCategory() {
    const group = savedRef.current?.product_group_id ?? groupId;
    if (!group) return;
    const ok = await confirm({
      title: "Брать категорию из выгрузки?",
      message:
        "Товар переедет туда, куда ведёт папка его выгрузки. Если у папки нет полки, товар уйдёт с витрины.",
      confirmLabel: "Брать из выгрузки",
      icon: "sync",
    });
    if (!ok) return;
    // Страница перезагрузится: несохранённое на ней пропадёт, и об этом
    // спрашивает общая защита, а не окно браузера.
    if (!(await guard.confirmLeave())) return;
    setFollowingFolder(true);
    try {
      await followFolder(placementEndpointForCompany(scope.companyId), [group]);
      toast("Товар снова берёт категорию из выгрузки. Обновляем страницу.");
      window.location.reload();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Не удалось вернуть товар к папке.", "error");
      setFollowingFolder(false);
    }
  }
  const [signature, setSignature] = useState(() => "");

  const currentSignature = useMemo(
    () => makeSignature({ form, attrs, photos, axes, categoryId }),
    [form, attrs, photos, axes, categoryId],
  );

  // Снимок берётся один раз на смонтированные данные. Считать его в рендере
  // нельзя: он должен обновляться только после сохранения или отката.
  useEffect(() => {
    if (signature === "") setSignature(currentSignature);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /**
   * Пересъёмка снимка, когда форму поменял сервер, а не человек.
   *
   * Оси вариаций приезжают отдельным запросом уже после монтирования, и
   * `setAxes` вместе с досыпанной пустой строкой характеристики меняет
   * подпись. Снимок к этому моменту снят, поэтому карточка открывалась с
   * «Есть несохранённые изменения» и активной кнопкой сохранения, хотя человек
   * ничего не трогал: сравнивались состояние ДО загрузки осей и ПОСЛЕ неё.
   *
   * Оси — часть сохранённого товара, значит их приезд обязан двигать снимок
   * вместе с формой. Флаг ставит только та загрузка; на действия человека он
   * не поднимается никогда.
   */
  const rebaseRef = useRef(false);
  useEffect(() => {
    if (!rebaseRef.current) return;
    rebaseRef.current = false;
    setSignature(currentSignature);
  }, [currentSignature]);

  const hasContent =
    !!form.name.trim() ||
    !!form.sku.trim() ||
    !!form.price.trim() ||
    !!form.oldPrice.trim() ||
    !!form.aboutProduct.trim() ||
    !!form.equipment.trim() ||
    !!form.warranty.trim() ||
    !!form.extraInfo.trim() ||
    !!form.brand.trim() ||
    !!form.quantity.trim() ||
    categoryId != null ||
    kept(photos).length > 0;

  // У нового товара кнопки активны всегда: сравнивать не с чем, а «Создать
  // товар» на неактивной кнопке выглядит как поломка.
  const changed = isEdit ? currentSignature !== signature : true;
  // Форма, заполненная образцом, ещё не набрана человеком: уход с неё ничего
  // не теряет, и черновиком её сохранять незачем, пока её не тронули.
  const typed = variantOf ? signature !== "" && currentSignature !== signature : hasContent;
  const shouldWarnBeforeLeave = isEdit ? changed : typed;

  /* ─── Черновик формы в localStorage ──────────────────────────────────── */

  /**
   * Чья форма: этим ключом черновик нового товара отделён от чужого.
   *
   * У кабинета компанию знает сессия, у админки — адрес, и берётся она оттуда
   * же, откуда её берёт сервер. В Jinja этого не было: админский скрипт читал
   * `window.__currentCompany__`, которого у админа нет, ключ выходил `null` и
   * черновик не сохранялся вовсе.
   */
  const draftCompanyId = scope.companyId ?? company?.id ?? null;

  const draftKey = useCallback((): string | null => {
    if (productId) return `${DRAFT_PREFIX}_${productId}`;
    return draftCompanyId ? `${DRAFT_PREFIX}_new_${draftCompanyId}` : null;
  }, [productId, draftCompanyId]);

  const newDraftKey = useCallback(
    (): string | null => (draftCompanyId ? `${DRAFT_PREFIX}_new_${draftCompanyId}` : null),
    [draftCompanyId],
  );

  const clearDraft = useCallback(() => {
    [draftKey(), newDraftKey()].forEach((key) => {
      if (!key) return;
      try {
        localStorage.removeItem(key);
      } catch {
        /* приватный режим — черновик просто не сохраняется */
      }
    });
  }, [draftKey, newDraftKey]);

  // Восстановление черновика — только для нового товара. В режиме
  // редактирования черновик подменял бы данные с сервера, а они свежее.
  //
  // Вариант с образцом черновик не поднимает: черновик нового товара один на
  // компанию, и поверх полей образца он вписал бы чужой товар.
  useEffect(() => {
    if (isEdit || draftRestored || variantOf) return;
    const key = draftKey();
    if (!key) return;
    setDraftRestored(true);
    try {
      const raw = localStorage.getItem(key);
      if (!raw) return;
      const d = JSON.parse(raw) as Partial<FormState> & { categoryId?: number | null };
      const restored: Partial<FormState> = {};
      (Object.keys(EMPTY_FORM) as (keyof FormState)[]).forEach((field) => {
        const val = d[field];
        if (typeof val === "string" && val) (restored as Record<string, string>)[field] = val;
      });
      if (Object.keys(restored).length === 0 && d.categoryId == null) return;
      setForm((f) => ({ ...f, ...restored }));
      if (d.categoryId != null) setCategoryId(d.categoryId);
      toast("Восстановлен несохранённый черновик", "info");
    } catch {
      /* испорченный черновик просто игнорируем */
    }
  }, [isEdit, draftRestored, draftKey, toast, variantOf]);

  useEffect(() => {
    if (!variantOf) return;
    toast("Форма заполнена по соседнему товару группы. Впишите, чем отличается новый.", "info");
    // Один раз на открытие формы.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const [hasStoredDraft, setHasStoredDraft] = useState(false);

  useEffect(() => {
    const key = draftKey();
    if (!key) return;
    if (isEdit || !typed) return;
    const timer = setTimeout(() => {
      try {
        localStorage.setItem(key, JSON.stringify({ ...form, categoryId }));
        setHasStoredDraft(true);
      } catch {
        /* приватный режим */
      }
    }, 150);
    return () => clearTimeout(timer);
  }, [form, categoryId, isEdit, typed, draftKey]);

  // Черновик режима редактирования не переживает уход со страницы: он нужен
  // только внутри сессии правки, а всплыв в следующий заход — подменил бы
  // данные, которые тем временем поменял кто-то другой.
  useEffect(() => {
    if (!isEdit) return;
    const onHide = () => clearDraft();
    window.addEventListener("pagehide", onHide);
    return () => window.removeEventListener("pagehide", onHide);
  }, [isEdit, clearDraft]);

  /* ─── Группа вариантов ───────────────────────────────────────────────── */

  useEffect(() => {
    if (!groupId) return;
    let alive = true;
    (async () => {
      const [axesFromApi, groupProducts] = await Promise.all([
        fetchVariationAxes(groupId),
        // В режиме редактирования варианты уже приехали с товаром; отдельный
        // запрос нужен только когда мы создаём новый вариант группы.
        initial ? Promise.resolve<ProductVariantShort[] | null>(null) : fetchGroupProducts(groupId),
      ]);
      if (!alive) return;
      const names = axesFromApi.map((a) => a.attribute_name);
      if (names.length) {
        // Это правка сервера, а не человека: снимок обязан поехать за ней.
        rebaseRef.current = true;
        setAxes(names);
        // Ось, которой нет в характеристиках, добавляем пустой строкой: без
        // значения товар не опубликуется, а причина иначе не видна.
        setAttrs((rows) => {
          const known = new Set(rows.map((r) => r.name.trim()));
          const missing = names.filter((n) => !known.has(n)).map((n) => newAttributeRow(n, ""));
          return missing.length ? [...missing, ...rows] : rows;
        });
      }
      if (groupProducts) setVariants(groupProducts);
    })();
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [groupId]);

  const refreshVariants = useCallback(async () => {
    if (!groupId) return;
    const fresh = await fetchGroupProducts(groupId);
    setVariants(fresh);
  }, [groupId]);

  /* ─── Уход со страницы с несохранёнными изменениями ──────────────────── */

  // Вопрос задаёт общая защита кабинета: своя шторка на ссылки, кнопки и
  // «Назад» внутри приложения, окно браузера только на закрытие вкладки.
  const guard = useUnsavedGuard(shouldWarnBeforeLeave);

  /* ─── Сохранение ─────────────────────────────────────────────────────── */

  const buildPayload = (publishNow: boolean): ProductPayload => ({
    name: form.name.trim(),
    brand: form.brand.trim() || null,
    sku: form.sku.trim(),
    price: parseFloat(form.price) || 0,
    old_price: form.oldPrice ? parseFloat(form.oldPrice) : null,
    description: form.description || "",
    about_product: form.aboutProduct || null,
    equipment: form.equipment || null,
    warranty: form.warranty || null,
    extra_info: form.extraInfo || null,
    quantity: form.quantity !== "" ? parseFloat(form.quantity) : null,
    unit: form.unit.trim(),
    is_published: publishNow,
    is_custom: form.isCustom,
  });

  /**
   * `publishAs` — ответ кнопки сохранения на вопрос «показывать ли
   * покупателям» (`PublishButtons`): отдельного выбора состояния в форме нет.
   * Значение передаётся аргументом, а не через `setForm` перед вызовом:
   * состояние обновляется асинхронно, и сохранение уехало бы с прежним
   * статусом.
   */
  const save = async (publishAs: boolean) => {
    const name = form.name.trim();
    if (!name) {
      setFieldErrors({ name: "Введите название товара" });
      focusField("product-name");
      return;
    }
    if (!isEdit && !presetGroupId && !categoryId) {
      setFieldErrors({ category: "Выберите категорию товара" });
      setOpenPickerSignal((n) => n + 1);
      return;
    }
    setFieldErrors({});

    // Фото грузятся сразу при выборе, а привязываются здесь. Сохранять раньше,
    // чем они доехали, нечего: товар ушёл бы без части фото (а то и
    // опубликовался бы с одной обложкой), а человек думал бы, что сохранил всё.
    const shownPhotos = kept(photos);
    if (shownPhotos.some((photo) => photo.uploading)) {
      toast("Подождите, фото ещё загружаются", "warning");
      return;
    }
    if (shownPhotos.some((photo) => photo.file && !photo.uploaded)) {
      toast("Не все фото загрузились: нажмите «Повторить» на фото или удалите его", "error");
      return;
    }

    // Ноль в цене и публикация несовместимы — api-server такой товар не
    // опубликует. Спрашиваем заранее, чтобы «сохранил, а он в черновиках» не
    // стало сюрпризом.
    let wantsPublish = publishAs;
    // Поле формы идёт за выбором: по нему считается отпечаток, и без этого
    // после удачного сохранения форма числилась бы изменённой.
    if (publishAs !== form.isPublished) {
      setForm((f) => ({ ...f, isPublished: publishAs }));
    }
    if (wantsPublish && (parseFloat(form.price) || 0) === 0) {
      const ok = await confirm({
        title: "Цена не указана",
        message:
          "Товар с нулевой ценой нельзя опубликовать. При сохранении он будет переведён в черновик.",
        confirmLabel: "Сохранить как черновик",
        icon: "sell",
      });
      if (!ok) return;
      wantsPublish = false;
      setForm((f) => ({ ...f, isPublished: false }));
    }

    // Чем сохранение закончится для галочки «Опубликован»: сервер вправе
    // отказать в публикации, и тогда форма переключается в черновик. Итоговый
    // снимок должен учитывать именно этот, уже исправленный, вид формы.
    let finalPublished = wantsPublish;
    const wasNew = !isEdit;
    const saved = savedRef.current;
    const tryingToPublish = wantsPublish && (wasNew || saved?.is_published === false);
    // Публикацию всегда откладываем на отдельный запрос в конце.
    const payload = buildPayload(tryingToPublish ? false : wantsPublish);
    const attributes = collectAttributes(attrs);

    setSaving("Сохранение...");
    try {
      let id = productId;

      if (!isEdit) {
        payload.attributes = attributes;
        if (presetGroupId) {
          payload.product_group_id = presetGroupId;
        } else {
          payload.category_id = categoryId;
          if (axes.length) payload.variation_axis_attributes = axes;
        }
        const created = await createProduct(payload, scope);
        id = created.id;
        setProductId(created.id);
        setIsEdit(true);
        setGroupId(created.product_group_id ?? null);
        setVariants(created.variants ?? []);
        savedRef.current = created;
        // Адрес меняем без перезагрузки: форма уже держит несохранённые фото.
        window.history.replaceState(null, "", productHref(scope, created.id));
        document.title = scope.editDocumentTitle;
      } else if (id) {
        const body: Partial<ProductPayload> = { ...payload, attributes };
        if (axes.length || saved) body.variation_axis_attributes = axes;
        const updated = await updateProduct(id, body);
        savedRef.current = updated;
        // Сервер вправе не опубликовать товар, вернув 200: не готов.
        if (payload.is_published && updated.is_published === false) {
          finalPublished = false;
          setForm((f) => ({ ...f, isPublished: false }));
          toast(notReadyMessage(updated), "warning");
        }
      }

      if (!id) throw new Error("Товар не сохранён");

      // Удаления применяем до привязки новых фото: место в лимите 8 фото
      // освобождается раньше, чем занимается. Серые плитки уходят из формы
      // здесь же; новое фото, помеченное к удалению, просто не привязывается
      // (его файл в бакете подберёт cleanup_orphan_s3).
      for (const photo of photos) {
        if (!photo.deleted) continue;
        if (photo.id) await deleteProductImage(id, photo.id);
        if (photo.url.startsWith("blob:")) URL.revokeObjectURL(photo.url);
      }
      const live = kept(photos);
      setPhotos(live);

      // Файлы уже в бакете (загрузились при выборе): здесь их адреса одним
      // запросом привязываются к товару. Порядок применяется ниже, по `id`,
      // которые вернул сервер.
      const fresh = live.filter((p) => p.file && p.uploaded);
      let uploaded = live;
      if (fresh.length) {
        const images = await attachProductImages(
          id,
          fresh.map((photo) => photo.uploaded as NonNullable<EditorPhoto["uploaded"]>),
        );
        const attached = new Map<File, EditorPhoto>();
        fresh.forEach((photo, index) => {
          const image = images[index];
          attached.set(photo.file as File, { id: image.id, url: image.image_url });
          if (photo.url.startsWith("blob:")) URL.revokeObjectURL(photo.url);
        });
        uploaded = live.map((p) => (p.file ? (attached.get(p.file) ?? p) : p));
        setPhotos(uploaded);
      }

      const stored = uploaded.filter((p) => p.id);
      if (stored.length) {
        await reorderProductImages(
          id,
          stored.map((p, idx) => ({ id: p.id!, sort_order: idx })),
        );
      }

      // Категория принадлежит группе, а не товару.
      const groupForCategory = savedRef.current?.product_group_id ?? groupId;
      if (isEdit && categoryId && categoryId !== saved?.category_id && groupForCategory) {
        await updateGroupCategory(groupForCategory, categoryId);
        if (savedRef.current) savedRef.current.category_id = categoryId;
        // Сервер пометил выбор человеческим: импорт его больше не меняет.
        setCategorySource((prev) => (prev ? { ...prev, category_source: "manual" } : prev));
      }

      let published = false;
      if (tryingToPublish) {
        const result = await updateProduct(id, { is_published: true });
        savedRef.current = result;
        if (result.is_published === false) {
          finalPublished = false;
          setForm((f) => ({ ...f, isPublished: false }));
          toast(notReadyMessage(result), "warning");
        } else {
          published = true;
          track("product_published");
        }
      }

      clearDraft();
      setHasStoredDraft(false);
      if (!tryingToPublish || published) {
        toast(wasNew ? "Товар создан" : "Товар сохранён", "success");
      }
      // Снимок берём от состояния, которое осталось на экране после
      // сохранения, а не от ответа сервера: поля формы и есть то, что человек
      // видит, и кнопки должны погаснуть именно по ним. `uploaded` здесь важнее
      // всего — у только что загруженных фотографий уже настоящие id, и снимок
      // с `new:blob:…` разошёлся бы с формой ровно в момент успеха.
      setSignature(
        makeSignature({
          form: { ...form, isPublished: finalPublished },
          attrs,
          photos: uploaded,
          axes,
          categoryId,
        }),
      );
      setSavedCount((n) => n + 1);
    } catch (err) {
      toast((err as Error).message || "Ошибка сохранения", "error");
    } finally {
      setSaving(null);
    }
  };

  const reset = () => {
    const saved = savedRef.current;
    if (!isEdit || !saved) {
      void guard.request(scope.listHref);
      return;
    }
    photos.filter((p) => p.file).forEach((p) => URL.revokeObjectURL(p.url));
    setForm(formFromProduct(saved));
    setPhotos(photosFromProduct(saved));
    setAttrs(attrsFromProduct(saved));
    setCategoryId(saved.category_id ?? null);
    setAxes((saved.attributes ?? []).filter((a) => a.is_variation_axis).map((a) => a.attribute_name));
    clearDraft();
    toast("Изменения отменены", "info");
    // Сигнатуру пересчитает эффект ниже — состояние обновляется асинхронно.
    setSignature("");
  };

  // После отката состояние уже новое: снимаем с него сигнатуру.
  useEffect(() => {
    if (signature === "") setSignature(currentSignature);
  }, [signature, currentSignature]);

  const removeProduct = async () => {
    if (!productId) return;
    const ok = await confirm({
      title: "Удалить товар?",
      message: "Товар и его фотографии исчезнут из каталога. Отменить нельзя.",
      confirmLabel: "Удалить",
      danger: true,
      icon: "delete",
    });
    if (!ok) return;
    try {
      await deleteProduct(productId);
      clearDraft();
      guard.leave(scope.listHref);
    } catch (err) {
      toast((err as Error).message || "Ошибка при удалении", "error");
    }
  };

  const detachFromGroup = async () => {
    if (!productId) return;
    try {
      await ungroupProduct(productId);
      const fresh = await fetchProduct(productId, scope).catch(() => null);
      setGroupId(fresh?.product_group_id ?? null);
      setVariants(fresh?.variants ?? []);
      toast("Товар откреплён от группы", "success");
    } catch (err) {
      toast((err as Error).message || "Не удалось открепить товар", "error");
    }
  };

  const toggleAxis = (name: string) => {
    setAxes((prev) => (prev.includes(name) ? prev.filter((n) => n !== name) : [...prev, name]));
  };
  const axisNames = useMemo(() => new Set(axes), [axes]);

  const onCategorySelect = (selection: CategorySelection) => setCategoryId(selection.id);
  const onCategoryClear = () => setCategoryId(null);

  const patch = (next: Partial<FormState>) => setForm((f) => ({ ...f, ...next }));

  const busy = saving !== null;
  const inputCls =
    "focus:border-primary focus:ring-primary w-full rounded-lg border border-[#d1d5db] bg-white px-4 py-2.5 text-[#111418] transition-colors placeholder-[#9ca3af] focus:ring-1 dark:border-gray-600 dark:bg-gray-800 dark:text-white";
  const labelCls = "mb-2 block text-sm font-semibold text-[#111418] dark:text-gray-200";

  const heading = form.name.trim() || (isEdit ? "Товар без названия" : "Новый товар");

  /**
   * Почему опубликованный товар не видят покупатели (NEC-412).
   *
   * Считается от СОХРАНЁННОГО товара, а не от формы: объяснение говорит о том,
   * что сейчас в каталоге. Выбранная, но не сохранённая категория товар ещё
   * никуда не поставила. Причины товара идут первыми: их можно исправить прямо
   * здесь, а причины компании живут в профиле.
   */
  const savedProduct = savedRef.current;
  // Опубликован ли товар на сервере: от этого, а не от формы, зависят подписи
  // кнопок сохранения и плашка состояния.
  const savedPublished = isEdit && savedProduct?.is_published === true;
  const savedCategoryId = savedProduct?.category_id ?? null;
  const savedCategory =
    savedCategoryId !== null && categories
      ? findWithAncestors(categories, savedCategoryId)
      : null;
  const hiddenReasons: HiddenReason[] =
    isEdit && savedProduct?.is_published === true
      ? [
          ...productHiddenReasons({
            categoryId: savedCategoryId,
            categoryVerified: savedCategory ? savedCategory.node.is_verified !== false : null,
          }),
          ...companyHiddenReasons(visibilityCompany ?? null),
        ]
      : [];
  const openCategoryPicker = () => setOpenPickerSignal((n) => n + 1);

  return (
    <div className="w-full flex-1 px-4 pt-6 pb-0 md:px-8 md:pb-6">
      <div className="mx-auto flex max-w-page-wide flex-col gap-6">
        {/* Одна полоса на оба состояния: ссылка назад до прокрутки, шапка с
            названием после неё. Липкая она на любой ширине: на широком экране
            в ней стоит сохранение, и долистав до характеристик, человек не
            должен возвращаться наверх за кнопкой. Сверху, а не снизу, как на
            телефоне: там полосу выбирает большой палец, здесь — взгляд, а он
            на мониторе живёт в верхней половине, рядом с названием.

            Полоса — прямой ребёнок колонки страницы, а не блока заголовка:
            `sticky` не выходит за пределы своего родителя, и вложенная в
            заголовок она уезжала вместе с ним ровно в тот момент, когда
            обязана была прилипнуть. */}
        <div
          ref={topbarRef}
          className={`sticky top-0 z-30 -mx-4 flex h-[52px] items-center gap-2.5 px-4 transition-colors md:-mx-8 md:h-16 md:gap-3 md:px-8 ${
            scrolled
              ? "border-b border-[#e5e7eb] bg-white/92 backdrop-blur dark:border-gray-700 dark:bg-[#101922]/92"
              : "border-b border-transparent"
          }`}
        >
          <a
            href={scope.listHref}
            aria-label="Все товары"
            className="hover:text-primary flex shrink-0 items-center gap-1 text-sm text-[#6b7280] transition-colors"
          >
            <span className="material-symbols-outlined" style={{ fontSize: 18 }}>
              arrow_back
            </span>
            <span className={headerGone ? "hidden md:inline" : ""}>Все товары</span>
          </a>
          <span
            className={`min-w-0 flex-1 truncate text-sm font-bold text-[#111418] dark:text-white ${
              headerGone ? "" : "hidden"
            }`}
          >
            {heading}
          </span>
          {/* Плашка говорит о сохранённом товаре, а не о форме. На широком
              экране её нет: там состояние называют сами кнопки рядом. */}
          <span
            className={`shrink-0 rounded-full px-2 py-[3px] text-[10px] font-bold md:hidden ${
              savedPublished
                ? "bg-primary/10 text-primary"
                : "bg-amber-100 text-amber-700"
            } ${headerGone && isEdit && !changed ? "" : "hidden"}`}
          >
            {savedPublished ? (hiddenReasons.length ? "НЕ ВИДЕН" : "ОПУБЛИКОВАН") : "ЧЕРНОВИК"}
          </span>

          {/* Пока есть несохранённое, плашка состояния уступает место откату:
              она показывает СОХРАНЁННОЕ состояние, то есть мид-правкой врёт про
              то, что на экране, а сказать это же берутся две кнопки внизу.
              Вчетвером в 390px они всё равно не помещаются.

              Откат стоит здесь, а не под формой и не в нижней полосе.
              Внизу живёт сохранение, и «Отменить» рядом с «Опубликовать»
              читалось бы на узкой полосе как равный по весу выбор. Под формой
              его не видно вовсе: чтобы отказаться от правки, приходилось
              долистать до конца. Полоса же липкая — она на экране всегда.
              Появляется только когда откатывать есть что. */}
          <div className="ml-auto flex shrink-0 items-center gap-3">
            {isEdit && changed ? (
              <button
                type="button"
                onClick={reset}
                disabled={busy}
                className="flex shrink-0 items-center gap-1 rounded-lg border border-[#d1d5db] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#6b7280] transition-colors hover:bg-gray-50 disabled:opacity-40 md:h-10 md:gap-1.5 md:px-4 md:text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-gray-400 dark:hover:bg-gray-700"
              >
                <span className="material-symbols-outlined" style={{ fontSize: 16 }}>
                  undo
                </span>
                Отменить
              </button>
            ) : null}

            {/* Сохранение широкого экрана. На телефоне оно в полосе внизу, под
                пальцем; здесь — рядом с названием, куда смотрят. Набор и
                подписи те же: их держит `PublishButtons`. */}
            <div className="hidden items-center gap-3 md:flex">
              <PublishButtons
                layout="header"
                savedOnServer={isEdit}
                savedPublished={savedPublished}
                dirty={changed}
                busy={busy}
                progress={saving}
                onSave={save}
              />
            </div>
          </div>
        </div>

        <div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h1 className="text-2xl font-bold tracking-tight text-[#111418] md:text-3xl dark:text-white">
              {heading}
            </h1>
            {isEdit && form.sku && (
              <span className="rounded bg-gray-100 px-2 py-1 font-mono text-xs font-bold text-[#6b7280] dark:bg-gray-800">
                {form.sku}
              </span>
            )}
          </div>
          <p className="mt-1 text-sm text-[#6b7280] dark:text-gray-400">
            {!isEdit
              ? "Черновик сохраняется сам, пока вы заполняете"
              : changed
                ? "Есть несохранённые изменения"
                : "Все изменения сохранены"}
          </p>
          {/* Метка конца заголовка: по ней полоса наверху понимает, что пора
              подобрать название под себя. */}
          <div ref={headerEndRef} aria-hidden="true" className="h-px" />
        </div>

        {/* Сразу под заголовком: причину, по которой товар не виден, читают
            раньше формы, иначе правка полей её не исправит. */}
        <HiddenNotice
          title="Покупатели не видят этот товар"
          lead="Товар опубликован, но в каталог не попадает."
          items={hiddenReasons.map((reason) => ({
            reason,
            href: reason === "company_hidden" || reason === "no_city" ? scope.profileHref : undefined,
            onAction:
              reason === "no_category" || reason === "category_pending"
                ? openCategoryPicker
                : undefined,
          }))}
        />

        {/* Балл заполненности и его причины — только там, где область знает
            ручку, то есть в админке. У нового товара балла нет; после первого
            сохранения карточка появится на месте вместе со сменой режима. */}
        {isEdit && productId !== null && scope.qualityEndpointTemplate ? (
          <ProductQualityCard
            endpoint={productQualityEndpoint(scope, productId) as string}
            refreshKey={savedCount}
          />
        ) : null}

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <div className="flex flex-col gap-6 lg:col-span-2">
            <section className="rounded-xl border border-[#e5e7eb] bg-white p-4 shadow-sm md:p-6 dark:border-gray-700 dark:bg-[#1a2632]">
              <h3 className="mb-5 text-base font-bold text-[#111418] dark:text-white">
                Основная информация
              </h3>
              <div className="space-y-5">
                <label className="block">
                  <span className={labelCls}>Название</span>
                  <input
                    id="product-name"
                    type="text"
                    className={`${inputCls} text-base ${fieldErrors.name ? "ring-2 ring-red-400" : ""}`}
                    placeholder="Например: Кирпич облицовочный М-150 красный"
                    value={form.name}
                    aria-invalid={fieldErrors.name ? true : undefined}
                    aria-describedby={fieldErrors.name ? "product-name-error" : undefined}
                    onChange={(e) => {
                      patch({ name: e.target.value });
                      if (fieldErrors.name) setFieldErrors((prev) => ({ ...prev, name: undefined }));
                    }}
                  />
                  {fieldErrors.name ? (
                    <FieldError id="product-name-error">{fieldErrors.name}</FieldError>
                  ) : (
                    <p className="field-hint">Укажите полное название, как его ищут покупатели</p>
                  )}
                </label>

                <label className="block">
                  <span className={labelCls}>Бренд</span>
                  <input
                    type="text"
                    className={`${inputCls} text-base`}
                    placeholder="Укажите бренд товара"
                    value={form.brand}
                    onChange={(e) => patch({ brand: e.target.value })}
                  />
                </label>

                {!(!isEdit && presetGroupId) ? (
                  <div>
                    <CategoryPicker
                      initialCategoryId={categoryId}
                      initialCategories={categories ?? null}
                      onSelect={(...args) => {
                        setFieldErrors((prev) => ({ ...prev, category: undefined }));
                        onCategorySelect(...args);
                      }}
                      onClear={onCategoryClear}
                      required={!isEdit}
                      openSignal={openPickerSignal}
                      canSuggest={scope.canSuggestCategory}
                    />
                    {fieldErrors.category ? <FieldError>{fieldErrors.category}</FieldError> : null}
                  </div>
                ) : null}

                {categorySource?.from_import ? (
                  <CategorySourceNote
                    source={categorySource.category_source}
                    hasCategory={categoryId != null}
                    busy={followingFolder}
                    onFollowFolder={() => void followFolderCategory()}
                  />
                ) : null}

                <div className="grid grid-cols-1 gap-5 md:grid-cols-3">
                  <label className="block">
                    <span className="mb-2 flex items-center gap-1.5 text-sm font-semibold text-[#111418] dark:text-gray-200">
                      Артикул (SKU)
                      <InfoPopover label="Что такое артикул?">
                        <span className="mb-2 block">
                          Внутренний код товара в вашей системе учёта. Покупатели его не видят.
                        </span>
                        <span className="mb-2 block">
                          Используйте код из вашего прайс-листа или придумайте свой. Если оставить
                          пустым — артикул будет создан автоматически.
                        </span>
                        <span className="info-example block">
                          Например: КИРП-КР-М150, ТРУБА-ПП-32, ПЛ-600х300
                        </span>
                      </InfoPopover>
                    </span>
                    <input
                      type="text"
                      className={`${inputCls} font-mono text-sm`}
                      placeholder="КИРП-КР-М150"
                      value={form.sku}
                      onChange={(e) => patch({ sku: e.target.value })}
                    />
                  </label>

                  <label className="block">
                    <span className={labelCls}>Цена</span>
                    <div className="relative">
                      <input
                        type="number"
                        min={0}
                        className={`${inputCls} pr-10`}
                        placeholder="45000"
                        value={form.price}
                        onChange={(e) => patch({ price: e.target.value })}
                      />
                      <span className="absolute top-1/2 right-3 -translate-y-1/2 font-medium text-[#6b7280]">
                        ₽
                      </span>
                    </div>
                    <p className="field-hint">Цена за единицу товара</p>
                  </label>

                  <label className="block">
                    <span className="mb-2 flex items-center justify-between text-sm font-semibold text-[#111418] dark:text-gray-200">
                      Старая цена
                      <span className="text-primary bg-primary/10 rounded px-1.5 py-0.5 text-[10px] font-bold uppercase">
                        Акция
                      </span>
                    </span>
                    <div className="relative">
                      <input
                        type="number"
                        min={0}
                        className={`${inputCls} pr-10`}
                        placeholder="Опционально"
                        value={form.oldPrice}
                        onChange={(e) => patch({ oldPrice: e.target.value })}
                      />
                      <span className="absolute top-1/2 right-3 -translate-y-1/2 font-medium text-[#6b7280]">
                        ₽
                      </span>
                    </div>
                    <p className="field-hint">
                      Покупатель увидит зачёркнутую старую цену и размер скидки
                    </p>
                  </label>
                </div>

                <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
                  <label className="block">
                    <span className="mb-2 flex items-center gap-1.5 text-sm font-semibold text-[#111418] dark:text-gray-200">
                      Остаток
                      <InfoPopover label="Подробнее об остатке">
                        <span className="mb-2 block">Количество товара на складе.</span>
                        <span className="mb-2 block">
                          <strong>0</strong> — товар будет помечен «Нет в наличии», но останется
                          виден в каталоге.
                        </span>
                        <span className="block">
                          <strong>Пусто</strong> — остаток не отображается покупателю.
                        </span>
                      </InfoPopover>
                    </span>
                    <input
                      type="number"
                      min={0}
                      step={1}
                      className={inputCls}
                      placeholder="Например: 500"
                      value={form.quantity}
                      onChange={(e) => patch({ quantity: e.target.value })}
                    />
                  </label>

                  <label className="block">
                    <span className={labelCls}>Единица измерения</span>
                    <input
                      type="text"
                      className={inputCls}
                      placeholder="шт"
                      value={form.unit}
                      onChange={(e) => patch({ unit: e.target.value })}
                    />
                    <p className="field-hint">шт, м², п.м, кг, т, мешок, рулон, л, упак.</p>
                  </label>
                </div>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <CountedTextarea
                    label="О товаре"
                    placeholder="Краткое описание товара"
                    max={400}
                    value={form.aboutProduct}
                    onChange={(v) => patch({ aboutProduct: v })}
                  />
                  <CountedTextarea
                    label="Комплектация"
                    placeholder="Что входит в комплект"
                    max={300}
                    value={form.equipment}
                    onChange={(v) => patch({ equipment: v })}
                  />
                  <CountedTextarea
                    label="Гарантия"
                    placeholder="Условия гарантии"
                    max={300}
                    value={form.warranty}
                    onChange={(v) => patch({ warranty: v })}
                  />
                  <CountedTextarea
                    label="Дополнительная информация"
                    placeholder="Любая полезная информация"
                    max={300}
                    value={form.extraInfo}
                    onChange={(v) => patch({ extraInfo: v })}
                  />
                </div>

                {/* Старое описание показываем, только если оно заполнено: новых
                    товаров с ним не создают, но у прежних оно ещё живёт. */}
                {isEdit && form.description && (
                  <label className="block">
                    <span className="mb-2 flex items-center gap-1.5 text-sm font-semibold text-[#111418] dark:text-gray-200">
                      Описание (старое)
                      <InfoPopover label="Почему поле устарело?">
                        <span className="mb-2 block">
                          Это поле больше не используется при создании новых товаров.
                        </span>
                        <span className="block">
                          Вместо него заполняйте карточки выше: «О товаре», «Комплектация»,
                          «Гарантия» и «Дополнительная информация».
                        </span>
                      </InfoPopover>
                    </span>
                    <textarea
                      ref={legacyDescriptionRef}
                      rows={3}
                      className={`${inputCls} resize-none overflow-hidden`}
                      value={form.description}
                      onChange={(e) => patch({ description: e.target.value })}
                    />
                  </label>
                )}

                {phone && (
                  <PhotoUploader
                    bare
                    photos={photos}
                    onChange={setPhotos}
                    onUpload={uploadProductImageFile}
                  />
                )}

                <div className="mt-1 space-y-3 border-t border-[#e5e7eb] pt-5 dark:border-gray-700">
                  <h4 className="text-sm font-bold text-[#111418] dark:text-white">
                    Доступность
                  </h4>

                  <div className="flex items-center justify-between gap-4 rounded-lg border border-[#e5e7eb] p-4 transition-colors hover:bg-gray-50 dark:border-gray-700 dark:hover:bg-gray-800/50">
                    <div>
                      <p className="flex items-center gap-1.5 text-sm font-bold text-[#111418] dark:text-white">
                        Товар на заказ
                        <InfoPopover label="Что значит «на заказ»?">
                          <span className="mb-2 block">
                            Включите, если товар не хранится на складе, а производится или
                            подбирается под конкретный заказ покупателя.
                          </span>
                          <span className="mb-2 block">
                            Подходит, когда у товара слишком много вариаций, чтобы держать все на
                            складе — например, фактурная штукатурка с сотнями оттенков или мебель
                            с индивидуальными размерами.
                          </span>
                          <span className="block">Покупатель увидит пометку «На заказ».</span>
                        </InfoPopover>
                      </p>
                      <p className="mt-0.5 text-xs text-[#6b7280]">
                        {form.isCustom
                          ? "Товар производится или подбирается под заказ. Покупатель увидит пометку «На заказ»."
                          : "Товар есть в наличии и готов к отгрузке."}
                      </p>
                    </div>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={form.isCustom}
                      onClick={() => patch({ isCustom: !form.isCustom })}
                      className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors ${
                        form.isCustom ? "bg-primary" : "bg-gray-200 dark:bg-gray-700"
                      }`}
                    >
                      <span
                        className={`inline-block size-5 rounded-full bg-white shadow-sm transition-transform ${
                          form.isCustom ? "translate-x-[22px]" : "translate-x-[2px]"
                        }`}
                      />
                    </button>
                  </div>

                  {/* Карточек «Черновик / Опубликован» здесь больше нет:
                      состояние выбирают сами кнопки сохранения
                      (`PublishButtons`). Выбор в форме плюс «Сохранить» в
                      шапке — это два шага на одно решение. */}
                </div>
              </div>
            </section>

            <AttributesEditor
              rows={attrs}
              onChange={setAttrs}
              axisNames={axisNames}
              onToggleAxis={toggleAxis}
              showAxisToggles={!!groupId || !isEdit}
              requiredAxisNames={axisNames}
              showAxisHint={!isEdit && !presetGroupId}
            />
          </div>

          <div className="flex flex-col gap-6">
            {!phone && (
              <PhotoUploader
                photos={photos}
                onChange={setPhotos}
                onUpload={uploadProductImageFile}
              />
            )}
            <VariantsPanel
              scope={scope}
              locked={!isEdit && !presetGroupId}
              productId={productId}
              groupId={groupId}
              variants={variants}
              axisNames={axes}
              onDetach={detachFromGroup}
              onVariantsChanged={refreshVariants}
              canAddVariant={isEdit || !!presetGroupId}
            />
          </div>
        </div>

        {/* Опасное и редкое — под формой, а не рядом с сохранением, на любой
            ширине: красная кнопка в одном ряду с «Опубликовать» читается как
            равный по весу выбор, а удаляют товар однажды и намеренно. */}
        <div className="flex flex-col gap-2 md:flex-row">
          {isEdit ? (
            <button
              type="button"
              onClick={removeProduct}
              disabled={busy}
              className="flex h-11 w-full items-center justify-center gap-1.5 rounded-lg border border-red-200 bg-white text-sm font-medium text-red-500 transition-colors hover:bg-red-50 disabled:opacity-40 md:h-10 md:w-auto md:px-4 dark:border-red-800 dark:bg-gray-800 dark:text-red-400 dark:hover:bg-red-900/30"
            >
              <span className="material-symbols-outlined" style={{ fontSize: 18 }}>
                delete
              </span>
              Удалить товар
            </button>
          ) : hasStoredDraft ? (
            <button
              type="button"
              onClick={() => {
                clearDraft();
                setHasStoredDraft(false);
                setForm({ ...EMPTY_FORM, unit: "шт" });
                setCategoryId(null);
                toast("Черновик очищен", "info");
              }}
              className="flex h-11 w-full items-center justify-center gap-1.5 rounded-lg border border-gray-200 bg-white text-sm font-medium text-gray-500 transition-colors hover:bg-gray-50 md:h-10 md:w-auto md:px-4 dark:border-gray-600 dark:bg-gray-800 dark:text-gray-400 dark:hover:bg-gray-700"
            >
              <span className="material-symbols-outlined" style={{ fontSize: 18 }}>
                delete_sweep
              </span>
              Очистить черновик
            </button>
          ) : null}
        </div>

        {/*
          Полоса сохранения на телефоне: липкая, а не прибитая к экрану.
          `fixed bottom-0` отмеряется от края окна, а там уже стоит нижняя
          панель кабинета — полоса пряталась под ней целиком. Липкая
          отсчитывается от области прокрутки `<main>`, а её `CabinetChrome` уже
          укоротил ровно на высоту панели: свой отступ здесь означал бы ту же
          высоту, посчитанную дважды, — ровно та ошибка, что была на профиле.

          Кнопки те же, что в шапке широкого экрана, и держит их
          `PublishButtons`: обе сохраняют, разница — ответ на вопрос
          «показывать ли покупателям».
        */}
        <div className="sticky bottom-0 z-30 -mx-4 flex gap-2.5 border-t border-[#e5e7eb] bg-white/95 px-4 py-3 backdrop-blur md:hidden dark:border-gray-700 dark:bg-[#101922]/95">
          <PublishButtons
            layout="bar"
            savedOnServer={isEdit}
            savedPublished={savedPublished}
            dirty={changed}
            busy={busy}
            progress={saving}
            onSave={save}
          />
        </div>
      </div>

    </div>
  );
}

/** Почему сервер оставил товар в черновиках. Отличается только причина. */
function notReadyMessage(product: Product): string {
  return product.images?.length === 0
    ? "Товар сохранён как черновик. Добавьте хотя бы одно фото для публикации."
    : "Товар сохранён как черновик. Заполните оси вариации для публикации.";
}

function CountedTextarea({
  label,
  placeholder,
  max,
  value,
  onChange,
}: {
  label: string;
  placeholder: string;
  max: number;
  value: string;
  onChange: (value: string) => void;
}) {
  const ref = useAutoGrow(value);

  return (
    <label className="block">
      <span className="mb-2 block text-sm font-semibold text-[#111418] dark:text-gray-200">
        {label}
      </span>
      <textarea
        ref={ref}
        rows={3}
        maxLength={max}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="focus:border-primary focus:ring-primary w-full resize-none overflow-hidden rounded-lg border border-[#d1d5db] bg-white px-4 py-2.5 text-sm text-[#111418] transition-colors placeholder-[#9ca3af] focus:ring-1 dark:border-gray-600 dark:bg-gray-800 dark:text-white"
      />
      <p className="field-hint text-right">
        {value.length}/{max}
      </p>
    </label>
  );
}
