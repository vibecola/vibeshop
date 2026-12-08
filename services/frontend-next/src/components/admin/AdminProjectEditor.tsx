"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { AdminCrumbs } from "@/components/admin/AdminCrumbs";
import { AdminPage } from "@/components/admin/AdminPage";
import {
  SpecialistSelectSheet,
  type PickedSpecialist,
} from "@/components/admin/SpecialistSelectSheet";
import { SaveBar } from "@/components/cabinet/SaveBar";
import { ToggleSection } from "@/components/cabinet/sections";
import { useAutoGrow } from "@/components/cabinet/useAutoGrow";
import { AttributesSection } from "@/components/expert-projects/editor/AttributesSection";
import { EditorSkeleton } from "@/components/expert-projects/editor/EditorSkeleton";
import { Lightbox } from "@/components/expert-projects/editor/Lightbox";
import { PhotosSection } from "@/components/expert-projects/editor/PhotosSection";
import { ProductsSection } from "@/components/expert-projects/editor/ProductsSection";
import { ObjectSection } from "@/components/expert-projects/editor/ObjectSection";
import { TechnologiesSection } from "@/components/expert-projects/editor/TechnologiesSection";
import { focusField } from "@/components/cabinet/FieldError";
import { objectFieldError, objectPayload } from "@/lib/project-object";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";
import { Icon } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  attachAdminImages,
  createAdminProject,
  deleteAdminImage,
  deleteAdminProject,
  fetchAdminProject,
  reorderAdminImages,
  rotateAdminImage,
  saveAdminAttributes,
  saveAdminProducts,
  updateAdminProject,
  uploadAdminImageFile,
} from "@/lib/admin-interiors";
import type { AdminProjectScope } from "@/lib/admin-project-scope";
import { loadProfile } from "@/lib/expert-profile";
import {
  normalizeProduct,
  sameProducts,
  type PickedProduct,
} from "@/lib/interior-products";
import {
  attachUploadedPhotos,
  emptyForm,
  fetchAttributeTypes,
  formFromProject,
  MAX_PHOTOS,
  normalizeDegrees,
  photoFromServer,
  PROJECT_TYPES,
  sameForm,
  samePhotos,
  unfinishedUploads,
  type AttributeType,
  type EditorPhoto,
  type ProjectForm,
} from "@/lib/portfolio-project";
import { kept } from "@/lib/pending-delete";

/**
 * Карточка товара в админке живёт в разделе его компании. Без компании (ответ
 * api-server до `company_id`) — общий список товаров: в каталог специалиста
 * админская сессия не пускает.
 */
function adminProductHref(product: PickedProduct): string {
  return product.companyId
    ? `/admin/companies/${product.companyId}/products/${product.id}`
    : "/admin/products";
}

/**
 * Правка проекта в админке — порт admin_static/js/admin-edit-interior.js и
 * templates/admin/edit_interior.html.
 *
 * Секции формы общие с кабинетом специалиста: фотографии с перестановкой
 * удержанием, характеристики, товары, технологии и лайтбокс — это
 * `components/expert-projects/editor/`, а не их копии. Свои здесь только те
 * поля, которых у специалиста нет: автор интерьера и публикация чужой работы.
 *
 * **Оркестровка своя, и это не выбор, а ограничение.** Кабинетный
 * `ProjectEditor` ходит в `/api/projects/me/*` через `lib/portfolio-project.ts`,
 * и точки, куда подставить другой адрес, у него нет: адреса записаны прямо в
 * модуле. Что нужно поправить, чтобы редактор стал общим, описано в отчёте о
 * переносе; трогать `expert-project-scope.ts` в этой задаче было нельзя.
 *
 * Что переезд починил против оригинала.
 *
 *  • **Создание проекта специалисту начало работать.** Оригинал слал
 *    `author_name` только у интерьеров редакции, а `ProjectAdminCreate` требует
 *    это поле у любой записи: «Добавить проект» на экране специалиста отвечало
 *    422 и не создавало ничего. Здесь именем автора становится имя самого
 *    специалиста.
 *  • **Уход со страницы спрашивает про несохранённое.** У админского редактора
 *    этого не было вовсе: набранная форма терялась по нажатию на любой пункт
 *    сайдбара.
 *  • **Фотографию удаляет сохранение, а не корзина.** В оригинале корзина
 *    только убирала плитку с экрана, а файл на сервере не трогала; отмена
 *    возвращала карточку, но не файл.
 *  • **Публикация не обещает того, чего сервер не сделает.** Условие «фото и
 *    товар» считает одна функция на тумблер и на сохранение: два списка условий
 *    в двух местах разошлись бы, и человек получил бы разрешение включить
 *    публикацию и отказ её сохранить.
 *
 * Требование товара берётся не из области, а из ответа сервера: товар при
 * публикации нужен тому, что создано в админке (`created_by_admin`), а не
 * тому, что лежит на экране специалиста. Проект, заведённый самим
 * специалистом, публикуется и без товаров.
 */

