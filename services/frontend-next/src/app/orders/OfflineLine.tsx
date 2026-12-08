import { Icon } from "@/components/icons";
import { offlineStampLabel } from "@/lib/orders-offline-plan";

/**
 * Плашка офлайн-режима: одна строка, без кнопки закрытия. Состояние снимается
 * само, когда сервер ответил. Время говорит, насколько копия свежая.
 */
export function OfflineLine({
  syncedAt,
  className = "",
}: {
  syncedAt: number | null;
  className?: string;
}) {
  return (
    <div className={`orders-offline-line ${className}`} role="status">
      <Icon name="cloud_off" className="text-[16px]" />
      <span className="truncate">
        {syncedAt ? offlineStampLabel(syncedAt, Date.now()) : "Офлайн"}
      </span>
    </div>
  );
}
