import { Icon } from "@/components/icons";
import { plural } from "@/lib/format";

/**
 * «Опасная зона» внизу админской карточки: удаление аккаунта компании и
 * специалиста. Рамка одна на оба экрана, различаются только подпись и то, что
 * делает кнопка: вопрос с последствиями задаёт сам экран, он их и знает.
 */
export function DangerZone({
  hint,
  busy,
  onDelete,
}: {
  hint: string;
  busy: boolean;
  onDelete: () => void;
}) {
  return (
    <section className="rounded-xl border-2 border-red-200 bg-red-50/50 p-5 md:p-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center">
        <div className="flex min-w-0 flex-1 items-start gap-3">
          <span className="material-symbols-outlined mt-0.5 shrink-0 text-[22px] text-red-500">
            warning
          </span>
          <div className="min-w-0">
            <h3 className="text-base font-bold text-neutral-text">Опасная зона</h3>
            <p className="mt-0.5 text-xs leading-snug text-neutral-text-secondary">{hint}</p>
          </div>
        </div>
        <button
          type="button"
          disabled={busy}
          onClick={onDelete}
          className="flex h-10 shrink-0 items-center justify-center gap-2 rounded-lg bg-red-600 px-4 text-sm font-bold text-white transition-all hover:bg-red-700 active:scale-95 disabled:opacity-60"
        >
          <span className="material-symbols-outlined text-lg">delete_forever</span>
          Удалить аккаунт
        </button>
      </div>
    </section>
  );
}

/**
 * На месте «Опасной зоны», когда аккаунт уже удалён: сколько осталось на
 * возврат и кнопка «Восстановить». Кнопка удаления здесь была бы вопросом без
 * ответа: сервер ответит «уже удалён». Грейс истёк и аккаунт обезличен —
 * возвращать нечего, и кнопки нет.
 */
export function DeletedAccountNotice({
  daysLeft,
  purged,
  busy,
  onRestore,
}: {
  daysLeft: number;
  purged: boolean;
  busy: boolean;
  onRestore: () => void;
}) {
  return (
    <section className="rounded-xl border-2 border-amber-200 bg-amber-50/60 p-5 md:p-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center">
        <div className="flex min-w-0 flex-1 items-start gap-3">
          <span className="material-symbols-outlined mt-0.5 shrink-0 text-[22px] text-amber-600">
            warning
          </span>
          <div className="min-w-0">
            <h3 className="text-base font-bold text-neutral-text">Аккаунт удалён</h3>
            <p className="mt-0.5 text-xs leading-snug text-neutral-text-secondary">
              {purged
                ? "Срок возврата истёк. Вернуть аккаунт уже нельзя."
                : `Вернуть аккаунт можно ещё ${plural(daysLeft, "день", "дня", "дней")}. Отменённые заказы не вернутся.`}
            </p>
          </div>
        </div>
        {purged ? null : (
          <button
            type="button"
            disabled={busy}
            onClick={onRestore}
            className="flex h-10 shrink-0 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white transition-all hover:bg-primary-dark active:scale-95 disabled:opacity-60"
          >
            <Icon name="settings_backup_restore" className="text-lg" />
            Восстановить аккаунт
          </button>
        )}
      </div>
    </section>
  );
}
