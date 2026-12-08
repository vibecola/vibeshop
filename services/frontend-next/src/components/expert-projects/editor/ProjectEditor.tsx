"use client";

import { useEffect, useRef, useState } from "react";

import { useTrack } from "@/components/cabinet/CabinetUserProvider";
import { useAutoGrow } from "@/components/cabinet/useAutoGrow";
import { useMainScrolled } from "@/components/cabinet/useMainScrolled";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon, type IconName } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import type { ProjectScope } from "@/lib/expert-project-scope";
import type { HiddenReason } from "@/lib/visibility";
import { HiddenNotice } from "@/components/cabinet/HiddenNotice";
import { PublishButtons } from "@/components/cabinet/PublishButtons";
import { StatusPill } from "@/components/cabinet/StatusPill";
import { FieldError, focusField } from "@/components/cabinet/FieldError";
import {
  normalizeProduct,
  sameProducts,
  saveProducts,
  type PickedProduct,
} from "@/lib/interior-products";
import {
  createProject,
  deleteImage,
  deletePlan,
  deleteProject,
  emptyForm,
  fetchAttributeTypes,
  fetchPlans,
  fetchProject,
  formFromProject,
  MAX_PHOTOS,
  normalizeDegrees,
  photoFromServer,
  planFromServer,
  PROJECT_TYPES,
  reorderImages,
  reorderPlans,
  rotateImage,
  sameForm,
  samePhotos,
  samePlans,
  saveAttributes,
  attachImages,
  attachPlans,
  attachUploadedPhotos,
  attachUploadedPlans,
  unfinishedUploads,
  updateProject,
  uploadImageFile,
  uploadPlanFile,
  type AttributeType,
  type EditorPhoto,
  type EditorPlan,
  type ProjectForm,
} from "@/lib/portfolio-project";
import { kept } from "@/lib/pending-delete";

import { AttributesSection } from "./AttributesSection";
import { ObjectSection } from "./ObjectSection";
import { objectFieldError, objectPayload } from "@/lib/project-object";
import { EditorSkeleton } from "./EditorSkeleton";
import { Lightbox } from "./Lightbox";
import { PhotosSection } from "./PhotosSection";
import { PlansSection } from "./PlansSection";
import { ProductsSection } from "./ProductsSection";
import { TechnologiesSection } from "./TechnologiesSection";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";
import { PageColumn } from "@/components/cabinet/PageColumn";
import Link from "next/link";

/**
 * Добавление и редактирование работы специалиста — порт expert-project.js
 * (1430 строк, портфолио) и expert-idea.js (1045 строк, сборные интерьеры)
 * вместе с их шаблонами.
 *
 * Редактор один на оба раздела: на сервере это одна сущность (`/api/projects/me`
 * плюс поле `is_idea`), и совпадает у них почти всё — название, описание, тип,
 * фотографии, характеристики, публикация, порядок запросов при сохранении. Два
 * оригинала уже разошлись там, где расходиться не должны были: интерьеры
 * удаляли фото сразу по нажатию корзины, портфолио — при сохранении; интерьеры
 * не спрашивали про несохранённые правки при уходе со страницы. Различия,
 * которые настоящие, приезжают областью (`ProjectScope`): планировки и
 * технологии есть только у портфолио, товары — только у интерьера.
 *
 * Данные грузятся в браузере, а не на сервере: страница закрыта авторизацией,
 * краулеру её не видно, и ставить запрос перед первым байтом незачем. Пока
 * данные едут, на месте формы стоит скелетон — так же, как в оригинале.
 *
 * «Есть изменения» — это сравнение с сохранённым снимком (`baseline`), а не
 * флаг: флаг расходится с правдой в момент, когда человек вернул прежнее
 * значение руками, и «Сохранить» остаётся гореть над формой, где менять нечего.
 *
 * Порядок сохранения продиктован api-server. `ProjectCreate` не принимает
 * `is_published` вовсе — новый проект всегда черновик, поэтому публикация идёт
 * вторым запросом и обязательно после загрузки фотографий: публиковать проект
 * без фото запрещено и здесь, и на сервере.
 *
 * **Кнопки сохранения две, и обе сохраняют**: «В черновик» и «Опубликовать» —
 * одно действие с разным ответом на вопрос «показывать ли работу людям».
 * Тумблера состояния нет ни на одной ширине: он был лишним шагом
 * («переключить, потом сохранить»). Подписи и гашение держит
 * `PublishButtons`, общий с карточкой товара, а записывает один
 * `save(publishAs)`.
 *
 * Стоят они по-разному. На телефоне — в липкой полосе внизу, под большим
 * пальцем; полоса `sticky`, а не `fixed`, и без своего отступа под нижнюю
 * панель: `<main>` кабинета уже укорочен на её высоту. На широком экране — в
 * верхней полосе, тоже липкой: взгляд на мониторе живёт рядом с названием, а
 * долистав до характеристик, за кнопкой не надо возвращаться наверх.
 *
 * Верхняя полоса одна на все ширины и оба состояния: до прокрутки ссылка
 * назад, после — название, на телефоне ещё плашка состояния. «Отменить» стоит
 * в ней же, отдельно от сохранения: рядом с «Опубликовать» откат читался бы
 * равным по весу выбором. «Удалить» — под формой: красная кнопка в ряду
 * сохранения — то же самое, только опаснее.
 */

