"use client";

import { useRef, useState } from "react";

import { ABOUT_MAX, DESCRIPTION_MAX, MAX_CONTACTS, NAME_MAX } from "@/lib/company-profile";

import { BranchesSection } from "./BranchesSection";
import { CitiesSection } from "./CitiesSection";
import { ContactsSection } from "@/components/cabinet/ContactsSection";
import { UploadFailed, UploadSpinner } from "@/components/cabinet/UploadStatus";
import { HoursSection } from "./HoursSection";
import { PhonesSection } from "./PhonesSection";
import { FIELD, Section, SectionBody, SectionHead } from "@/components/cabinet/sections";
import { Counter, ToggleSection } from "./ui";
import type { CompanyProfileController } from "./useCompanyProfile";

/**
 * Секции формы профиля: видимость, основное, контакты, время работы,
 * география, точки продаж, телефоны. Одни и те же в кабинете и в админке —
 * различия между экранами вставляются слотами, а не второй копией разметки.
 *
 * Контакты и график когда-то стояли одной секцией с полосой посередине, как в
 * Jinja-шаблоне. Теперь это две карточки: на телефоне карточка и есть
 * группировка, а полоса во всю её ширину читалась не как «дальше про другое»,
 * а как две карточки, слипшиеся по ошибке.
 *
 * Слотов четыре, и все они — то, чего у компании про себя быть не может:
 * переключатель писем о заказах (им в кабинете распоряжается /account),
 * верификация и номер компании. Ставить их сюда под флагом значило бы держать
 * в общем файле знание о том, кто его открыл.
 */

type Props = {
  profile: CompanyProfileController;
  /**
   * Сразу после карточки видимости: письма о заказах в админке. В кабинете
   * сюда встаёт метка, по которой липкая полоса узнаёт, что карточка видимости
   * ушла под неё, — это то же самое место, только пустое.
   */
  afterVisibility?: React.ReactNode;
  /** Справа от заголовка «Основная информация»: бейдж верификации в админке. */
  mainInfoBadge?: React.ReactNode;
  /** Над названием компании: номер компании в админке. */
  mainInfoMeta?: React.ReactNode;
  /** После всех секций: учётная запись компании в админке. */
  children?: React.ReactNode;
};

