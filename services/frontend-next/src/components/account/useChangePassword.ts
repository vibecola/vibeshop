"use client";

import { useState } from "react";

import { useToast } from "@/components/ui/Toast";
import { authedFetch, extractError } from "@/lib/auth-client";

/**
 * Смена пароля: правила, запрос и ошибки — один раз на все места, где её
 * предлагают.
 *
 * Мест два и вёрстка у них разная: в модалке настроек кнопки стоят под
 * полями, в шторке `/account` — в её липком подвале, то есть вне поддерева
 * полей. Render-prop это не решает, поэтому наружу отдаётся состояние: поля
 * рисует `ChangePasswordFields`, кнопку ставит тот, у кого она есть, а
 * проверки и запрос живут здесь.
 *
 * В Jinja эта логика существовала дважды (account.js и
 * account-settings-modal.js) и, как водится, по-разному: одна копия запрещала
 * новый пароль, совпадающий со старым, вторая нет. Оставлена строгая проверка —
 * сервер такой запрос примет, но смысла в нём нет, а человек, повторивший
 * старый пароль, скорее всего ошибся полем.
 */

export type ChangePasswordController = {
  oldPassword: string;
  setOldPassword: (value: string) => void;
  newPassword: string;
  setNewPassword: (value: string) => void;
  confirmPassword: string;
  setConfirmPassword: (value: string) => void;
  error: string | null;
  saving: boolean;
  submit: () => void;
};

export function useChangePassword({ onDone }: { onDone?: () => void } = {}): ChangePasswordController {
  const toast = useToast();
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function run() {
    if (saving) return;
    setError(null);

    if (!oldPassword) return setError("Введите текущий пароль");
    if (newPassword.length < 8) return setError("Новый пароль должен быть не короче 8 символов");
    if (newPassword !== confirmPassword) return setError("Пароли не совпадают");
    if (newPassword === oldPassword) return setError("Новый пароль совпадает с текущим");

    setSaving(true);
    try {
      const response = await authedFetch("/api/users/me/password", {
        method: "PATCH",
        json: { old_password: oldPassword, new_password: newPassword },
      });

      // `null` — до сервера не дошло. Сказать «неверный пароль» здесь было бы
      // прямым враньём: пароль никто не проверял.
      if (!response) {
        setError("Не удалось подключиться к серверу");
        return;
      }

      if (!response.ok) {
        const data = await response.json().catch(() => null);
        setError(extractError(data, "Не удалось сменить пароль"));
        return;
      }

      setOldPassword("");
      setNewPassword("");
      setConfirmPassword("");
      toast("Пароль успешно изменён");
      onDone?.();
    } finally {
      setSaving(false);
    }
  }

  return {
    oldPassword,
    setOldPassword,
    newPassword,
    setNewPassword,
    confirmPassword,
    setConfirmPassword,
    error,
    saving,
    submit: () => void run(),
  };
}
