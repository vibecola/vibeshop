"use client";

import { useCallback } from "react";

import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { PaymentsLocked, syncBalance } from "@/lib/admin-payments";
import { moneyExact } from "@/lib/format";

/**
 * Единственное действие раздела, меняющее деньги клиента.
 *
 * Живёт отдельным хуком, потому что зовут его из двух мест: из списка проверок
 * («расхождение баланса» — тот самый список, ради которого в раздел и заходят)
 * и из карточки операции. Предупреждение при этом обязано быть одним: две
 * формулировки одного необратимого действия — это два разных обещания о том,
 * что именно перезапишется.
 *
 * Возвращает `true`, если что-то могло измениться, — вызывающему это сигнал
 * перечитать данные. Отказ от подтверждения и любая ошибка дают `false`.
 */
export function useSyncBalance(onLocked: (message: string) => void) {
  const confirm = useConfirm();
  const toast = useToast();

  return useCallback(
    async (accountId: number): Promise<boolean> => {
      const ok = await confirm({
        title: "Синхронизировать баланс с книгой?",
        message:
          "Делайте это, только если знаете причину рассинхрона: кнопка чинит симптом, а не его источник. " +
          "Баланс будет перезаписан суммой проведённых транзакций, источником правды считаются они. " +
          "Сами транзакции не изменятся, корректирующей проводки не будет, поэтому прежнее значение останется только в логах.",
        confirmLabel: "Синхронизировать",
        danger: true,
        icon: "sync_alt",
      });
      if (!ok) return false;

      try {
        const result = await syncBalance(accountId);
        toast(
          result.changed
            ? `Баланс приведён к книге: ${moneyExact(result.previous_balance)} → ${moneyExact(result.new_balance)}`
            : "Расхождения уже нет: баланс совпадает с книгой.",
        );
        return true;
      } catch (e) {
        if (e instanceof PaymentsLocked) {
          onLocked(e.message);
          return false;
        }
        toast(e instanceof Error ? e.message : "Не удалось синхронизировать баланс.", "error");
        return false;
      }
    },
    [confirm, onLocked, toast],
  );
}
