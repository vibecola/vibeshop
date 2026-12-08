"use client";

import { Section, SectionHead } from "@/components/cabinet/sections";
import { Icon } from "@/components/icons";

import { Rows, SettingRow } from "./rows";

/**
 * Вход в инструкцию по установке кабинета на устройство.
 *
 * В установленном приложении карточки нет: предлагать поставить то, что уже
 * открыто, незачем. Прячет её CSS по классу `pwa-standalone`, а не условие в
 * разметке: класс стоит до первой отрисовки, а условие из эффекта показало бы
 * карточку на кадр и убрало.
 */
export function InstallSection({ onOpen }: { onOpen: () => void }) {
  return (
    <Section className="[html.pwa-standalone_&]:hidden">
      <SectionHead
        glyph={<Icon name="download" className="text-[21px]" />}
        title="Приложение"
        sub="Кабинет со своим значком, без адресной строки"
      />
      <Rows>
        <SettingRow
          label="Установить на это устройство"
          hint="Покажем шаги для вашего браузера"
          onClick={onOpen}
        />
      </Rows>
    </Section>
  );
}
