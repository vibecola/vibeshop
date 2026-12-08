"use client";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { ChangePasswordFields } from "@/components/account/ChangePasswordFields";
import { useChangePassword } from "@/components/account/useChangePassword";

import { SheetButton } from "./SheetButton";

/**
 * Смена пароля в шторке — та же рамка, что у почты.
 *
 * Поля и правила проверки вынесены отдельно (`ChangePasswordFields` и
 * `useChangePassword`): разъехаться им нельзя, в Jinja это уже случалось —
 * одна копия запрещала новый пароль, совпадающий со старым, вторая нет.
 *
 * Кнопка стоит в подвале шторки, а не под полями. Три поля с открытой
 * клавиатурой на телефоне занимают весь экран, и кнопка под ними оказывается
 * там, куда ещё надо долистать.
 */
export function PasswordSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const form = useChangePassword({ onDone: onClose });

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Смена пароля"
      subtitle="Придумайте новый пароль"
      footer={
        <SheetButton onClick={form.submit} busy={form.saving} icon="lock_reset">
          {form.saving ? "Сохраняем…" : "Сменить пароль"}
        </SheetButton>
      }
    >
      <div className="flex flex-col gap-3.5">
        <ChangePasswordFields form={form} />
      </div>
    </BottomSheet>
  );
}
