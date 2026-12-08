"use client";

import { FieldError, PasswordField } from "@/components/ui/PasswordField";

import type { ChangePasswordController } from "./useChangePassword";

/**
 * Три поля смены пароля и строка ошибки под ними. Кнопку ставит тот, кто эти
 * поля показывает: у шторки она в подвале.
 *
 * Автофокуса здесь нет вовсе, и это не забывчивость: единственная поверхность
 * с этими полями — шторка, а она не размонтируется в закрытом виде. Поле,
 * забирающее фокус при монтировании, открывало бы клавиатуру при каждой
 * загрузке страницы.
 */
export function ChangePasswordFields({
  form,
}: {
  form: ChangePasswordController;
}) {
  return (
    <>
      <PasswordField
        label="Текущий пароль"
        value={form.oldPassword}
        onChange={form.setOldPassword}
        placeholder="Введите текущий пароль"
        autoComplete="current-password"
        onEnter={form.submit}
      />
      <PasswordField
        label={
          <>
            Новый пароль <span className="font-normal text-gray-400">(минимум 8 символов)</span>
          </>
        }
        value={form.newPassword}
        onChange={form.setNewPassword}
        placeholder="Минимум 8 символов"
        autoComplete="new-password"
        strength
        onEnter={form.submit}
      />
      <PasswordField
        label="Повторите новый пароль"
        value={form.confirmPassword}
        onChange={form.setConfirmPassword}
        placeholder="Повторите новый пароль"
        autoComplete="new-password"
        onEnter={form.submit}
      />

      <FieldError>{form.error}</FieldError>
    </>
  );
}
