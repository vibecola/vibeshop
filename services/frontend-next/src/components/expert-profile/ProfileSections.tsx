"use client";

import { useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { useAvailability } from "@/components/availability/AvailabilityContext";
import { AvailabilityOptions } from "@/components/availability/AvailabilityOptions";
import { ContactsSection } from "@/components/cabinet/ContactsSection";
import { FieldError } from "@/components/cabinet/FieldError";
import { CityPicker } from "@/components/cabinet/CityPicker";
import {
  Counter,
  FIELD,
  Section,
  SectionBody,
  SectionCount,
  SectionHead,
  Toggle,
} from "@/components/cabinet/sections";
import { Icon } from "@/components/icons";
import {
  ABOUT_MAX,
  EXPERIENCE_MAX,
  FULL_NAME_MAX,
  MAX_CONTACTS,
  MAX_SPECIALIZATIONS,
} from "@/lib/expert-profile";

import { AvatarPicker } from "./AvatarPicker";
import { ChipPicker } from "./ChipPicker";
import { EducationSection } from "./EducationSection";
import type { ExpertProfileController } from "./useExpertProfile";

/**
 * Секции профиля специалиста, сверху вниз: видимость, кто я, что делаю, где
 * работаю, где учился, как и когда со мной связаться.
 *
 * Порядок не тот, что в Jinja-шаблоне, и это единственное осознанное отличие
 * раскладки. Там география стояла между образованием и контактами, потому что
 * секции добавляли по одной. Здесь порядок — рассказ о себе: сначала то, по
 * чему специалиста узнают в выдаче, потом то, что он умеет, и только в конце
 * способы связи, которые заполняют один раз и не трогают.
 *
 * Карточек стало больше, а не меньше: «Контактные данные» оригинала держали в
 * себе телефон, почту, время звонков и произвольные ссылки — четыре разных
 * вопроса под одним заголовком, разделённые полосами во всю ширину. На
 * телефоне карточка и есть группировка, а полоса внутри неё читается как две
 * карточки, слипшиеся по ошибке; тот же вывод уже сделан на профиле компании.
 */

export function ProfileSections({
  profile,
  afterVisibility,
  mainInfoExtra,
  children,
}: {
  profile: ExpertProfileController;
  /** Метка для липкой полосы: она узнаёт, что карточка видимости уехала. */
  afterVisibility?: React.ReactNode;
  /** Поля, которых нет у самого специалиста: роль правит только админка. */
  mainInfoExtra?: React.ReactNode;
  /** Карточки в конце списка: учётная запись и опасная зона у админки. */
  children?: React.ReactNode;
}) {
  const { form, patch, isExpert, admin, fullNameError } = profile;
  const [publicationOpen, setPublicationOpen] = useState(false);
  const [consent, setConsent] = useState(false);
  if (!form) return null;

  const isPublished = profile.profile?.is_published === true;
  const canPublish = !profile.dirty && !!profile.baseline?.fullName.trim();

  return (
    <>
      <Section>
        <SectionHead
          icon={isPublished ? "visibility" : "visibility_off"}
          title={isPublished ? "Профиль опубликован" : "Профиль скрыт"}
          sub={
            isPublished
              ? "Клиенты могут найти профиль в приложении."
              : "После публикации клиенты смогут найти профиль в приложении. Ваше имя и фото могут отображаться на сайте в подписи к опубликованным статьям."
          }
        />
        {!admin ? (
          <SectionBody>
            <button
              type="button"
              disabled={profile.saving || (!isPublished && !canPublish)}
              onClick={() => {
                if (isPublished) {
                  void profile.changePublication(false);
                } else {
                  setConsent(false);
                  setPublicationOpen(true);
                }
              }}
              className={isPublished
                ? "min-h-11 rounded-xl border border-gray-200 px-4 text-sm font-bold disabled:opacity-50"
                : "min-h-11 rounded-xl bg-primary px-4 text-sm font-bold text-white disabled:opacity-50"}
            >
              {isPublished ? "Скрыть профиль" : "Опубликовать профиль"}
            </button>
            {!isPublished && !canPublish ? (
              <p className="mt-2 text-sm text-neutral-text-secondary">
                Укажите имя и сохраните профиль перед публикацией.
              </p>
            ) : null}
          </SectionBody>
        ) : <div className="pb-4 md:pb-6" />}
      </Section>

      {!admin ? (
        <BottomSheet
          open={publicationOpen}
          onClose={() => setPublicationOpen(false)}
          dismissible={!profile.saving}
          title="Опубликовать профиль"
          footer={
            <button
              type="button"
              disabled={!consent || !canPublish || profile.saving}
              onClick={async () => {
                if (await profile.changePublication(true)) setPublicationOpen(false);
              }}
              className="min-h-12 w-full rounded-xl bg-primary px-4 text-sm font-bold text-white disabled:opacity-50"
            >
              {profile.saving ? "Публикуем…" : "Опубликовать профиль"}
            </button>
          }
        >
          <div className="space-y-3 text-sm text-neutral-text">
            <p>В приложении будут доступны заполненные данные профиля.</p>
            <ul className="list-disc space-y-1 pl-5">
              <li>ФИО и фото</li>
              <li>Описание, специализации, опыт, образование и города работы</li>
              <li>Контакты и условия работы, указанные в профиле</li>
            </ul>
            <p>Имя и фото также могут отображаться на erablaga.ru рядом с вашими публикациями.</p>
            <label className="flex min-h-11 cursor-pointer items-center gap-3 font-medium">
              <input
                type="checkbox"
                checked={consent}
                disabled={profile.saving}
                onChange={(event) => setConsent(event.target.checked)}
                className="size-5 shrink-0 rounded border-gray-300 text-primary"
              />
              Разрешаю публикацию указанных данных до того, как скрою профиль
            </label>
          </div>
        </BottomSheet>
      ) : null}

      {afterVisibility}

      {/* Занятость стоит сразу под видимостью: вопрос тот же — как меня
          показывать клиентам. Только у мастера и только в его кабинете: админ
          статус за мастера не ставит («свободен», поставленный не мастером,
          стоит столько же, сколько автоматический), а вне каркаса мастера
          контекста занятости нет вовсе, и секция не рисуется. */}
      {!isExpert && !admin ? <AvailabilitySection /> : null}

      <Section>
        <SectionHead
          icon="badge"
          title="О себе"
          sub="По фото и имени вас узнают в списке специалистов."
        />
        <SectionBody className="flex flex-col items-start gap-5 md:flex-row md:gap-8">
          <AvatarPicker profile={profile} />

          {/* min-w-0: поле «о себе» растёт по содержимому (field-sizing), и
              без него длинное слово без пробелов распирало колонку за край
              карточки — flex-элемент не сжимается уже своего содержимого. */}
          <div className="w-full min-w-0 flex-1 space-y-4 md:space-y-5">
            <div>
              <label
                htmlFor="expert-full-name"
                className="mb-1.5 block text-[13px] font-bold text-gray-700"
              >
                Фамилия Имя Отчество <span className="text-red-500">*</span>
              </label>
              <input
                id="expert-full-name"
                type="text"
                maxLength={FULL_NAME_MAX}
                value={form.fullName}
                placeholder="Иванов Иван Иванович"
                aria-invalid={fullNameError ? true : undefined}
                aria-describedby={fullNameError ? "expert-full-name-error" : undefined}
                onChange={(event) => patch({ fullName: event.target.value })}
                className={`${FIELD} ${fullNameError ? "ring-2 ring-red-400" : ""}`}
              />
              {fullNameError ? (
                <FieldError id="expert-full-name-error">{fullNameError}</FieldError>
              ) : null}
              {/* Счётчик появляется только у предела. Имя короче ста символов
                  бывает всегда, и «14 / 255» под каждым полем — это шум,
                  который перестают замечать ровно к тому моменту, когда он
                  впервые понадобится. */}
              {form.fullName.length > FULL_NAME_MAX * 0.8 ? (
                <Counter value={form.fullName.length} max={FULL_NAME_MAX} />
              ) : null}
            </div>

            <div>
              <label
                htmlFor="expert-experience"
                className="mb-1.5 block text-[13px] font-bold text-gray-700"
              >
                Опыт работы, лет
              </label>
              <input
                id="expert-experience"
                type="number"
                inputMode="numeric"
                min={0}
                max={EXPERIENCE_MAX}
                value={form.experience}
                placeholder="5"
                onChange={(event) => patch({ experience: event.target.value })}
                className={`${FIELD} tabular-nums md:max-w-40`}
              />
            </div>

            <div>
              <label
                htmlFor="expert-about"
                className="mb-1.5 block text-[13px] font-bold text-gray-700"
              >
                Коротко о себе
              </label>
              <textarea
                id="expert-about"
                rows={3}
                maxLength={ABOUT_MAX}
                value={form.about}
                placeholder="Как вы работаете, в чём сильны, с чем к вам приходят"
                onChange={(event) => patch({ about: event.target.value })}
                className={`${FIELD} min-h-24 resize-none py-3 leading-relaxed [field-sizing:content] md:min-h-14`}
              />
              <Counter value={form.about.length} max={ABOUT_MAX} />
            </div>

            {mainInfoExtra}
          </div>
        </SectionBody>
      </Section>

      <Section>
        <SectionHead
          icon="design_services"
          title="Специализация"
          sub="До трёх направлений: по ним вас находят в поиске."
          right={
            <SectionCount
              value={form.specializationIds.length}
              max={MAX_SPECIALIZATIONS}
            />
          }
        />
        <SectionBody>
          <ChipPicker
            options={profile.specializations}
            selected={form.specializationIds}
            onChange={(specializationIds) => patch({ specializationIds })}
            max={MAX_SPECIALIZATIONS}
            searchPlaceholder="Найти направление"
            emptyText="Справочник направлений не загрузился. Обновите страницу."
          />
        </SectionBody>
      </Section>

      {/* Ценовые сегменты есть только у эксперта: у мастера этого поля нет ни
          в форме, ни на сервере, и пустая карточка «пока недоступно» сообщала
          бы ему о чужом разделе. */}
      {isExpert ? (
        <Section>
          <SectionHead
            icon="payments"
            tone="amber"
            title="Ценовые сегменты"
            sub="В каком бюджете вы обычно работаете."
          />
          <SectionBody>
            <ChipPicker
              options={profile.segments}
              selected={form.segmentIds}
              onChange={(segmentIds) => patch({ segmentIds })}
              emptyText="Сегменты пока не заведены площадкой."
            />
          </SectionBody>
        </Section>
      ) : null}

      <Section>
        <SectionHead
          icon="location_on"
          title="География работы"
          sub="Города, в которых вы беретесь за заказы."
        />
        <SectionBody className="flex flex-col gap-3">
          <div className="flex items-center gap-3 rounded-xl border border-gray-100 bg-gray-50 px-3 py-2.5">
            <div className="min-w-0 flex-1">
              <p className="text-sm font-bold text-neutral-text">Работаю по всей России</p>
              <p className="mt-0.5 text-xs leading-snug text-neutral-text-secondary">
                Тогда города выбирать не нужно
              </p>
            </div>
            <Toggle
              checked={form.isNationwide}
              onChange={(isNationwide) => patch({ isNationwide })}
              label="Работа по всей России"
            />
          </div>

          <CityPicker
            cities={form.cities}
            allCities={profile.allCities}
            onAdd={(city) => patch({ cities: [...form.cities, city] })}
            onRemove={(cityId) =>
              patch({ cities: form.cities.filter((city) => city.id !== cityId) })
            }
            disabled={form.isNationwide}
            emptyText="Города не выбраны. Пока их нет, вас не найдут по городу."
          />
        </SectionBody>
      </Section>

      <EducationSection
        rows={form.education}
        onChange={(education) => patch({ education })}
        nextUid={profile.nextUid}
      />

      <Section>
        <SectionHead
          icon="call"
          tone="green"
          title="Как с вами связаться"
          sub="Телефон и почту видят клиенты на вашей странице."
        />
        <SectionBody className="flex flex-col gap-4">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div>
              <label
                htmlFor="expert-phone"
                className="mb-1.5 block text-[13px] font-bold text-gray-700"
              >
                Телефон
              </label>
              <div className="relative">
                <Icon
                  name="call"
                  className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-lg text-gray-400"
                />
                <input
                  id="expert-phone"
                  type="tel"
                  maxLength={30}
                  value={form.phone}
                  placeholder="+7 (999) 123-45-67"
                  onChange={(event) => patch({ phone: event.target.value })}
                  className={`${FIELD} pl-10 tabular-nums`}
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="expert-email"
                className="mb-1.5 block text-[13px] font-bold text-gray-700"
              >
                Почта
              </label>
              <div className="relative">
                <Icon
                  name="mail"
                  className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-lg text-gray-400"
                />
                <input
                  id="expert-email"
                  type="email"
                  maxLength={320}
                  value={form.email}
                  placeholder="mail@example.com"
                  onChange={(event) => patch({ email: event.target.value })}
                  className={`${FIELD} pl-10`}
                />
              </div>
            </div>
          </div>

          <CallTime profile={profile} />
        </SectionBody>
      </Section>

      <ContactsSection
        contacts={form.contacts}
        onContactsChange={(contacts) => patch({ contacts })}
        max={MAX_CONTACTS}
        title="Ссылки и мессенджеры"
        sub="Соцсети, мессенджеры, личный сайт."
        emptyText="Пока пусто. Ссылку на соцсеть открывают чаще, чем набирают номер."
        addLabel="Добавить ссылку"
      />

      {children}
    </>
  );
}

/**
 * Занятость мастера: свободен, занят до даты, не принимаю заказы.
 *
 * Сохраняется сразу, мимо полосы «Есть несохранённые изменения»: статус не
 * должен ждать, пока человек досохранит остальную форму, и не должен
 * откатываться её «Отменой». Поэтому он и не лежит в `form` — состояние общее
 * с меткой в каркасе (`AvailabilityContext`).
 */
function AvailabilitySection() {
  const context = useAvailability();
  if (!context) return null;
  const unconfirmed = context.availability.state === "unconfirmed";

  return (
    <Section>
      <SectionHead
        glyph={<Icon name={unconfirmed ? "schedule" : "event"} className="text-[21px]" />}
        tone={unconfirmed ? "amber" : "green"}
        title="Занятость"
        sub="Свободные мастера показываются клиентам первыми. Сохраняется сразу."
      />
      <SectionBody>
        <AvailabilityOptions />
      </SectionBody>
    </Section>
  );
}

/**
 * Время для звонков.
 *
 * Сброс стоит в строке подписи, а не рядом с полями: там он занимал полсотни
 * пикселей, и родное поле времени на iPhone показывало «09:» вместо «09:00» —
 * ровно то, что уже чинили в графике работы компании.
 */
function CallTime({ profile }: { profile: ExpertProfileController }) {
  const { form, patch, callTimeInvalid } = profile;
  if (!form) return null;
  const filled = !!form.callFrom || !!form.callTo;

  return (
    <div>
      <div className="mb-1.5 flex items-end justify-between gap-3">
        <div className="min-w-0">
          <span className="block text-[13px] font-bold text-gray-700">
            Когда вам удобно звонить
          </span>
          <span className="mt-0.5 block text-xs leading-snug text-neutral-text-secondary">
            Клиенты увидят это время на вашей странице
          </span>
        </div>
        {filled ? (
          <button
            type="button"
            onClick={() => patch({ callFrom: "", callTo: "" })}
            className="shrink-0 text-[13px] font-bold text-gray-400 transition-colors md:hover:text-red-500"
          >
            Сбросить
          </button>
        ) : null}
      </div>

      <div className="flex items-center gap-2">
        <input
          type="time"
          value={form.callFrom}
          aria-label="Начало приёма звонков"
          onChange={(event) => patch({ callFrom: event.target.value })}
          className={`${FIELD} flex-1 tabular-nums`}
        />
        <span className="shrink-0 text-sm font-bold text-gray-400">до</span>
        <input
          type="time"
          value={form.callTo}
          aria-label="Конец приёма звонков"
          onChange={(event) => patch({ callTo: event.target.value })}
          className={`${FIELD} flex-1 tabular-nums`}
        />
      </div>

      {callTimeInvalid ? (
        <p className="mt-1.5 flex items-start gap-1.5 text-xs leading-snug text-red-500">
          <Icon name="error" className="mt-px shrink-0 text-sm" />
          Окончание должно быть позже начала.
        </p>
      ) : null}
    </div>
  );
}