export function ProfileSections({
  profile,
  afterVisibility,
  mainInfoBadge,
  mainInfoMeta,
  children,
}: Props) {
  const { form, baseline, patchForm } = profile;
  if (!form) return null;

  return (
    <>
      <ToggleSection
        checked={form.isPublished}
        onChange={(value) => patchForm({ isPublished: value })}
        // Заголовком стоит состояние, а не «Видимость профиля»: слово
        // «видимость» человек и так знает, а вот опубликован он сейчас или
        // нет — это и есть вопрос, ради которого карточку читают.
        title={form.isPublished ? "Профиль опубликован" : "Профиль скрыт"}
        icon="visibility"
        offIcon="visibility_off"
        hint={
          form.isPublished
            ? "Компания и товары видны клиентам в поиске"
            : "Компания и товары не видны клиентам в поиске"
        }
      />

      {afterVisibility}

      <Section>
        <SectionHead
          icon="storefront"
          title="Основная информация"
          sub="По названию и логотипу компанию узнают в списке."
          right={mainInfoBadge}
        />
        <SectionBody className="flex flex-col items-start gap-5 md:flex-row md:gap-8">
          <LogoPicker profile={profile} />

          {/* min-w-0 — см. то же место в профиле специалиста: поле с
              field-sizing распирает колонку длинным словом без пробелов. */}
          <div className="w-full min-w-0 flex-1 space-y-4 md:space-y-5">
            {mainInfoMeta}

            <div>
              <label
                htmlFor="company-name"
                className="mb-1.5 block text-[13px] font-bold text-gray-700"
              >
                Название компании <span className="text-red-500">*</span>
              </label>
              <input
                id="company-name"
                type="text"
                maxLength={NAME_MAX}
                value={form.name}
                placeholder="Например: Мебельная фабрика"
                onChange={(event) => patchForm({ name: event.target.value })}
                className={FIELD}
              />
              <Counter value={form.name.length} max={NAME_MAX} />
            </div>

            <div>
              <label
                htmlFor="company-about"
                className="mb-1.5 block text-[13px] font-bold text-gray-700"
              >
                Краткое описание
              </label>
              <textarea
                id="company-about"
                rows={3}
                maxLength={ABOUT_MAX}
                value={form.about}
                placeholder="Кратко о компании: чем занимаетесь, ключевые преимущества"
                onChange={(event) => patchForm({ about: event.target.value })}
                className={`${FIELD} min-h-24 resize-none py-3 leading-relaxed [field-sizing:content] md:min-h-14`}
              />
              <Counter value={form.about.length} max={ABOUT_MAX} />
            </div>

            {/* Старое поле показывается, только если в нём что-то есть: пустое
                оно только путало бы — заполнять его больше не надо. */}
            {baseline?.description ? (
              <div>
                <label
                  htmlFor="company-description"
                  className="mb-1.5 block text-[13px] font-bold text-gray-700"
                >
                  Описание компании (старое)
                </label>
                <p className="mb-1.5 text-xs text-gray-400">
                  Поле больше не используется. Заполняйте «Краткое описание» выше.
                </p>
                <textarea
                  id="company-description"
                  rows={3}
                  maxLength={DESCRIPTION_MAX}
                  value={form.description}
                  placeholder="Описание компании..."
                  onChange={(event) => patchForm({ description: event.target.value })}
                  className={`${FIELD} min-h-20 resize-none py-3 leading-relaxed [field-sizing:content]`}
                />
                <Counter value={form.description.length} max={DESCRIPTION_MAX} />
              </div>
            ) : null}
          </div>
        </SectionBody>
      </Section>

      <ContactsSection
        contacts={form.contacts}
        onContactsChange={(contacts) => patchForm({ contacts })}
        max={MAX_CONTACTS}
        title="Контакты"
        sub="Почта и мессенджеры. Телефоны в отдельном блоке ниже."
        emptyText="Добавьте почту или ссылки на мессенджеры. Клиенты увидят их на странице компании."
        addLabel="Добавить контакт"
      />

      <HoursSection
        workDays={form.workDays}
        onWorkDaysChange={(workDays) => patchForm({ workDays })}
        workFrom={form.workFrom}
        workTo={form.workTo}
        onWorkHoursChange={(workFrom, workTo) => patchForm({ workFrom, workTo })}
        workHoursInvalid={profile.workHoursInvalid}
      />

      <CitiesSection
        cities={form.cities}
        allCities={profile.allCities}
        branches={profile.branches}
        isNationwide={form.isNationwide}
        onNationwideChange={(isNationwide) => patchForm({ isNationwide })}
        onAdd={profile.addCity}
        onRemove={profile.removeCity}
      />

      <BranchesSection
        branches={profile.branches}
        cities={form.cities}
        phones={form.phones}
        onSave={profile.saveBranch}
        onDelete={profile.deleteBranch}
      />

      <PhonesSection
        phones={form.phones}
        onChange={(phones) => patchForm({ phones })}
        branches={profile.branches}
        cities={form.cities}
        nextUid={profile.nextUid}
      />

      {children}
    </>
  );
}

/**
 * Логотип. На телефоне — строка: плитка со значком камеры на углу, рядом
 * подпись и две кнопки. Выше md остаётся квадрат с зоной «перетащите файл».
 *
 * Разница не косметическая. Перетаскивать на телефоне неоткуда, и сотня
 * пикселей под надпись про перетаскивание — это два поля формы, которых не
 * видно; наведения с подписью «Изменить логотип» там тоже не бывает, поэтому
 * значок камеры на углу плитки виден всегда. Ровно тот же вывод, к которому
 * пришла сетка фотографий в карточке товара.
 *
 * Удаление откладывается до «Сохранить», как и всё остальное в этой колонке, и
 * при этом сразу снимает публикацию: без логотипа профиль из поиска пропадает,
 * и узнать об этом после сохранения — значит узнать слишком поздно.
 */
