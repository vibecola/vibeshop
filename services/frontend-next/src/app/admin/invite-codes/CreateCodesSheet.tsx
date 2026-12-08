"use client";

import { useEffect, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { useToast } from "@/components/ui/Toast";
import { INVITE_KINDS, MAX_COUNT, type InviteKind } from "@/lib/admin-invite-codes";

/**
 * Выдача кодов.
 *
 * Поверхность — общая шторка кабинета: на телефоне снизу, выше 768px диалог.
 * В оригинале это была своя рамка с двумя `position: fixed`, своим фоном и
 * своим Escape; ровно та вторая копия двери, о которой предупреждает
 * `CLAUDE.md`.
 *
 * Поля сбрасываются на открытии, а не на закрытии: закрытая шторка уезжает
 * вниз переходом, и очистка в момент нажатия показала бы человеку, как форма
 * стирается сама.
 */

type Props = {
  open: boolean;
  busy: boolean;
  onClose: () => void;
  onSubmit: (params: { kind: InviteKind; companyName: string; count: number }) => void;
};

export function CreateCodesSheet({ open, busy, onClose, onSubmit }: Props) {
  const toast = useToast();
  const [kind, setKind] = useState<InviteKind | null>(null);
  const [companyName, setCompanyName] = useState("");
  const [count, setCount] = useState("1");

  useEffect(() => {
    if (!open) return;
    setKind(null);
    setCompanyName("");
    setCount("1");
  }, [open]);

  function submit() {
    if (!kind) {
      toast("Выберите тип инвайт-кода.", "error");
      return;
    }
    const parsed = Number.parseInt(count, 10);
    if (!Number.isFinite(parsed) || parsed < 1 || parsed > MAX_COUNT) {
      toast(`Количество кодов должно быть от 1 до ${MAX_COUNT}.`, "error");
      return;
    }
    onSubmit({ kind, companyName, count: parsed });
  }

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      dismissible={!busy}
      title="Создать инвайт-коды"
      subtitle="Коды выдаются пачкой и показываются один раз"
      footer={
        <div className="flex items-center justify-end gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={onClose}
            className="inline-flex h-10 items-center rounded-lg border border-neutral-border bg-white px-4 text-sm font-medium text-neutral-text transition-colors hover:bg-gray-50 disabled:opacity-50"
          >
            Отмена
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={submit}
            className="inline-flex h-10 items-center gap-1.5 rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:pointer-events-none disabled:opacity-50"
          >
            <span className="material-symbols-outlined text-[18px]">
              {busy ? "hourglass_empty" : "check"}
            </span>
            {busy ? "Создаём" : "Создать"}
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-4">
        <div>
          <p className="mb-2 text-sm font-medium text-neutral-text">
            Тип <span className="text-error-text">*</span>
          </p>
          <div className="grid grid-cols-3 gap-2">
            {INVITE_KINDS.map((item) => {
              const active = kind === item.kind;
              return (
                <button
                  key={item.kind}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setKind(item.kind)}
                  className={`flex flex-col items-center gap-2 rounded-xl border-2 px-3 py-3 transition-colors ${
                    active
                      ? item.accent
                      : "border-neutral-border bg-white text-neutral-text-secondary hover:border-gray-300"
                  }`}
                >
                  <span className="material-symbols-outlined text-xl">{item.icon}</span>
                  <span className="text-xs font-semibold text-neutral-text">{item.label}</span>
                </button>
              );
            })}
          </div>
        </div>

        <div>
          <label htmlFor="invite-company" className="mb-1.5 block text-sm font-medium text-neutral-text">
            Компания{" "}
            <span className="text-xs font-normal text-neutral-text-secondary">
              (необязательно)
            </span>
          </label>
          <input
            id="invite-company"
            type="text"
            placeholder="Название компании"
            value={companyName}
            onChange={(event) => setCompanyName(event.target.value)}
            className="block w-full rounded-lg bg-[#f0f2f4] px-4 py-2.5 text-sm text-neutral-text outline-none transition-colors placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
          />
          <p className="mt-1.5 text-xs text-neutral-text-secondary">
            Название группирует коды в списке. Компанию в базе оно не создаёт.
          </p>
        </div>

        <div>
          <label htmlFor="invite-count" className="mb-1.5 block text-sm font-medium text-neutral-text">
            Количество
          </label>
          <input
            id="invite-count"
            type="number"
            min={1}
            max={MAX_COUNT}
            value={count}
            onChange={(event) => setCount(event.target.value)}
            className="block w-full rounded-lg bg-[#f0f2f4] px-4 py-2.5 text-sm text-neutral-text outline-none transition-colors focus:bg-white focus:ring-2 focus:ring-primary"
          />
        </div>
      </div>
    </BottomSheet>
  );
}
