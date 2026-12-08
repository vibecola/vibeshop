"use client";

import { useCallback, useMemo, useState } from "react";

import { PriorityBoard, type BoardStatus } from "@/components/admin/PriorityBoard";
import { specialistPriorityScope } from "@/lib/admin-priority";

/**
 * Приоритет специалистов — порт admin_static/js/admin-specialist-priority.js.
 *
 * Экран очереди общий с компаниями (`components/admin/PriorityBoard`); здесь
 * остаётся то, чего у компаний нет: две роли на одном экране.
 *
 * **Обе очереди живут одновременно, а не по очереди.** Эксперты и мастера
 * сохраняются раздельно (у ручки роль в параметре, и ранги другой роли она не
 * трогает), поэтому переключение вкладки не имеет права терять набранный, но
 * не сохранённый порядок соседней. Отсюда два смонтированных экрана, из
 * которых один спрятан классом: у скрытого остаются его карточки, его отметка
 * «не сохранено» и его число на вкладке.
 *
 * Кандидатов невидимая половина не ищет: очередь ей нужна ради счётчика, а
 * поиск — только когда на него смотрят. Ровно это делал и оригинал.
 */

const ROLES = ["expert", "master"] as const;
type Role = (typeof ROLES)[number];

const TAB_META: Record<
  Role,
  { label: string; hint: string; icon: string; iconClass: string; countClass: string }
> = {
  expert: {
    label: "Эксперты",
    hint: "Дизайнеры, архитекторы",
    icon: "architecture",
    iconClass: "bg-violet-100 text-violet-700",
    countClass: "bg-violet-50 text-violet-700",
  },
  master: {
    label: "Мастера",
    hint: "Плиточники, сантехники",
    icon: "handyman",
    iconClass: "bg-amber-100 text-amber-700",
    countClass: "bg-amber-50 text-amber-700",
  },
};

const EMPTY_STATUS: BoardStatus = { count: 0, dirty: false, loading: true };

export function SpecialistPriorityClient() {
  const [role, setRole] = useState<Role>("expert");
  const [status, setStatus] = useState<Record<Role, BoardStatus>>({
    expert: EMPTY_STATUS,
    master: EMPTY_STATUS,
  });

  // Область собирается один раз на роль: экран держит её в зависимостях
  // эффектов, и новый объект на каждый рендер перезапускал бы загрузку.
  const expertScope = useMemo(() => specialistPriorityScope("expert"), []);
  const masterScope = useMemo(() => specialistPriorityScope("master"), []);

  const track = useCallback(
    (which: Role) => (next: BoardStatus) => {
      setStatus((prev) => {
        const current = prev[which];
        if (
          current.count === next.count &&
          current.dirty === next.dirty &&
          current.loading === next.loading
        ) {
          return prev;
        }
        return { ...prev, [which]: next };
      });
    },
    [],
  );

  const onExpertStatus = useMemo(() => track("expert"), [track]);
  const onMasterStatus = useMemo(() => track("master"), [track]);

  function onTabKeyDown(event: React.KeyboardEvent) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const next: Role = role === "expert" ? "master" : "expert";
    setRole(next);
    document.getElementById(`priority-tab-${next}`)?.focus();
  }

  return (
    <>
      <div
        className="rounded-2xl border border-gray-200 bg-[#f3f5f7] p-1.5"
        role="tablist"
        aria-label="Роль специалиста"
      >
        <div className="grid grid-cols-2 gap-1.5">
          {ROLES.map((value) => {
            const meta = TAB_META[value];
            const selected = role === value;
            const state = status[value];
            return (
              <button
                key={value}
                id={`priority-tab-${value}`}
                type="button"
                role="tab"
                aria-selected={selected}
                aria-controls={`priority-panel-${value}`}
                tabIndex={selected ? 0 : -1}
                onClick={() => setRole(value)}
                onKeyDown={onTabKeyDown}
                className={`flex min-w-0 items-center gap-2 rounded-xl px-3 py-3 text-left transition-all sm:gap-3 sm:px-4 ${
                  selected ? "bg-white text-neutral-text shadow-sm" : "text-neutral-text-secondary"
                }`}
              >
                {/* На телефоне вкладка — подпись и счётчик: с плиткой значка
                    на «Эксперты» оставалось двадцать пикселей. */}
                <span
                  className={`hidden size-10 shrink-0 items-center justify-center rounded-xl sm:flex ${meta.iconClass}`}
                >
                  <span className="material-symbols-outlined text-[22px]">{meta.icon}</span>
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-2">
                    <span className="truncate text-sm font-bold sm:text-base">{meta.label}</span>
                    {state.dirty ? (
                      <span
                        title="Есть несохранённые изменения"
                        className="size-2 rounded-full bg-amber-500"
                      />
                    ) : null}
                  </span>
                  <span className="hidden text-xs text-gray-500 sm:block">{meta.hint}</span>
                </span>
                <span
                  className={`rounded-lg px-2 py-1 text-xs font-bold ${meta.countClass}`}
                >
                  {state.loading ? "…" : state.count}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      <div
        id="priority-panel-expert"
        role="tabpanel"
        aria-labelledby="priority-tab-expert"
        className={role === "expert" ? "" : "hidden"}
      >
        <PriorityBoard
          scope={expertScope}
          active={role === "expert"}
          onStatus={onExpertStatus}
        />
      </div>

      <div
        id="priority-panel-master"
        role="tabpanel"
        aria-labelledby="priority-tab-master"
        className={role === "master" ? "" : "hidden"}
      >
        <PriorityBoard
          scope={masterScope}
          active={role === "master"}
          onStatus={onMasterStatus}
        />
      </div>
    </>
  );
}