function LogoPicker({ profile }: { profile: CompanyProfileController }) {
  const {
    shownLogo,
    logoDeleted,
    logoUploading,
    logoUploadError,
    retryLogoUpload,
    pickLogo,
    deleteLogo,
    undoLogoDelete,
  } = profile;
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragOver, setDragOver] = useState(false);

  return (
    <div className="flex w-full items-center gap-4 md:w-auto md:shrink-0 md:flex-col md:items-center md:gap-3">
      <div className="relative shrink-0">
        <button
          type="button"
          disabled={logoDeleted}
          onClick={() => inputRef.current?.click()}
          onDragOver={(event) => {
            event.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragOver(false);
            const file = event.dataTransfer.files[0];
            if (file) pickLogo(file);
          }}
          aria-label="Изменить логотип"
          className={`group relative flex size-20 select-none items-center justify-center overflow-hidden rounded-[18px] border bg-white transition-colors md:size-32 md:rounded-2xl lg:size-40 ${
            dragOver ? "border-primary" : "border-gray-200 md:hover:border-primary/40"
          } disabled:cursor-not-allowed`}
        >
          {shownLogo ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={shownLogo}
              alt="Логотип компании"
              className="size-full object-contain p-1.5 md:p-2"
            />
          ) : (
            <span className="material-symbols-outlined text-[36px] text-gray-400 md:text-[56px]">
              storefront
            </span>
          )}
          <span className="pointer-events-none absolute inset-0 hidden flex-col items-center justify-center gap-1 rounded-2xl bg-black/50 opacity-0 transition-opacity duration-base group-hover:opacity-100 md:flex">
            <span className="material-symbols-outlined text-[28px] text-white">
              cloud_upload
            </span>
            <span className="px-2 text-center text-xs font-medium text-white">
              Изменить логотип
            </span>
          </span>
          <UploadSpinner active={logoUploading} />
          {dragOver ? (
            <span className="pointer-events-none absolute inset-0 flex items-center justify-center rounded-2xl border-4 border-dashed border-primary bg-primary/10">
              <span className="material-symbols-outlined text-[32px] text-primary">
                upload
              </span>
            </span>
          ) : null}
        </button>
        {/* Значок камеры на углу — вход в выбор файла на телефоне: наведения
            с подписью там не бывает, а голая плитка не выглядит нажимаемой. */}
        {logoDeleted ? null : (
          <span
            aria-hidden="true"
            className="absolute -bottom-1 -right-1 flex size-[30px] items-center justify-center rounded-full border-[2.5px] border-white bg-primary text-white shadow-sm md:hidden"
          >
            <span className="material-symbols-outlined text-[15px]">photo_camera</span>
          </span>
        )}
      </div>

      <input
        ref={inputRef}
        type="file"
        className="hidden"
        accept="image/png, image/jpeg, image/webp"
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) pickLogo(file);
          event.target.value = "";
        }}
      />

      <div className="min-w-0 flex-1 md:flex-none md:text-center">
        <p className="text-[15px] font-bold text-neutral-text md:hidden">Логотип</p>
        <p className="mt-0.5 text-xs leading-snug text-neutral-text-secondary md:mt-0">
          JPG или PNG, до 2 МБ
        </p>
        {/* Кнопки «Заменить» на телефоне нет: плитка нажимается сама, а значок
            камеры на её углу и есть та кнопка. Вдвоём на 320px они не
            помещались в строку и переносились по одной. */}

        <UploadFailed error={logoUploadError} onRetry={retryLogoUpload} />
        {logoDeleted ? (
          <div className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs leading-snug text-amber-700 md:text-center">
            Будет удалён при сохранении, профиль скроется.
            <button
              type="button"
              onClick={undoLogoDelete}
              className="ml-1 font-bold underline md:hover:text-amber-900"
            >
              Отменить
            </button>
          </div>
        ) : (
          <div className="mt-2.5 flex flex-wrap gap-2 md:mt-2 md:justify-center">
            {shownLogo ? (
              <button
                type="button"
                onClick={deleteLogo}
                className="flex h-11 items-center rounded-[10px] px-1.5 text-sm font-bold text-red-500 transition-colors md:h-auto md:px-0 md:hover:text-red-700"
              >
                Удалить
              </button>
            ) : null}
          </div>
        )}
      </div>
    </div>
  );
}
