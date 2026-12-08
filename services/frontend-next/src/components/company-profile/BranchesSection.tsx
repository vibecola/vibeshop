"use client";

import { useState } from "react";

import { useToast } from "@/components/ui/Toast";
import {
  branchLabel,
  MAX_BRANCHES,
  pluralPhones,
  type Branch,
  type City,
  type PhoneRow,
} from "@/lib/company-profile";

import { BranchSheet, type BranchPayload } from "./BranchSheet";
import { Section, SectionBody, SectionHead } from "@/components/cabinet/sections";
import { AddButton, ListRow, RowMeta, SectionCount } from "./ui";

/**
 * Точки продаж. Сохраняются сразу в API, а не по кнопке «Сохранить», и это не
 * оплошность: город точки выводит сервер из координат адреса и возвращает
 * готовую запись, к id которой привязываются телефоны. Отложенное создание
 * означало бы телефоны, указывающие на точку, которой ещё нет.
 *
 * В форме точка — строка-карточка, а правка уезжает в шторку. Адрес, название
 * и привязка развёрнутые в форму занимают на 390 pt четыре поля в столбик, и
 * полсотни точек превращают секцию в отдельный экран прокрутки, по которому
 * нельзя пробежать глазами.
 *
 * Кнопки «Изменить» в строке нет: нажимается вся строка. Кнопки «Удалить» в
 * строке тоже нет — удаление живёт в шторке, рядом с тем, что удаляют.
 */

type Props = {
  branches: Branch[];
  cities: City[];
  phones: PhoneRow[];
  /** Сохранить точку: создание (id = null) или правка. Возвращает запись сервера. */
  onSave: (branchId: number | null, payload: BranchPayload) => Promise<Branch | null>;
  onDelete: (branchId: number) => Promise<boolean>;
};

export type { BranchPayload };

export function BranchesSection({ branches, cities, phones, onSave, onDelete }: Props) {
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<Branch | null>(null);
  // Каждое открытие пересобирает форму шторки: состояние начинается пустым по
  // построению. При закрытии ключ не меняется — иначе рамка опустела бы прямо
  // во время движения вниз.
  const [formKey, setFormKey] = useState(0);

  function cityNameOf(branch: Branch): string {
    if (!branch.city_id) return "Без города";
    return (
      cities.find((city) => city.id === branch.city_id)?.name ??
      branch.city_name ??
      "Без города"
    );
  }

  function openSheet(branch: Branch | null) {
    if (!branch && branches.length >= MAX_BRANCHES) {
      toast(`Достигнут лимит ${MAX_BRANCHES} точек продаж.`, "error");
      return;
    }
    setEditing(branch);
    setFormKey((value) => value + 1);
    setOpen(true);
  }

  return (
    <Section>
      <SectionHead
        icon="store"
        title="Точки продаж"
        sub="Первый адрес показывается в карточке товара."
        right={<SectionCount value={branches.length} max={MAX_BRANCHES} />}
      />
      <SectionBody className="flex flex-col gap-2.5">
        {branches.map((branch) => {
          const phoneCount = phones.filter(
            (phone) => phone.branch_id === branch.id,
          ).length;
          const named = !!branch.name?.trim();
          return (
            <ListRow
              key={branch.id}
              icon="store"
              onClick={() => openSheet(branch)}
              label={`Открыть точку продаж ${branchLabel(branch)}`}
            >
              <span className="block text-[15px] font-bold leading-tight text-neutral-text">
                {branchLabel(branch)}
              </span>
              {named && branch.address ? (
                <span className="mt-1 block text-[13px] leading-snug text-neutral-text-secondary">
                  {branch.address}
                </span>
              ) : null}
              <RowMeta
                icon={phoneCount ? "call" : "location_on"}
                text={
                  phoneCount
                    ? `${cityNameOf(branch)} · ${pluralPhones(phoneCount)}`
                    : `${cityNameOf(branch)} · нет номеров`
                }
              />
            </ListRow>
          );
        })}

        {branches.length === 0 ? (
          <p className="text-sm leading-snug text-neutral-text-secondary">
            Точек продаж пока нет. Добавьте адрес, и он появится в карточках товаров.
          </p>
        ) : null}

        <AddButton onClick={() => openSheet(null)}>Добавить точку продаж</AddButton>
      </SectionBody>

      <BranchSheet
        key={formKey}
        open={open}
        onClose={() => setOpen(false)}
        branch={editing}
        phoneCount={
          editing
            ? phones.filter((phone) => phone.branch_id === editing.id).length
            : 0
        }
        onSave={onSave}
        onDelete={onDelete}
      />
    </Section>
  );
}
