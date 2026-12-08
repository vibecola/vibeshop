"use client";

import { useCallback, useEffect, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { oneOf, useUrlQuery } from "@/components/admin/useUrlQuery";
import {
  countdownLabel,
  fetchProblems,
  fetchSession,
  HUNG_DEFAULT_HOURS,
  lock,
  PaymentsLocked,
  setToken,
  unlock,
  type OperationKind,
  type ProblemsResponse,
} from "@/lib/admin-payments";

import { LockScreen } from "./LockScreen";
import { OperationSheet } from "./OperationSheet";
import { OperationsTab } from "./OperationsTab";
import { ProblemsTab } from "./ProblemsTab";
import { useSyncBalance } from "./useSyncBalance";

/**
 * Раздел «Платежи»: доступ, вкладки и карточка операции.
 *
 * Доступ живёт здесь, потому что он один на весь раздел: любой запрос отвечает
 * 403, когда токен протух, и ответ на это один — вернуться к пин-коду, не
 * трогая сессию админа. Дочерние экраны сообщают об этом через `onLocked`, а
 * решение принимает это место.
 *
 * Проверки грузятся сразу вместе с лентой, не дожидаясь захода во вкладку:
 * счётчик проблем на вкладке — единственное, что говорит, есть ли вообще что
 * разбирать, и пустым он вводит в заблуждение.
 */

type Access = "checking" | "locked" | "unlocked";
type Tab = "operations" | "problems";

const TAB_CODEC = {
  parse: (params: URLSearchParams): { tab: Tab } => ({
    tab: oneOf(params, "tab", ["operations", "problems"] as const),
  }),
  serialize: (state: { tab: Tab }) => ({
    tab: state.tab === "operations" ? null : state.tab,
  }),
};

export function PaymentsClient() {
  const [access, setAccess] = useState<Access>("checking");
  const [codeLength, setCodeLength] = useState(6);
  const [pinError, setPinError] = useState("");
  const [unlocking, setUnlocking] = useState(false);
  /** Момент истечения доступа в миллисекундах. 0 — доступа нет. */
  const [expiresAt, setExpiresAt] = useState(0);
  const [left, setLeft] = useState(0);

  // Вкладка в адресе: ссылка «на проблемы» из дашборда и «Назад» из карточки
  // приводят на ту же вкладку. Отбор внутри «Платежей» — свои ключи там же.
  const [{ tab }, setTabQuery] = useUrlQuery(TAB_CODEC);
  const setTab = useCallback((next: Tab) => setTabQuery({ tab: next }), [setTabQuery]);
  const [threshold, setThreshold] = useState(HUNG_DEFAULT_HOURS);
  const [problems, setProblems] = useState<ProblemsResponse | null>(null);
  const [problemsState, setProblemsState] = useState<"loading" | "ready" | "error">("loading");

  const [target, setTarget] = useState<{ kind: OperationKind; id: number } | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  /** Закрыть раздел на экране. Причина приходит словами, иначе человек не поймёт, что случилось. */
  const lockSection = useCallback((message: string) => {
    setToken("");
    setExpiresAt(0);
    setProblems(null);
    setProblemsState("loading");
    setSheetOpen(false);
    setAccess("locked");
    setPinError(message);
  }, []);

  const syncBalanceWithConfirm = useSyncBalance(lockSection);

  const loadProblems = useCallback(async () => {
    setProblemsState("loading");
    try {
      setProblems(await fetchProblems(threshold));
      setProblemsState("ready");
    } catch (e) {
      if (e instanceof PaymentsLocked) {
        lockSection(e.message);
        return;
      }
      setProblemsState("error");
    }
  }, [lockSection, threshold]);

  // Проверка доступа на входе. `/session` отвечает 200 и в закрытом состоянии:
  // «доступа нет» здесь не ошибка, а нормальный ответ.
  useEffect(() => {
    let alive = true;
    void (async () => {
      try {
        const session = await fetchSession();
        if (!alive) return;
        setCodeLength(session.code_length);
        if (!session.unlocked) {
          setAccess("locked");
          return;
        }
        setExpiresAt(Date.now() + session.expires_in * 1000);
        setAccess("unlocked");
      } catch {
        if (alive) setAccess("locked");
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (access !== "unlocked") return;
    void loadProblems();
  }, [access, loadProblems]);

  // Отсчёт до конца доступа. Локальный таймер и TTL в Redis истекают вместе,
  // поэтому раздел закрывается сам, не дожидаясь 403 на первом же нажатии.
  useEffect(() => {
    if (access !== "unlocked" || !expiresAt) return;
    const tick = () => {
      const remaining = expiresAt - Date.now();
      if (remaining <= 0) {
        lockSection("Время доступа истекло. Введите пин-код заново.");
        return;
      }
      setLeft(remaining);
    };
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [access, expiresAt, lockSection]);

  const submitPin = useCallback(
    async (code: string) => {
      setUnlocking(true);
      setPinError("");
      try {
        const data = await unlock(code);
        setToken(data.token);
        setExpiresAt(Date.now() + data.expires_in * 1000);
        setAccess("unlocked");
      } catch (e) {
        setPinError(e instanceof Error ? e.message : "Не удалось открыть раздел.");
      } finally {
        setUnlocking(false);
      }
    },
    [],
  );

  const relock = useCallback(async () => {
    await lock();
    lockSection("");
  }, [lockSection]);

  const openOperation = useCallback((kind: OperationKind, id: number) => {
    setTarget({ kind, id });
    setSheetOpen(true);
  }, []);

  /** Данные могли устареть: перечитываем и ленту, и проверки. */
  const refresh = useCallback(() => {
    setReloadKey((key) => key + 1);
    void loadProblems();
  }, [loadProblems]);

  /**
   * Чиним расхождение прямо из списка проверок: это тот самый список, ради
   * которого в раздел и заходят. Само действие и его предупреждение — общие с
   * карточкой операции (`useSyncBalance`), второй формулировки у него нет.
   */
  const syncFromProblems = useCallback(
    async (accountId: number) => {
      if (await syncBalanceWithConfirm(accountId)) refresh();
    },
    [refresh, syncBalanceWithConfirm],
  );

  return (
    <AdminPage
      title="Платежи"
      description="Разбор спорных ситуаций с деньгами: банк, платёж, книга и баланс"
      actions={
        access === "unlocked" ? (
          <div className="inline-flex items-center gap-1.5 self-start whitespace-nowrap rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-700">
            <span className="material-symbols-outlined text-base">lock_open</span>
            Доступ активен · {countdownLabel(left)}
            {/* На телефоне значок 16px в пилюле не нажимался: цель 40px, а
                отрицательные поля не дают ей раздуть саму пилюлю. */}
            <button
              type="button"
              onClick={() => void relock()}
              aria-label="Заблокировать раздел"
              title="Заблокировать раздел"
              className="-my-2 -mr-2 ml-0.5 flex size-10 items-center justify-center rounded-full transition-colors active:bg-emerald-100 md:my-0 md:mr-0 md:size-auto md:rounded-none md:border-l md:border-emerald-200 md:pl-2 md:hover:text-emerald-900"
            >
              <span className="material-symbols-outlined text-base">lock</span>
            </button>
          </div>
        ) : undefined
      }
    >
      {access === "checking" ? (
        <div className="flex items-center justify-center gap-2 py-16 text-sm font-semibold text-neutral-text-secondary">
          <span className="material-symbols-outlined animate-spin text-xl">progress_activity</span>
          Проверяем доступ
        </div>
      ) : null}

      {access === "locked" ? (
        <LockScreen
          codeLength={codeLength}
          error={pinError}
          busy={unlocking}
          onSubmit={(code) => void submitPin(code)}
          onChange={() => setPinError("")}
        />
      ) : null}

      {access === "unlocked" ? (
        <div className="flex flex-col gap-4">
          <div className="flex gap-1 border-b border-neutral-border">
            <TabButton
              active={tab === "operations"}
              icon="receipt_long"
              label="Платежи"
              onClick={() => setTab("operations")}
            />
            <TabButton
              active={tab === "problems"}
              icon="rule"
              label="Проблемы"
              badge={problems && problems.total > 0 ? problems.total : null}
              onClick={() => setTab("problems")}
            />
          </div>

          {/* Вкладки не размонтируются: возврат к ленте не должен стирать
              набранный поиск и страницу, на которой человек остановился. */}
          <div hidden={tab !== "operations"}>
            <OperationsTab
              onOpen={openOperation}
              onLocked={lockSection}
              reloadKey={reloadKey}
            />
          </div>
          <div hidden={tab !== "problems"}>
            <ProblemsTab
              state={problemsState}
              data={problems}
              threshold={threshold}
              onThreshold={setThreshold}
              onOpen={openOperation}
              onSync={syncFromProblems}
              onRetry={() => void loadProblems()}
            />
          </div>
        </div>
      ) : null}

      <OperationSheet
        open={sheetOpen}
        target={target}
        onClose={() => setSheetOpen(false)}
        onLocked={lockSection}
        onChanged={refresh}
      />
    </AdminPage>
  );
}

function TabButton({
  active,
  icon,
  label,
  badge,
  onClick,
}: {
  active: boolean;
  icon: string;
  label: string;
  badge?: number | null;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      // На телефоне поля уже: две вкладки с числом проблем не помещались в
      // 320px, и число обрезалось краем экрана.
      className={`-mb-px inline-flex items-center gap-1.5 border-b-2 px-2.5 py-3 text-[15px] transition-colors sm:gap-2 sm:px-4 ${
        active
          ? "border-primary font-bold text-primary"
          : "border-transparent font-semibold text-neutral-text-secondary hover:text-neutral-text"
      }`}
    >
      <span className="material-symbols-outlined text-[19px]">{icon}</span>
      {label}
      {badge ? (
        <span className="inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-red-50 px-1.5 text-[11px] font-bold text-red-600">
          {badge}
        </span>
      ) : null}
    </button>
  );
}