type Props = { scope: AdminProjectScope } & (
  | { mode: "create"; initialKind?: "portfolio" | "interior" }
  | { mode: "edit"; projectId: number }
);

type SaveStage = { label: string; icon: string };

export function AdminProjectEditor(props: Props) {
  const { scope } = props;
  const showToast = useToast();
  const confirm = useConfirm();

  const [projectId, setProjectId] = useState<number | null>(
    props.mode === "edit" ? props.projectId : null,
  );
  const [loading, setLoading] = useState(props.mode === "edit");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [types, setTypes] = useState<AttributeType[]>([]);

  const [form, setForm] = useState<ProjectForm>(emptyForm);
  const [objectErrorsShown, setObjectErrorsShown] = useState(false);
  const [author, setAuthor] = useState(
    props.mode === "create" ? (scope.authorDefault ?? "") : "",
  );
  const [photos, setPhotos] = useState<EditorPhoto[]>([]);
  const [products, setProducts] = useState<PickedProduct[]>([]);
  const [isIdea, setIsIdea] = useState<boolean>(() => {
    if (props.mode === "create") {
      if (scope.specialistId === null) return true;
      return props.initialKind === "interior";
    }
    return scope.isIdea;
  });
  const [authorMode, setAuthorMode] = useState<"editorial" | "specialist">("editorial");
  const [pickedSpecialist, setPickedSpecialist] = useState<PickedSpecialist | null>(null);
  const [specialistPickerOpen, setSpecialistPickerOpen] = useState(false);
  const [loadedSpecialist, setLoadedSpecialist] = useState<{
    id: number;
    name: string;
  } | null>(null);
  const [createdByAdmin, setCreatedByAdmin] = useState(
    props.mode === "create" && scope.specialistId === null,
  );
  const [specialistName, setSpecialistName] = useState<string | null>(null);

  const [baseline, setBaseline] = useState<{
    form: ProjectForm;
    photos: EditorPhoto[];
    products: PickedProduct[];
    author: string;
  }>(() => ({
    form: emptyForm(),
    photos: [],
    products: [],
    author: props.mode === "create" ? (scope.authorDefault ?? "") : "",
  }));

  const [saving, setSaving] = useState<SaveStage | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [lightbox, setLightbox] = useState<{ images: string[]; index: number } | null>(
    null,
  );

  const descriptionRef = useAutoGrow(form.description);

  const isEditorial =
    scope.specialistId === null &&
    (projectId === null ? authorMode === "editorial" : createdByAdmin);
  const showAuthorInput = scope.authorField && isEditorial;
  const showProducts = isIdea;
  const showObject = !isIdea;
  const needsProduct = isIdea;

  const dirty =
    !sameForm(form, baseline.form) ||
    !samePhotos(photos, baseline.photos) ||
    !sameProducts(products, baseline.products) ||
    (showAuthorInput && author.trim() !== baseline.author.trim()) ||
    (projectId === null && authorMode === "specialist" && pickedSpecialist !== null);

  // ─── Загрузка ─────────────────────────────────────────────────

  useEffect(() => {
    let alive = true;
    void fetchAttributeTypes().then((list) => {
      if (alive) setTypes(list);
    });
    return () => {
      alive = false;
    };
  }, []);

  const specialistId = scope.specialistId;
  useEffect(() => {
    if (specialistId === null) return;
    let alive = true;
    void loadProfile(specialistId).then((profile) => {
      if (alive) setSpecialistName(profile?.full_name ?? null);
    });
    return () => {
      alive = false;
    };
  }, [specialistId]);

  const editId = props.mode === "edit" ? props.projectId : null;

  useEffect(() => {
    if (editId === null) return;
    let alive = true;
    const id = editId;

    void (async () => {
      try {
        const project = await fetchAdminProject(id);
        if (!alive) return;

        const nextForm = formFromProject(project);
        const nextPhotos = (project.images ?? [])
          .slice()
          .sort((a, b) => a.sort_order - b.sort_order)
          .map(photoFromServer);
        // Строка без идентификатора отбрасывается: привязать её всё равно не к
        // чему, а в сетке она была бы карточкой, которая никуда не ведёт.
        const nextProducts = (project.products ?? [])
          .map(normalizeProduct)
          .filter((product): product is PickedProduct => product !== null);
        const nextAuthor = project.author_name ?? "";

        setForm(nextForm);
        setPhotos(nextPhotos);
        setProducts(nextProducts);
        setAuthor(nextAuthor);
        setIsIdea(project.is_idea === true);
        setCreatedByAdmin(project.created_by_admin === true);
        if (project.specialist_id) {
          setLoadedSpecialist({
            id: project.specialist_id,
            name: project.specialist?.full_name || `Специалист #${project.specialist_id}`,
          });
        } else {
          setLoadedSpecialist(null);
        }
        setBaseline({
          form: nextForm,
          photos: nextPhotos,
          products: nextProducts,
          author: nextAuthor,
        });
      } catch (error) {
        if (!alive) return;
        setLoadError(
          error instanceof Error ? error.message : scope.editor.loadErrorFallback,
        );
      } finally {
        if (alive) setLoading(false);
      }
    })();

    return () => {
      alive = false;
    };
  }, [editId, scope]);

  // Тип характеристики, которого нет в общем справочнике, но который есть у
  // проекта: поле показать надо, иначе заполненное значение молча исчезнет.
  useEffect(() => {
    const known = new Set(types.map((type) => type.id));
    const missing = form.activeAttributeIds.filter((id) => !known.has(id));
    if (!missing.length) return;
    setTypes((prev) => [
      ...prev,
      ...missing.map((id) => ({ id, name: `Характеристика ${id}`, sort_order: 999 })),
    ]);
  }, [form.activeAttributeIds, types]);

  // ─── Уход со страницы ─────────────────────────────────────────

  const { leave, request } = useUnsavedGuard(dirty && !saving);

  // ─── Действия формы ───────────────────────────────────────────

  function patch(next: Partial<ProjectForm>) {
    setForm((prev) => ({ ...prev, ...next }));
  }

  async function cancelEdits() {
    // У нового проекта сбрасывать не к чему: «Отмена» — это выход к списку,
    // и спрашивает о нём общий вопрос об уходе, только если что-то набрано.
    if (props.mode === "create") {
      await request(scope.listHref);
      return;
    }

    const ok = await confirm({
      title: "Сбросить изменения?",
      message: "Форма вернётся к последней сохранённой версии.",
      confirmLabel: "Сбросить изменения",
      cancelLabel: "Продолжить редактирование",
      danger: true,
      icon: "undo",
    });
    if (!ok) return;

    // Blob держит файл в памяти вкладки, пока его не отозвать.
    for (const photo of photos) {
      if (photo.file && photo.url.startsWith("blob:")) URL.revokeObjectURL(photo.url);
    }
    setForm(baseline.form);
    setPhotos(baseline.photos);
    setProducts(baseline.products);
    setAuthor(baseline.author);
    showToast("Изменения сброшены", "info");
  }

  async function removeProject() {
    if (projectId === null) return;
    const ok = await confirm({
      title: scope.editor.deleteTitle,
      message: scope.editor.deleteMessage,
      confirmLabel: "Удалить",
      danger: true,
      icon: "delete",
    });
    if (!ok) return;

    setDeleting(true);
    try {
      await deleteAdminProject(projectId);
      // Удалённый проект правок уже не держит, поэтому уходим через `leave`:
      // второй вопрос «есть несохранённые изменения» был бы бессмысленным.
      leave(scope.listHref);
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Не удалось удалить", "error");
      setDeleting(false);
    }
  }

  /** Чего не хватает для публикации, или `null`, если хватает всего. */
  function publishBlocker(): string | null {
    if (kept(photos).length === 0) return "Для публикации добавьте хотя бы одно фото";
    if (needsProduct && products.length === 0) {
      return "Для публикации добавьте хотя бы один товар из каталога";
    }
    return null;
  }

  function togglePublished(next: boolean) {
    if (next) {
      const blocker = publishBlocker();
      if (blocker) {
        showToast(blocker, "error");
        return;
      }
    }
    patch({ isPublished: next });
  }

  // ─── Сохранение ───────────────────────────────────────────────

  async function save() {
    const name = form.name.trim();
    if (!name) {
      showToast(`Введите ${nameLabel.toLowerCase()}`, "error");
      return;
    }
    if (
      projectId === null &&
      scope.specialistId === null &&
      authorMode === "specialist" &&
      !pickedSpecialist
    ) {
      showToast("Выберите специалиста", "error");
      return;
    }
    if (showAuthorInput && !author.trim()) {
      showToast("Введите имя автора", "error");
      return;
    }

    const objectError = showObject ? objectFieldError(form.object) : null;
    if (objectError) {
      setObjectErrorsShown(true);
      focusField(`object-${objectError.field}`);
      return;
    }

    // Фото грузятся сразу при выборе, а привязываются здесь: сохранять
    // раньше, чем они доехали, значит сохранить проект без части фото.
    const uploads = unfinishedUploads(photos);
    if (uploads === "uploading") {
      showToast("Подождите, фото ещё загружаются", "warning");
      return;
    }
    if (uploads === "failed") {
      showToast("Не все фото загрузились: нажмите «Повторить» на фото или удалите его", "error");
      return;
    }

    const wantsPublish = form.isPublished;
    if (wantsPublish) {
      const blocker = publishBlocker();
      if (blocker) {
        showToast(`${blocker} или снимите публикацию`, "error");
        return;
      }
    }

    setSaving({ label: "Сохранение...", icon: "hourglass_empty" });
    try {
      const payload = {
        name,
        description: form.description.trim() || null,
        type: form.type,
        technologies: [...form.technologies],
        ...(showObject ? objectPayload(form.object) : {}),
      };

      let id = projectId;
      if (id === null) {
        const targetSpecialistId =
          scope.specialistId !== null
            ? scope.specialistId
            : authorMode === "specialist"
              ? (pickedSpecialist?.id ?? null)
              : null;
        const created = await createAdminProject({
          ...payload,
          is_idea: isIdea,
          specialist_id: targetSpecialistId,
          ...(targetSpecialistId === null ? { author_name: author.trim() } : {}),
        });
        id = created.id;
        setProjectId(id);
        setCreatedByAdmin(created.created_by_admin === true);
        if (created.specialist_id) {
          setLoadedSpecialist({
            id: created.specialist_id,
            name:
              created.specialist?.full_name ||
              pickedSpecialist?.name ||
              `Специалист #${created.specialist_id}`,
          });
        }
      } else {
        // `is_published` уезжает здесь только при снятии публикации: включить
        // её можно лишь после того, как фотографии доехали, — ниже.
        // `author_name` уезжает, только если его правили: сервер отличает
        // «поле не прислали» от «прислали пустое», и лишним полем можно
        // подписать чужую работу другим именем.
        await updateAdminProject(id, {
          ...payload,
          ...(wantsPublish ? {} : { is_published: false }),
          ...(showAuthorInput && author.trim() !== baseline.author.trim()
            ? { author_name: author.trim() }
            : {}),
        });
      }

      const attributes = form.activeAttributeIds
        .map((typeId) => ({
          type_id: typeId,
          value: (form.attributes[typeId] ?? "").trim(),
        }))
        .filter((attr) => attr.value);
      await saveAdminAttributes(id, attributes);

      // Товары уезжают набором целиком: ручка принимает список, а не правки к
      // нему. Запрос пропускается, когда набор не трогали.
      if (showProducts && !sameProducts(products, baseline.products)) {
        await saveAdminProducts(
          id,
          products.map((product) => product.id),
        );
      }

      // Удаления применяем до привязки новых фото: место в лимите 20
      // фотографий освобождается раньше, чем занимается. Серые плитки уходят
      // из формы здесь же; новое фото, помеченное к удалению, просто не
      // привязывается.
      for (const photo of photos) {
        if (!photo.deleted) continue;
        if (photo.id) await deleteAdminImage(id, photo.id).catch(() => undefined);
        if (photo.url.startsWith("blob:")) URL.revokeObjectURL(photo.url);
      }
      const livePhotos = kept(photos);
      setPhotos(livePhotos);

      // Файлы уже на сервере: здесь их адреса одним запросом привязываются
      // к проекту. Порядок и поворот применяются ниже по `id`.
      const projectKey = id;
      const savedPhotos = await attachUploadedPhotos(livePhotos, (images) =>
        attachAdminImages(projectKey, images),
      );
      setPhotos(savedPhotos);
      const ordered = savedPhotos.filter((photo) => photo.id);
      if (ordered.length) {
        await reorderAdminImages(
          id,
          ordered.map((photo, index) => ({ id: photo.id as number, sort_order: index })),
        );
      }
      const rotated = await applyRotations(id, savedPhotos);

      if (wantsPublish) {
        await updateAdminProject(id, { is_published: true });
      }

      const nextForm: ProjectForm = {
        ...form,
        name,
        description: form.description.trim(),
        isPublished: wantsPublish,
      };
      setForm(nextForm);
      setPhotos(rotated);
      setBaseline({
        form: nextForm,
        photos: rotated,
        products: [...products],
        author: author.trim(),
      });
      showToast(isIdea ? "Интерьер сохранён" : scope.editor.savedToast, "success");

      // Адрес переписываем без перезагрузки: человек остаётся в форме, но
      // обновление страницы уже ведёт на эту запись.
      if (props.mode === "create") {
        window.history.replaceState(null, "", `${scope.listHref}/${id}/edit`);
      }
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Ошибка сохранения", "error");
    } finally {
      setSaving(null);
    }
  }

  /**
   * Повороты применяет сервер — по одному запросу на фотографию. К адресу
   * приписывается метка времени: путь у повёрнутого файла тот же, и без неё
   * браузер показал бы старую картинку из кэша.
   */
  async function applyRotations(
    id: number,
    current: EditorPhoto[],
  ): Promise<EditorPhoto[]> {
    const pending = current.filter(
      (photo) => photo.id && normalizeDegrees(photo.rotation) !== 0,
    );
    if (!pending.length) return current;

    setSaving({ label: "Поворот фото...", icon: "rotate_right" });
    const updated = new Map<number, EditorPhoto>();
    for (const photo of pending) {
      const image = await rotateAdminImage(
        id,
        photo.id as number,
        normalizeDegrees(photo.rotation),
      );
      if (!image) continue;
      updated.set(photo.id as number, {
        id: image.id,
        url: `${image.thumbnail_url || image.image_url}?t=${Date.now()}`,
        rotation: 0,
      });
    }
    setSaving({ label: "Сохранение...", icon: "hourglass_empty" });

    const next = current.map((photo) =>
      photo.id && updated.has(photo.id) ? (updated.get(photo.id) as EditorPhoto) : photo,
    );
    setPhotos(next);
    return next;
  }

  // ─── Отрисовка ────────────────────────────────────────────────

  const title =
    props.mode === "edit"
      ? isIdea
        ? "Редактирование интерьера"
        : scope.editor.editTitle
      : isIdea
        ? "Новый сборный интерьер"
        : scope.editor.createTitle;
  const nameLabel = isIdea ? "Название интерьера" : scope.editor.nameLabel;
  const namePlaceholder = isIdea
    ? "Например: Скандинавская гостиная с диваном и стеллажом"
    : scope.editor.namePlaceholder;

  const crumbLinks = [...scope.crumbs];
  if (scope.specialistId !== null) {
    crumbLinks.push({
      href: `/admin/specialists/${scope.specialistId}/edit`,
      label: specialistName ?? `Специалист #${scope.specialistId}`,
    });
    crumbLinks.push({ href: scope.listHref, label: "Проекты" });
  } else {
    crumbLinks.push({ href: scope.listHref, label: scope.list.title });
  }

  if (loadError) {
    return (
      <AdminPage
        title={title}
        breadcrumbs={<AdminCrumbs links={crumbLinks} current={title} />}
      >
        <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
          <span className="material-symbols-outlined text-5xl text-red-400">
            error_outline
          </span>
          <div className="flex flex-col gap-1">
            <p className="font-semibold text-neutral-text">{loadError}</p>
            <p className="text-sm text-neutral-text-secondary">
              Проверьте соединение и попробуйте открыть страницу снова.
            </p>
          </div>
          <a
            href={scope.listHref}
            className="text-sm font-semibold text-primary transition-colors hover:text-blue-700"
          >
            {scope.editor.backFromError}
          </a>
        </div>
      </AdminPage>
    );
  }

  return (
    <AdminPage
      title={title}
      breadcrumbs={<AdminCrumbs links={crumbLinks} current={title} />}
    >
      {loading ? (
        <EditorSkeleton />
      ) : (
        <div className="flex flex-col gap-6">
          <section className="rounded-xl border border-gray-100 bg-white p-5 shadow-sm md:p-8">
            <h2 className="mb-5 flex items-center gap-2 text-base font-bold text-neutral-text">
              <Icon name="edit_note" className="text-[22px] text-primary" />
              Основная информация
            </h2>

            <div className="space-y-5">
              {projectId === null && scope.specialistId !== null ? (
                <div>
                  <p className="mb-2 text-sm font-medium text-gray-700">Формат работы</p>
                  <div className="inline-flex w-full gap-1 rounded-lg bg-[#f0f2f4] p-1 sm:w-auto">
                    <button
                      type="button"
                      aria-pressed={!isIdea}
                      onClick={() => setIsIdea(false)}
                      className={`min-h-10 flex-1 rounded-md px-4 py-2 text-sm transition-colors sm:flex-none ${
                        !isIdea
                          ? "bg-white font-semibold text-primary shadow-sm"
                          : "font-medium text-gray-600 hover:text-gray-900"
                      }`}
                    >
                      Обычный проект
                    </button>
                    <button
                      type="button"
                      aria-pressed={isIdea}
                      onClick={() => setIsIdea(true)}
                      className={`min-h-10 flex-1 rounded-md px-4 py-2 text-sm transition-colors sm:flex-none ${
                        isIdea
                          ? "bg-white font-semibold text-primary shadow-sm"
                          : "font-medium text-gray-600 hover:text-gray-900"
                      }`}
                    >
                      Сборный интерьер
                    </button>
                  </div>
                </div>
              ) : null}

              {projectId === null && scope.specialistId === null ? (
                <div>
                  <p className="mb-2 text-sm font-medium text-gray-700">От чьего имени</p>
                  <div className="inline-flex w-full gap-1 rounded-lg bg-[#f0f2f4] p-1 sm:w-auto">
                    <button
                      type="button"
                      aria-pressed={authorMode === "editorial"}
                      onClick={() => setAuthorMode("editorial")}
                      className={`min-h-10 flex-1 rounded-md px-4 py-2 text-sm transition-colors sm:flex-none ${
                        authorMode === "editorial"
                          ? "bg-white font-semibold text-primary shadow-sm"
                          : "font-medium text-gray-600 hover:text-gray-900"
                      }`}
                    >
                      От редакции
                    </button>
                    <button
                      type="button"
                      aria-pressed={authorMode === "specialist"}
                      onClick={() => setAuthorMode("specialist")}
                      className={`min-h-10 flex-1 rounded-md px-4 py-2 text-sm transition-colors sm:flex-none ${
                        authorMode === "specialist"
                          ? "bg-white font-semibold text-primary shadow-sm"
                          : "font-medium text-gray-600 hover:text-gray-900"
                      }`}
                    >
                      От имени специалиста
                    </button>
                  </div>
                </div>
              ) : null}

              {projectId === null &&
              scope.specialistId === null &&
              authorMode === "specialist" ? (
                <div>
                  <p className="mb-1.5 block text-sm font-medium text-gray-700">
                    Специалист <span className="text-red-500">*</span>
                  </p>
                  <button
                    type="button"
                    onClick={() => setSpecialistPickerOpen(true)}
                    className="flex min-h-12 w-full max-w-md items-center justify-between gap-3 rounded-lg bg-[#f0f2f4] px-4 py-2.5 text-left transition-colors hover:bg-gray-200/70"
                  >
                    {pickedSpecialist ? (
                      <span className="flex min-w-0 items-center gap-2.5">
                        {pickedSpecialist.avatar ? (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img
                            src={pickedSpecialist.avatar}
                            alt=""
                            className="size-7 shrink-0 rounded-full object-cover"
                          />
                        ) : (
                          <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-white text-gray-400">
                            <span className="material-symbols-outlined text-base">person</span>
                          </span>
                        )}
                        <span className="truncate text-sm font-semibold text-gray-900">
                          {pickedSpecialist.name}
                        </span>
                      </span>
                    ) : (
                      <span className="text-sm text-gray-500">Выбрать специалиста</span>
                    )}
                    <span className="material-symbols-outlined shrink-0 text-xl text-gray-500">
                      expand_more
                    </span>
                  </button>
                </div>
              ) : null}

              {projectId !== null &&
              scope.specialistId === null &&
              !createdByAdmin &&
              loadedSpecialist ? (
                <div className="flex items-center gap-2 text-sm text-neutral-text-secondary">
                  <span className="material-symbols-outlined text-base">person</span>
                  <span>Специалист:</span>
                  <Link
                    href={`/admin/specialists/${loadedSpecialist.id}/edit`}
                    prefetch={false}
                    className="font-semibold text-primary hover:underline"
                  >
                    {loadedSpecialist.name}
                  </Link>
                </div>
              ) : null}

              {showAuthorInput ? (
                <div>
                  <label
                    htmlFor="project-author"
                    className="mb-1.5 block text-sm font-medium text-gray-700"
                  >
                    Автор <span className="text-red-500">*</span>
                  </label>
                  <input
                    id="project-author"
                    type="text"
                    maxLength={200}
                    value={author}
                    onChange={(event) => setAuthor(event.target.value)}
                    placeholder="Например: Редакция BuildShop"
                    autoComplete="organization"
                    className="block w-full rounded-lg border-none bg-[#f0f2f4] px-4 py-3 text-base text-gray-900 transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
                  />
                </div>
              ) : null}

              <div>
                <label
                  htmlFor="project-name"
                  className="mb-1.5 block text-sm font-medium text-gray-700"
                >
                  {nameLabel} <span className="text-red-500">*</span>
                </label>
                <input
                  id="project-name"
                  type="text"
                  maxLength={255}
                  value={form.name}
                  onChange={(event) => patch({ name: event.target.value })}
                  placeholder={namePlaceholder}
                  className="block w-full rounded-lg border-none bg-[#f0f2f4] px-4 py-3 text-base text-gray-900 transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
                />
                <p className="mt-1 text-right text-xs text-gray-400">
                  {form.name.length}/255
                </p>
              </div>

              <div>
                <label
                  htmlFor="project-description"
                  className="mb-1.5 block text-sm font-medium text-gray-700"
                >
                  {scope.editor.descriptionLabel}
                </label>
                <textarea
                  id="project-description"
                  ref={descriptionRef}
                  rows={4}
                  maxLength={5000}
                  value={form.description}
                  onChange={(event) => patch({ description: event.target.value })}
                  placeholder={scope.editor.descriptionPlaceholder}
                  className="block w-full resize-none overflow-hidden rounded-lg border-none bg-[#f0f2f4] px-4 py-3 text-sm text-gray-900 transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
                />
                <p className="mt-1 text-right text-xs text-gray-400">
                  {form.description.length}/5000
                </p>
              </div>

              <div className="border-t border-gray-100 pt-2">
                <p className="mb-2 text-sm font-medium text-gray-700">Тип проекта</p>
                {/* Три плитки в ряд: столбиком это занимало треть узкого экрана
                    ради выбора из трёх, а вторая строка в каждой плитке
                    пересказывала название («Дизайн проект» — «Интерьерный
                    дизайн»). */}
                <div className="grid grid-cols-3 gap-2">
                  {PROJECT_TYPES.map((type) => {
                    const active = form.type === type.value;
                    return (
                      <button
                        key={type.value}
                        type="button"
                        aria-pressed={active}
                        onClick={() => patch({ type: type.value })}
                        className={`flex flex-col items-center justify-start gap-1.5 rounded-lg border-2 px-2 py-2.5 text-center transition-colors ${
                          active
                            ? "border-primary bg-primary/5"
                            : "border-gray-200 bg-gray-50"
                        }`}
                      >
                        <Icon
                          name={type.icon}
                          className={`shrink-0 text-[22px] ${
                            active ? "text-primary" : "text-gray-400"
                          }`}
                        />
                        <span
                          className={`text-xs font-semibold leading-tight ${
                            active ? "text-primary" : "text-gray-700"
                          }`}
                        >
                          {type.label}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>
          </section>

          <PhotosSection
            photos={photos}
            onChange={setPhotos}
            onUpload={uploadAdminImageFile}
            onZoom={(index) => {
              const live = kept(photos);
              setLightbox({
                images: live.map((photo) => photo.url),
                index: Math.max(0, live.indexOf(photos[index])),
              });
            }}
          />

          {showProducts ? (
            <ProductsSection
              products={products}
              onChange={setProducts}
              productHref={adminProductHref}
            />
          ) : null}

          <AttributesSection
            types={types}
            activeIds={form.activeAttributeIds}
            values={form.attributes}
            onActiveChange={(ids) => patch({ activeAttributeIds: ids })}
            onValueChange={(typeId, value) =>
              setForm((prev) => ({
                ...prev,
                attributes: { ...prev.attributes, [typeId]: value },
              }))
            }
          />

          {showObject ? (
            <ObjectSection
              value={form.object}
              onChange={(object) => setForm((prev) => ({ ...prev, object }))}
              showErrors={objectErrorsShown}
            />
          ) : null}

          {scope.sections.technologies ? (
            <TechnologiesSection
              technologies={form.technologies}
              onChange={(technologies) => patch({ technologies })}
            />
          ) : null}

          {kept(photos).length >= MAX_PHOTOS ? (
            <p className="text-center text-xs text-gray-400">
              Достигнут предел в {MAX_PHOTOS} фотографий.
            </p>
          ) : null}

          <ToggleSection
            checked={form.isPublished}
            onChange={togglePublished}
            title="Публикация"
            icon="visibility"
            offIcon="visibility_off"
            hint={
              form.isPublished
                ? "Работу видно людям в приложении."
                : "Черновик: работу видно только в админке."
            }
          />

          {/* Опасное и редкое стоит под формой, а не в ряду с сохранением:
              красная кнопка рядом с «Сохранить» читается равным по весу
              выбором. */}
          {props.mode === "edit" ? (
            <button
              type="button"
              onClick={removeProject}
              disabled={deleting || !!saving}
              className="flex h-11 items-center justify-center gap-1.5 self-start rounded-lg border border-red-200 bg-white px-5 text-sm font-medium text-red-500 transition-colors hover:bg-red-50 disabled:opacity-40"
            >
              <span className="material-symbols-outlined text-lg">delete</span>
              Удалить {isIdea ? "интерьер" : "проект"}
            </button>
          ) : null}

          {/* Ход сохранения печатается словами: загрузка десяти фотографий
              идёт секундами, и «Сохранение...» всё это время не отвечает на
              вопрос, сколько ещё ждать. */}
          {saving ? (
            <p className="flex items-center justify-center gap-1.5 text-sm text-neutral-text-secondary">
              <span className="material-symbols-outlined text-lg">{saving.icon}</span>
              {saving.label}
            </p>
          ) : null}

          <SaveBar
            dirty={dirty}
            saving={!!saving}
            onSave={() => void save()}
            onCancel={() => void cancelEdits()}
          />
        </div>
      )}

      {/* Без условия: просмотр сам досматривает своё закрытие, а снятый узел
          анимировать нечем. */}
      <Lightbox
        state={lightbox}
        onIndexChange={(index) =>
          setLightbox((prev) => (prev ? { ...prev, index } : prev))
        }
        onClose={() => setLightbox(null)}
      />

      {scope.specialistId === null ? (
        <SpecialistSelectSheet
          open={specialistPickerOpen}
          onClose={() => setSpecialistPickerOpen(false)}
          selectedId={pickedSpecialist?.id ?? null}
          onSelect={(specialist) => setPickedSpecialist(specialist)}
        />
      ) : null}
    </AdminPage>
  );
}