type Props = {
  scope: ProjectScope;
  /**
   * Почему люди не видят ни одной работы специалиста
   * (`specialistHiddenReasons`). Считает страница по карточке из гейта.
   */
  hiddenReasons?: HiddenReason[];
} & ({ mode: "create" } | { mode: "edit"; projectId: number });

type SaveStage = { label: string; icon: IconName };

export function ProjectEditor(props: Props) {
  const { scope, hiddenReasons: specialistReasons = [] } = props;
  const showToast = useToast();
  const confirm = useConfirm();
  const track = useTrack();
  const phone = usePhone();

  const [projectId, setProjectId] = useState<number | null>(
    props.mode === "edit" ? props.projectId : null,
  );
  const [loading, setLoading] = useState(props.mode === "edit");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [types, setTypes] = useState<AttributeType[]>([]);

  const [form, setForm] = useState<ProjectForm>(emptyForm);
  /** Ошибка названия под полем; снимается первым изменением. */
  const [nameError, setNameError] = useState<string | null>(null);
  // Ошибки «Об объекте» показываются после попытки сохранить, не на вводе.
  const [objectErrorsShown, setObjectErrorsShown] = useState(false);
  /**
   * Чего не хватает для публикации: полоса над разделами, а не тост. Тост
   * гас через четыре секунды, а «добавьте фото» относится к разделу ниже по
   * форме, и полоса заодно ведёт к нему.
   */
  const [publishError, setPublishError] = useState<string | null>(null);
  const [photos, setPhotos] = useState<EditorPhoto[]>([]);
  const [plans, setPlans] = useState<EditorPlan[]>([]);
  const [products, setProducts] = useState<PickedProduct[]>([]);
  // Снял ли работу модератор (`is_active: false`). Правит это только админ,
  // поэтому значение приходит с загрузкой и сохранением не меняется.
  const [blocked, setBlocked] = useState(false);

  // Снимок последнего сохранённого состояния. У нового проекта это пустая
  // форма: пока человек ничего не ввёл, уходить с неё можно без вопросов.
  const [baseline, setBaseline] = useState<{
    form: ProjectForm;
    photos: EditorPhoto[];
    plans: EditorPlan[];
    products: PickedProduct[];
  }>(() => ({ form: emptyForm(), photos: [], plans: [], products: [] }));

  const [saving, setSaving] = useState<SaveStage | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [lightbox, setLightbox] = useState<{ images: string[]; index: number } | null>(
    null,
  );

  /**
   * У верхней полосы два разных момента, и мерить их одной меткой нельзя.
   *
   * **Фон** нужен, как только под полосу поехало хоть что-нибудь: до этого она
   * прозрачная, и заголовок, проезжая под ней, накладывается на ссылку назад
   * буквой на букву. Этот сигнал общий на весь кабинет — `useMainScrolled`.
   *
   * **Название** полоса забирает позже: когда заголовок ушёл совсем. Иначе имя
   * работы стояло бы на экране дважды. Это считает наблюдатель за меткой в
   * конце заголовка, а не сравнение прокрутки с числом: число было бы высотой
   * заголовка, записанной второй раз рядом с CSS.
   */
  const scrolled = useMainScrolled();
  const descriptionRef = useAutoGrow(form.description);
  const topbarRef = useRef<HTMLDivElement>(null);
  const headerEndRef = useRef<HTMLDivElement>(null);
  const [headerGone, setHeaderGone] = useState(false);

  useEffect(() => {
    const sentinel = headerEndRef.current;
    const bar = topbarRef.current;
    if (!sentinel || !bar) return;
    // Куда полоса встанет, прилипнув: верх области прокрутки плюс её высота.
    // Верх области прокрутки — это верх `<main>` без добавок: верхнюю
    // безопасную зону держит колонка вокруг него, а не он сам.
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

  const dirty =
    !sameForm(form, baseline.form) ||
    !samePhotos(photos, baseline.photos) ||
    !samePlans(plans, baseline.plans) ||
    !sameProducts(products, baseline.products);

  // ─── Загрузка ─────────────────────────────────────────────────

  useEffect(() => {
    let alive = true;
    fetchAttributeTypes().then((list) => {
      if (alive) setTypes(list);
    });
    return () => {
      alive = false;
    };
  }, []);

  const editId = props.mode === "edit" ? props.projectId : null;

  useEffect(() => {
    if (editId === null) return;
    let alive = true;
    const id = editId;

    (async () => {
      try {
        // Планировки лежат в отдельной ручке, поэтому запрашиваются рядом, а не
        // после: две последовательные загрузки удваивают ожидание на пустом
        // месте. У интерьера планировок нет вовсе, и ручку он не зовёт.
        const [project, planList] = await Promise.all([
          fetchProject(id),
          scope.sections.plans ? fetchPlans(id) : Promise.resolve([]),
        ]);
        if (!alive) return;

        const nextForm = formFromProject(project);
        const nextPhotos = (project.images ?? [])
          .slice()
          .sort((a, b) => a.sort_order - b.sort_order)
          .map(photoFromServer);
        const nextPlans = planList
          .slice()
          .sort((a, b) => a.sort_order - b.sort_order)
          .map(planFromServer);
        // Товары приезжают вместе с проектом. Строка без идентификатора
        // отбрасывается: привязать её всё равно не к чему, а в сетке она была
        // бы карточкой, которая никуда не ведёт.
        const nextProducts = (project.products ?? [])
          .map(normalizeProduct)
          .filter((product): product is PickedProduct => product !== null);

        setForm(nextForm);
        setPhotos(nextPhotos);
        setPlans(nextPlans);
        setProducts(nextProducts);
        setBlocked(project.is_active === false);
        setBaseline({
          form: nextForm,
          photos: nextPhotos,
          plans: nextPlans,
          products: nextProducts,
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
  // проекта: показать поле надо, иначе заполненное значение молча исчезнет.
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

  const { leave } = useUnsavedGuard(dirty && !saving);

  // ─── Действия формы ───────────────────────────────────────────

  function patch(next: Partial<ProjectForm>) {
    setForm((prev) => ({ ...prev, ...next }));
  }

  async function resetChanges() {
    const ok = await confirm({
      title: "Сбросить изменения?",
      message:
        "Все несохранённые изменения будут удалены, и форма вернётся к последней сохранённой версии.",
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
    for (const plan of plans) {
      if (plan.file && plan.url?.startsWith("blob:")) URL.revokeObjectURL(plan.url);
    }

    setForm(baseline.form);
    setPhotos(baseline.photos);
    setPlans(baseline.plans);
    setProducts(baseline.products);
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
      await deleteProject(projectId);
      // Полная навигация, а не роутер: страница уходит целиком. Через `leave`,
      // потому что удалённая работа правок уже не держит — второй вопрос
      // «есть несохранённые изменения» здесь был бы бессмысленным.
      leave(scope.listHref);
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Не удалось удалить", "error");
      setDeleting(false);
    }
  }

  /**
   * Чего не хватает для публикации, или `null`, если хватает всего.
   *
   * Одна функция на переключатель и на сохранение: два списка условий в двух
   * местах разошлись бы, и человек получил бы разрешение включить публикацию, а
   * потом отказ её сохранить.
   */
  function publishBlocker(): string | null {
    if (kept(photos).length === 0) return "Для публикации добавьте хотя бы одно фото";
    if (scope.editor.publishNeedsProduct && products.length === 0) {
      return "Для публикации добавьте хотя бы один товар из каталога";
    }
    return null;
  }

  // Полоса «чего не хватает» снимается сама, как только причина исчезла:
  // добавили фото или товар, и напоминание о том, чего уже хватает, только
  // мешало бы.
  const blockerNow = publishBlocker();
  useEffect(() => {
    if (publishError && !blockerNow) setPublishError(null);
  }, [publishError, blockerNow]);

  // ─── Сохранение ───────────────────────────────────────────────

  /**
   * `publishAs` приходит с кнопок сохранения (`PublishButtons`): состояние
   * выбирают не тумблером, а самим сохранением — «В черновик» и «Опубликовать»
   * это одно действие с разным ответом на вопрос «показывать ли людям».
   * Значение идёт аргументом, а не через `patch` перед вызовом: состояние
   * React обновляет асинхронно, и сохранение уехало бы с прежним флагом.
   */
  async function save(publishAs: boolean) {
    const name = form.name.trim();
    if (!name) {
      setNameError(`Введите ${scope.editor.nameLabel.toLowerCase()}`);
      focusField("project-name");
      return;
    }
    const objectError = scope.sections.object ? objectFieldError(form.object) : null;
    if (objectError) {
      setObjectErrorsShown(true);
      focusField(`object-${objectError.field}`);
      return;
    }

    // Фото и планировки грузятся сразу при выборе, а привязываются здесь.
    // Сохранять раньше, чем они доехали, нечего: проект ушёл бы без части
    // файлов, а человек думал бы, что сохранил всё.
    const photosState = unfinishedUploads(photos);
    const plansState = unfinishedUploads(plans);
    if (photosState === "uploading" || plansState === "uploading") {
      showToast(
        photosState === "uploading"
          ? "Подождите, фото ещё загружаются"
          : "Подождите, планировки ещё загружаются",
        "warning",
      );
      return;
    }
    if (photosState === "failed") {
      showToast("Не все фото загрузились: нажмите «Повторить» на фото или удалите его", "error");
      return;
    }
    if (plansState === "failed") {
      showToast(
        "Не все планировки загрузились: нажмите «Повторить» на файле или удалите его",
        "error",
      );
      return;
    }

    const wantsPublish = publishAs;
    if (wantsPublish) {
      const blocker = publishBlocker();
      if (blocker) {
        setPublishError(blocker);
        focusField(kept(photos).length === 0 ? "project-photos" : "project-products");
        return;
      }
    }
    setPublishError(null);
    // Поле формы идёт за выбором: оно входит в снимок, с которым сравнивают
    // «есть изменения».
    if (publishAs !== form.isPublished) {
      patch({ isPublished: publishAs });
    }

    setSaving({ label: "Сохранение...", icon: "hourglass_empty" });
    try {
      const payload = {
        name,
        description: form.description.trim() || null,
        type: form.type,
        technologies: [...form.technologies],
        ...(scope.sections.object ? objectPayload(form.object) : {}),
      };

      let id = projectId;
      if (id === null) {
        const created = await createProject(payload, scope.isIdea);
        id = created.id;
        setProjectId(id);
      } else {
        // `is_published` уезжает здесь только при снятии публикации: включить
        // её можно лишь после того, как фотографии доехали, — ниже.
        await updateProject(id, {
          ...payload,
          ...(wantsPublish ? {} : { is_published: false }),
        });
      }

      const attributes = form.activeAttributeIds
        .map((typeId) => ({ type_id: typeId, value: (form.attributes[typeId] ?? "").trim() }))
        .filter((attr) => attr.value);
      await saveAttributes(id, attributes);

      // Товары уезжают набором целиком: ручка принимает список, а не правки к
      // нему. Запрос пропускается, когда набор не трогали. У нового интерьера
      // снимок пуст, поэтому любой выбранный товар — уже изменение, а пустой
      // список записывать нечем и незачем.
      if (scope.sections.products && !sameProducts(products, baseline.products)) {
        await saveProducts(
          id,
          products.map((product) => product.id),
        );
      }

      // Удаления применяем до привязки новых фото: место в лимите 20
      // фотографий освобождается раньше, чем занимается. Серые плитки уходят
      // из формы здесь же; новое фото, помеченное к удалению, просто не
      // привязывается. Файл в бакете сервер при удалении не трогает — тот же
      // файл мог быть только что загружен в эту форму заново.
      for (const photo of photos) {
        if (!photo.deleted) continue;
        if (photo.id) await deleteImage(id, photo.id).catch(() => undefined);
        if (photo.url.startsWith("blob:")) URL.revokeObjectURL(photo.url);
      }
      for (const plan of plans) {
        if (!plan.deleted) continue;
        if (plan.id) await deletePlan(id, plan.id).catch(() => undefined);
        if (plan.url?.startsWith("blob:")) URL.revokeObjectURL(plan.url);
      }
      const livePhotos = kept(photos);
      const livePlans = kept(plans);
      setPhotos(livePhotos);
      setPlans(livePlans);

      // Файлы уже на сервере (загрузились при выборе): здесь их адреса
      // привязываются к проекту, по запросу на раздел. Порядок и поворот
      // применяются ниже по `id`, которые вернул сервер.
      const projectKey = id;
      const savedPhotos = await attachUploadedPhotos(livePhotos, (images) =>
        attachImages(projectKey, images),
      );
      setPhotos(savedPhotos);
      const savedPlans = await attachUploadedPlans(livePlans, (files) =>
        attachPlans(projectKey, files),
      );
      setPlans(savedPlans);

      const ordered = savedPhotos.filter((photo) => photo.id);
      if (ordered.length) {
        await reorderImages(
          id,
          ordered.map((photo, index) => ({ id: photo.id as number, sort_order: index })),
        );
      }
      const orderedPlans = savedPlans.filter((plan) => plan.id);
      if (orderedPlans.length) {
        await reorderPlans(
          id,
          orderedPlans.map((plan, index) => ({ id: plan.id as number, sort_order: index })),
        );
      }

      const rotated = await applyRotations(id, savedPhotos);

      if (wantsPublish) {
        await updateProject(id, { is_published: true });
        // Событие — про переход в опубликованные, а не про каждое сохранение
        // уже опубликованного: иначе цель считает правки, а не публикации.
        if (!baseline.form.isPublished) {
          track("project_published", { kind: scope.isIdea ? "interior" : "portfolio" });
        }
      }

      const nextForm: ProjectForm = {
        ...form,
        name,
        description: form.description.trim(),
        isPublished: wantsPublish,
      };
      setForm(nextForm);
      setPhotos(rotated);
      setPlans(savedPlans);
      setBaseline({
        form: nextForm,
        photos: rotated,
        plans: savedPlans,
        products: [...products],
      });

      showToast(scope.editor.savedToast, "success");

      // Адрес переписываем без перезагрузки: человек остаётся в форме, но
      // обновление страницы и «поделиться ссылкой» уже ведут на эту работу.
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
      const image = await rotateImage(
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
    props.mode === "edit" ? scope.editor.editTitle : scope.editor.createTitle;

  /**
   * Состояние берётся из СОХРАНЁННОГО снимка, а не из формы. У нового проекта
   * `emptyForm` включает публикацию заранее («человек пришёл показать работу»),
   * и кнопка, смотрящая в форму, назвала бы себя «Сохранить» там, где работы
   * ещё нет вовсе. Кнопки отвечают на вопрос «что с ней станет», а он считается
   * от того, что уже лежит на сервере.
   */
  const savedOnServer = projectId !== null;
  const savedPublished = savedOnServer && baseline.form.isPublished;

  /**
   * Почему опубликованную работу не видят люди (NEC-412). Считается от
   * сохранённого снимка, как и плашка состояния: у черновика объяснять нечего,
   * а посреди правки публикация на экране ещё не случилась.
   */
  const hiddenReasons: HiddenReason[] = savedPublished
    ? [...(blocked ? (["project_blocked"] as const) : []), ...specialistReasons]
    : [];
  /**
   * Кнопки сохранения: полоса внизу на телефоне, шапка на широком экране.
   * Таблицу подписей и правило гашения держит `PublishButtons`, одна на оба
   * редактора — товара и работы.
   */
  const publishButtons = (layout: "bar" | "header") => (
    <PublishButtons
      layout={layout}
      savedOnServer={savedOnServer}
      savedPublished={savedPublished}
      dirty={dirty}
      busy={!!saving}
      progress={
        saving ? (
          <>
            <Icon name={saving.icon} className="text-xl" />
            {saving.label}
          </>
        ) : null
      }
      onSave={save}
    />
  );

  return (
    <PageColumn>
      {/* Одна полоса на оба состояния, а не две под медиазапросом: до прокрутки
          это обычная ссылка назад, уехал заголовок — та же полоса получает фон
          и забирает в себя название, состояние и откат. Двумя полосами это
          разъехалось бы на первой правке отступа.

          Полоса — прямой ребёнок колонки страницы: `sticky` не выходит за
          пределы родителя, и вложенная в блок заголовка она уехала бы вместе с
          ним ровно тогда, когда обязана прилипнуть.

          Липкая она на любой ширине: на широком экране в ней стоит сохранение.
          Сверху, а не снизу, как на телефоне: там полосу выбирает большой
          палец, здесь взгляд, а он на мониторе живёт рядом с названием. */}
      <div
        ref={topbarRef}
        className={`sticky top-0 z-30 -mx-4 flex h-[52px] items-center gap-2.5 px-4 transition-colors md:-mx-8 md:h-16 md:gap-3 md:px-8 ${
          scrolled
            ? "border-b border-gray-100 bg-white/92 backdrop-blur dark:border-gray-700 dark:bg-[#111a22]/92"
            : "border-b border-transparent"
        }`}
      >
        <Link prefetch={false}
          href={scope.listHref}
          aria-label={scope.editor.backLabel}
          className="flex shrink-0 items-center gap-1 text-sm font-medium text-neutral-text-secondary transition-colors hover:text-primary dark:text-gray-400"
        >
          <Icon name="arrow_back" className="text-lg" />
          <span className={headerGone ? "hidden md:inline" : undefined}>
            {scope.editor.backLabel}
          </span>
        </Link>

        <span
          className={`min-w-0 flex-1 truncate text-sm font-bold text-neutral-text dark:text-white ${
            headerGone ? "" : "hidden"
          }`}
        >
          {form.name.trim() || title}
        </span>

        {/* Плашка состояния — то, что осталось от тумблера: на телефоне
            состояние теперь только читают, а меняют кнопкой внизу. Пока есть
            несохранённое, плашка уступает место откату: она показывает
            СОХРАНЁННОЕ состояние, то есть посреди правки говорила бы не про то,
            что на экране, а вдвоём в 390 точках они не помещаются. */}
        {headerGone && !dirty && savedOnServer && !loading ? (
          <StatusPill
            state={savedPublished ? (hiddenReasons.length ? "hidden" : "published") : "draft"}
            label={savedPublished ? (hiddenReasons.length ? "Не виден" : "Опубликован") : "Черновик"}
            className="shrink-0 md:hidden"
          />
        ) : null}

        {/* Откат стоит здесь, а не в полосе внизу: там живёт сохранение, и
            «Отменить» рядом с «Опубликовать» читалось бы равным по весу
            выбором. Появляется, только когда откатывать есть что. У нового
            проекта его нет вовсе: отменить там значит уйти к списку, а это уже
            умеет ссылка назад. */}
        <div className="ml-auto flex shrink-0 items-center gap-3">
          {props.mode === "edit" && dirty ? (
            <button
              type="button"
              onClick={resetChanges}
              disabled={!!saving}
              className="flex shrink-0 items-center gap-1 rounded-lg border border-gray-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-gray-500 transition-colors hover:bg-gray-50 disabled:opacity-40 md:h-10 md:gap-1.5 md:px-4 md:text-sm dark:border-gray-600 dark:bg-gray-800 dark:text-gray-400 dark:hover:bg-gray-700"
            >
              <Icon name="undo" className="text-base" />
              Отменить
            </button>
          ) : null}
          {!phone && !loading && !loadError ? publishButtons("header") : null}
        </div>
      </div>

      <div className="flex flex-col gap-4">
        <h1 className="text-3xl font-bold leading-tight tracking-tight text-neutral-text md:text-4xl dark:text-white">
          {title}
        </h1>

        {/* Метка конца заголовка: по ней полоса наверху понимает, что пора
            подобрать название под себя. Наблюдатель, а не сравнение прокрутки с
            числом: число было бы высотой заголовка, записанной второй раз
            рядом с CSS. */}
        <div ref={headerEndRef} aria-hidden="true" className="h-px" />
      </div>

      {publishError ? (
        <p
          role="alert"
          className="flex items-start gap-2 rounded-lg border border-red-100 bg-red-50 px-4 py-3 text-sm font-medium text-red-600"
        >
          <Icon name="error" className="mt-px shrink-0 text-lg" />
          <span>{publishError}</span>
        </p>
      ) : null}

      {!loading && !loadError ? (
        <HiddenNotice
          title={`Люди не видят этот ${scope.list.words.one}`}
          lead="Он опубликован, но людям пока не показывается."
          items={hiddenReasons.map((reason) => ({
            reason,
            href:
              reason === "specialist_hidden"
                ? "/expert/profile"
                : reason === "project_blocked"
                  ? "/expert/support"
                  : undefined,
          }))}
        />
      ) : null}

      {loading ? <EditorSkeleton /> : null}

      {!loading && loadError ? (
        <div className="flex flex-col items-center justify-center gap-4 py-16 text-center">
          <Icon name="error" className="text-5xl text-red-400" />
          <div className="flex flex-col gap-1">
            <p className="font-semibold text-neutral-text dark:text-white">{loadError}</p>
            <p className="text-sm text-neutral-text-secondary dark:text-gray-400">
              Проверьте соединение и попробуйте открыть страницу снова.
            </p>
          </div>
          <Link prefetch={false}
            href={scope.listHref}
            className="text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
          >
            {scope.editor.backFromError}
          </Link>
        </div>
      ) : null}

      {!loading && !loadError ? (
        <div className="flex flex-col gap-6">
          <section className="rounded-xl border border-gray-100 bg-white p-5 shadow-sm md:p-8 dark:border-gray-700 dark:bg-[#1a2632]">
            <h2 className="mb-5 flex items-center gap-2 text-base font-bold text-neutral-text dark:text-white">
              <Icon name="edit_note" className="text-[22px] text-primary" />
              Основная информация
            </h2>

            <div className="space-y-5">
              <div>
                <label
                  htmlFor="project-name"
                  className="mb-1.5 block text-sm font-medium text-gray-700 dark:text-gray-300"
                >
                  {scope.editor.nameLabel} <span className="text-red-500">*</span>
                </label>
                <input
                  id="project-name"
                  type="text"
                  maxLength={150}
                  value={form.name}
                  aria-invalid={nameError ? true : undefined}
                  aria-describedby={nameError ? "project-name-error" : undefined}
                  onChange={(event) => {
                    patch({ name: event.target.value });
                    if (nameError) setNameError(null);
                  }}
                  placeholder={scope.editor.namePlaceholder}
                  className={`block w-full rounded-lg border-none bg-[#f0f2f4] px-4 py-3 text-base text-gray-900 transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary dark:bg-gray-800 dark:text-white dark:focus:bg-gray-900 ${
                    nameError ? "ring-2 ring-red-400" : ""
                  }`}
                />
                {nameError ? <FieldError id="project-name-error">{nameError}</FieldError> : null}
                <p className="mt-1 text-right text-xs text-gray-400">
                  {form.name.length}/150
                </p>
              </div>

              <div>
                <label
                  htmlFor="project-description"
                  className="mb-1.5 block text-sm font-medium text-gray-700 dark:text-gray-300"
                >
                  {scope.editor.descriptionLabel}
                </label>
                <textarea
                  id="project-description"
                  ref={descriptionRef}
                  rows={4}
                  maxLength={2000}
                  value={form.description}
                  onChange={(event) => patch({ description: event.target.value })}
                  placeholder={scope.editor.descriptionPlaceholder}
                  className="block w-full resize-none overflow-hidden rounded-lg border-none bg-[#f0f2f4] px-4 py-3 text-sm text-gray-900 transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary dark:bg-gray-800 dark:text-white dark:focus:bg-gray-900"
                />
                <p className="mt-1 text-right text-xs text-gray-400">
                  {form.description.length}/2000
                </p>
              </div>

              <div className="border-t border-gray-100 pt-2 dark:border-gray-700">
                <p className="mb-2 text-sm font-medium text-gray-700 dark:text-gray-300">
                  Тип проекта
                </p>
                {/* Три плитки в ряд на любой ширине, значок над названием.
                    Столбиком на телефоне это занимало треть экрана ради выбора
                    из трёх, а второй строкой в каждой плитке стоял пересказ
                    названия. Раскладка одна на все ширины: три коротких
                    подписи помещаются и в 320px, а вторая раскладка означала бы
                    второе место, где решают, как выглядит этот выбор. */}
                <div className="grid grid-cols-3 gap-2">
                  {PROJECT_TYPES.map((type) => {
                    const active = form.type === type.value;
                    return (
                      <button
                        key={type.value}
                        type="button"
                        aria-pressed={active}
                        onClick={() => patch({ type: type.value })}
                        className={`flex flex-col items-center justify-start gap-1.5 rounded-lg border-2 px-2 py-2.5 text-center transition-all ${
                          active
                            ? "border-primary bg-primary/5 dark:bg-primary/10"
                            : "border-gray-200 bg-gray-50 dark:border-gray-600 dark:bg-gray-800/50"
                        }`}
                      >
                        <Icon
                          name={type.icon}
                          className={`shrink-0 text-[22px] transition-colors ${
                            active ? "text-primary" : "text-gray-400"
                          }`}
                        />
                        <span
                          className={`text-xs font-semibold leading-tight transition-colors ${
                            active ? "text-primary" : "text-gray-700 dark:text-gray-200"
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
            onUpload={uploadImageFile}
            onZoom={(index) => {
              const live = kept(photos);
              setLightbox({
                images: live.map((photo) => photo.url),
                index: Math.max(0, live.indexOf(photos[index])),
              });
            }}
          />

          {/* Товары стоят сразу за фотографиями: у интерьера это его смысл, а
              не дополнение к нему. Характеристики — уточнение к тому и другому,
              и уходят ниже. */}
          {scope.sections.products ? (
            <ProductsSection products={products} onChange={setProducts} />
          ) : null}

          {scope.sections.plans ? (
            <PlansSection
              plans={plans}
              onChange={setPlans}
              onUpload={uploadPlanFile}
              onZoom={(plan) => {
                const images = plans
                  .filter((item) => !item.deleted && !item.isPdf && item.url)
                  .map((item) => item.url as string);
                const index = Math.max(0, images.indexOf(plan.url ?? ""));
                setLightbox({ images, index });
              }}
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

          {scope.sections.object ? (
            <ObjectSection
              value={form.object}
              onChange={(object) => patch({ object })}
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
        </div>
      ) : null}

      {/* Опасное и редкое — под формой, а не рядом с сохранением, на любой
          ширине: красная кнопка в одном ряду с «Опубликовать» читается равным
          по весу выбором, а удаляют работу однажды и намеренно. */}
      {props.mode === "edit" && !loading && !loadError ? (
        <button
          type="button"
          onClick={removeProject}
          disabled={deleting || !!saving}
          className="flex h-11 w-full items-center justify-center gap-1.5 rounded-lg border border-red-200 bg-white text-sm font-medium text-red-500 transition-colors hover:bg-red-50 disabled:opacity-40 md:h-10 md:w-auto md:self-start md:px-4 dark:border-red-800 dark:bg-gray-800 dark:text-red-400 dark:hover:bg-red-900/30"
        >
          <Icon name="delete" className="text-lg" />
          Удалить {scope.list.words.one}
        </button>
      ) : null}

      {/* Липкая полоса сохранения на телефоне. Отрицательные поля по горизонтали
          растягивают её от края до края, `sticky` держит у нижней границы
          прокручиваемого `<main>`. Своего отступа под нижнюю панель у полосы
          нет: `<main>` кабинета уже укорочен на её высоту, а второй отступ
          повесил бы полосу в воздухе посреди формы. */}
      {phone && !loading && !loadError ? (
        <div className="sticky bottom-0 -mx-4 mt-2 flex items-center gap-2.5 border-t border-gray-100 bg-white/95 px-4 py-3 backdrop-blur dark:border-gray-700 dark:bg-[#111a22]/95">
          {publishButtons("bar")}
        </div>
      ) : null}

      {/* Без условия: просмотр сам досматривает своё закрытие, а снятый узел
          анимировать нечем. */}
      <Lightbox
        state={lightbox}
        onIndexChange={(index) => setLightbox((prev) => (prev ? { ...prev, index } : prev))}
        onClose={() => setLightbox(null)}
      />
    </PageColumn>
  );
}
