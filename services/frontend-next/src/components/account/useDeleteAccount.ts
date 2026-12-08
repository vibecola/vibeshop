"use client";

import { useCallback, useState } from "react";

import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { deleteConfirmLabel, ordersCancelWarning } from "@/lib/account-deletion";
import { authedFetch, extractError } from "@/lib/auth-client";
import { fetchActiveOrders } from "@/lib/orders";

/**
 * Удаление аккаунта — общее для страницы /account и модалки настроек.
 *
 * Удаление мягкое: api-server ставит `deleted_at`, данные лежат 30 дней и всё
 * это время аккаунт можно вернуть. Поэтому увозим на /account-disabled, а не на
 * главную, как делал account.js: там написано, сколько дней осталось, и стоит
 * кнопка восстановления. Оставить человека на главной с одним тостом — значит
 * скрыть от него и срок, и возможность передумать.
 *
 * У компании удаление отменяет все незавершённые заказы (api-server делает это
 * в том же запросе), и восстановление аккаунта их не возвращает. Поэтому число
 * таких заказов спрашиваем до вопроса и называем в нём: «заказы отменятся»
 * без числа читается как формальность. Не удалось узнать число — пишем то же
 * без него, промолчать здесь нельзя.
 */

export function useDeleteAccount({ company }: { company: boolean }): {
  deleteAccount: () => Promise<void>;
  deleting: boolean;
  /** Идёт запрос числа заказов или само удаление: строка не отвечает. */
  busy: boolean;
} {
  const confirm = useConfirm();
  const toast = useToast();
  const [deleting, setDeleting] = useState(false);
  const [checking, setChecking] = useState(false);

  const deleteAccount = useCallback(async () => {
    // Строка гаснет уже на время запроса числа заказов: иначе второе нажатие
    // задало бы вопрос дважды.
    setChecking(true);
    const orders = company ? await activeOrdersCount() : 0;
    setChecking(false);

    const confirmed = await confirm({
      title: "Удалить аккаунт?",
      message: `${ordersCancelWarning(orders)}Профиль и каталог будут скрыты с сайта. Данные сохранятся в течение 30 дней, после чего будут удалены безвозвратно.`,
      confirmLabel: deleteConfirmLabel(orders),
      danger: true,
    });
    if (!confirmed) return;

    setDeleting(true);
    try {
      const response = await authedFetch("/api/users/me", { method: "DELETE" });
      if (!response) {
        toast("Не удалось подключиться к серверу", "error");
        return;
      }
      if (!response.ok) {
        const data = await response.json().catch(() => null);
        toast(extractError(data, "Не удалось удалить аккаунт"), "error");
        return;
      }

      window.location.href = "/account-disabled";
    } finally {
      setDeleting(false);
    }
  }, [company, confirm, toast]);

  return { deleteAccount, deleting, busy: deleting || checking };
}

/** Число незавершённых заказов компании; `null` — узнать не удалось. */
async function activeOrdersCount(): Promise<number | null> {
  try {
    return (await fetchActiveOrders(1)).total;
  } catch {
    return null;
  }
}
