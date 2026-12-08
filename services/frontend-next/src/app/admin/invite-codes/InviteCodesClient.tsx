"use client";

import { useCallback, useEffect, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { CopyButton } from "@/components/admin/CopyButton";
import {
  SelectCheck,
  SelectionAction,
  SelectionBar,
  bulkSummary,
  useSelection,
} from "@/components/cabinet/SelectionBar";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  createInviteCodes,
  deleteInviteCode,
  fetchInviteCodes,
  groupLabel,
  isEmpty,
  kindOf,
  type InviteCode,
  type InviteCodeGroups,
  type InviteKind,
} from "@/lib/admin-invite-codes";
import { formatMoscow, plural } from "@/lib/format";

import { CreateCodesSheet } from "./CreateCodesSheet";
import { CreatedCodesSheet } from "./CreatedCodesSheet";

/**
 * Инвайт-коды — выдача и отзыв.
 *
 * Дерево одно на все ширины. В оригинале рядом жили таблица для десктопа и
 * список карточек для телефона, спрятанные друг от друга медиазапросом: две
 * разметки, две копии кнопок и два места, где надо было удалить строку после
 * успешного `DELETE` (оригинал и удалял её дважды, из обеих). Здесь строка
 * одна и переносится на узком экране сама.
 *
 * Список после любого действия перечитывается целиком, а не правится на
 * месте. Группировка по компаниям делается сервером, и повторять её правило
 * здесь значило бы завести вторую копию: удаление последнего кода компании
 * убирает и саму группу.
 */

type State = "loading" | "ready" | "error";

export function InviteCodesClient() {
  const toast = useToast();
  const confirm = useConfirm();

  const [state, setState] = useState<State>("loading");
  const [groups, setGroups] = useState<InviteCodeGroups>({});
  const [createOpen, setCreateOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  /** Только что созданные коды: их ссылки показываются один раз. */
  const [created, setCreated] = useState<InviteCode[]>([]);
  const [createdOpen, setCreatedOpen] = useState(false);
  /** id кода, по которому идёт удаление: блокирует его кнопку, не весь экран. */
  const [busyId, setBusyId] = useState<number | null>(null);

  const load = useCallback(async () => {
    setState("loading");
    try {
      setGroups(await fetchInviteCodes());
      setState("ready");
    } catch {
      setState("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const create = useCallback(
    async (params: { kind: InviteKind; companyName: string; count: number }) => {
      setCreating(true);
      try {
        const codes = await createInviteCodes(params);
        setCreateOpen(false);
        setCreated(codes);
        setCreatedOpen(true);
        await load();
      } catch (e) {
        toast(e instanceof Error ? e.message : "Не удалось создать коды.", "error");
      } finally {
        setCreating(false);
      }
    },
    [load, toast],
  );

  /** Массовое удаление: галочки на строках и «Удалить N» с одним вопросом. */
  const selection = useSelection<number>();
  const [bulkBusy, setBulkBusy] = useState(false);

  const removeSelected = useCallback(async () => {
    const ids = [...selection.selected];
    if (!ids.length) return;
    const ok = await confirm({
      title: `Удалить ${plural(ids.length, "код", "кода", "кодов")}?`,
      message:
        "По неиспользованным кодам больше нельзя будет зарегистрироваться. Использованные исчезнут из списка, учётные записи останутся. Отменить удаление нельзя.",
      confirmLabel: "Удалить",
      danger: true,
    });
    if (!ok) return;
    setBulkBusy(true);
    const results = await Promise.allSettled(ids.map((id) => deleteInviteCode(id)));
    const done = results.filter((r) => r.status === "fulfilled").length;
    setBulkBusy(false);
    selection.clear();
    await load();
    toast(bulkSummary(done, ids.length, "Удалено"), done === ids.length ? "success" : "warning");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selection.selected, selection.clear, confirm, load, toast]);

  const remove = useCallback(
    async (code: InviteCode) => {
      const ok = await confirm({
        title: "Удалить инвайт-код?",
        message: code.is_used
          ? "Код уже использован. Удаление уберёт его из списка, но созданную по нему учётную запись не тронет."
          : "По этому коду больше нельзя будет зарегистрироваться. Отменить удаление нельзя.",
        confirmLabel: "Удалить",
        danger: true,
      });
      if (!ok) return;

      setBusyId(code.id);
      try {
        await deleteInviteCode(code.id);
        await load();
        toast("Код удалён");
      } catch (e) {
        toast(e instanceof Error ? e.message : "Не удалось удалить код.", "error");
      } finally {
        setBusyId(null);
      }
    },
    [confirm, load, toast],
  );

  const empty = state === "ready" && isEmpty(groups);

  return (
    <AdminPage
      title="Инвайт-коды"
      description="Управление кодами приглашения для специалистов и компаний"
      actions={
        <button
          type="button"
          onClick={() => setCreateOpen(true)}
          className="inline-flex h-10 shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark"
        >
          <span className="material-symbols-outlined text-xl">add</span>
          Создать коды
        </button>
      }
    >
      {state === "loading" ? <Skeleton /> : null}

      {state === "error" ? (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-neutral-border bg-white px-8 py-16 text-center shadow-sm">
          <span className="material-symbols-outlined text-[48px] text-error-text">
            error_outline
          </span>
          <div>
            <p className="font-semibold text-neutral-text">Не удалось загрузить инвайт-коды</p>
            <p className="mt-1 text-sm text-neutral-text-secondary">
              Проверьте соединение и попробуйте снова.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex items-center gap-2 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
          >
            <span className="material-symbols-outlined text-[18px]">refresh</span>
            Повторить
          </button>
        </div>
      ) : null}

      {empty ? (
        <div className="flex flex-col items-center justify-center gap-5 rounded-xl border border-neutral-border bg-white py-20 text-center shadow-sm">
          <div className="flex size-24 items-center justify-center rounded-2xl bg-[#f0f2f4]">
            <span className="material-symbols-outlined text-[52px] text-gray-300">key</span>
          </div>
          <div className="flex flex-col gap-2">
            <p className="text-xl font-bold text-neutral-text">Инвайт-кодов пока нет</p>
            <p className="max-w-sm text-sm text-neutral-text-secondary">
              Создайте первый код приглашения, чтобы он появился здесь.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setCreateOpen(true)}
            className="inline-flex h-10 items-center gap-2 rounded-lg bg-primary px-6 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark"
          >
            <span className="material-symbols-outlined text-xl">add</span>
            Создать коды
          </button>
        </div>
      ) : null}

      {state === "ready" && !empty ? (
        <div className="flex flex-col gap-6">
          {Object.entries(groups).map(([key, codes]) => (
            <section
              key={key}
              className="overflow-hidden rounded-xl border border-neutral-border bg-white shadow-sm"
            >
              <div className="flex items-center gap-2 border-b border-neutral-border px-4 py-4 sm:px-6">
                <span className="material-symbols-outlined text-xl text-neutral-text-secondary">
                  business
                </span>
                <h2 className="truncate font-semibold text-neutral-text">{groupLabel(key)}</h2>
                <span className="ml-auto shrink-0 text-sm text-neutral-text-secondary">
                  {plural(codes.length, "код", "кода", "кодов")}
                </span>
              </div>

              <ul className="divide-y divide-neutral-border/60">
                {codes.map((code) => (
                  <CodeRow
                    key={code.id}
                    code={code}
                    busy={busyId === code.id}
                    onRemove={() => void remove(code)}
                    selected={selection.has(code.id)}
                    onToggleSelect={() => selection.toggle(code.id)}
                  />
                ))}
              </ul>
            </section>
          ))}

          <SelectionBar
            count={selection.selected.size}
            words={["код", "кода", "кодов"]}
            busy={bulkBusy}
            onClear={selection.clear}
            onSelectAll={() =>
              selection.selectAll(Object.values(groups).flat().map((code) => code.id))
            }
          >
            <SelectionAction icon="delete" label="Удалить" danger disabled={bulkBusy} onClick={() => void removeSelected()} />
          </SelectionBar>
        </div>
      ) : null}

      <CreateCodesSheet
        open={createOpen}
        busy={creating}
        onClose={() => setCreateOpen(false)}
        onSubmit={(params) => void create(params)}
      />
      <CreatedCodesSheet
        open={createdOpen}
        codes={created}
        onClose={() => setCreatedOpen(false)}
      />
    </AdminPage>
  );
}

/**
 * Строка кода.
 *
 * Один ряд на любой ширине: на узком экране он переносится, а не подменяется
 * другой разметкой. Код печатается целиком — их выдают девятью символами
 * (`_ALPHABET` в `app/services/invite_codes.py`), и обрезка, которая была в
 * оригинале, не срабатывала ни разу.
 */
function CodeRow({
  code,
  busy,
  onRemove,
  selected = false,
  onToggleSelect,
}: {
  code: InviteCode;
  busy: boolean;
  onRemove: () => void;
  selected?: boolean;
  onToggleSelect?: () => void;
}) {
  const kind = kindOf(code);

  return (
    <li
      className={`flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 sm:px-6 ${
        busy ? "opacity-50" : ""
      } ${selected ? "bg-primary/[0.05]" : ""}`}
    >
      {onToggleSelect ? (
        <SelectCheck
          checked={selected}
          label={selected ? `Снять выбор: ${code.invite_code}` : `Выбрать код ${code.invite_code}`}
          onChange={onToggleSelect}
          className="-my-2 -ml-3"
        />
      ) : null}
      <span className="font-mono text-sm font-semibold text-neutral-text">
        {code.invite_code}
      </span>

      <CopyButton value={code.invite_code} title="Скопировать код" />
      {code.invite_url ? (
        <CopyButton
          value={code.invite_url}
          label="Ссылка"
          copiedLabel="Скопирована"
          title="Скопировать пригласительную ссылку"
          className="border border-neutral-border text-neutral-text-secondary hover:border-primary/40 hover:bg-primary/5 hover:text-primary"
        />
      ) : null}

      <span
        className={`inline-flex items-center rounded-full px-2.5 py-1 text-xs font-semibold ${kind.chip}`}
      >
        {kind.label}
      </span>

      {code.is_used ? (
        <span
          className="inline-flex items-center rounded-full bg-red-100 px-2.5 py-1 text-xs font-semibold text-red-700"
          title={`Использован: ${formatMoscow(code.used_at)}`}
        >
          Использован
        </span>
      ) : (
        <span className="inline-flex items-center rounded-full bg-green-100 px-2.5 py-1 text-xs font-semibold text-green-700">
          Свободен
        </span>
      )}

      <span className="text-xs text-neutral-text-secondary">
        Создан {formatMoscow(code.created_at)}
      </span>

      <button
        type="button"
        disabled={busy}
        onClick={onRemove}
        title="Удалить"
        aria-label="Удалить код"
        className="ml-auto flex size-11 items-center justify-center rounded-lg text-neutral-text-secondary transition-colors hover:bg-red-50 hover:text-error-text disabled:pointer-events-none md:size-9"
      >
        <span className="material-symbols-outlined text-lg">delete</span>
      </button>
    </li>
  );
}

function Skeleton() {
  return (
    <div className="rounded-xl border border-neutral-border bg-white p-6 shadow-sm">
      <div className="flex animate-pulse flex-col gap-4">
        <div className="flex items-center gap-3 border-b border-neutral-border pb-2">
          <div className="h-5 w-40 rounded bg-gray-200" />
          <div className="ml-auto h-5 w-16 rounded-full bg-gray-200" />
        </div>
        {[0, 1, 2].map((i) => (
          <div key={i} className="flex items-center gap-4 py-2">
            <div className="h-4 w-48 rounded bg-gray-200" />
            <div className="ml-auto h-6 w-20 rounded-full bg-gray-200" />
            <div className="h-6 w-24 rounded-full bg-gray-200" />
            <div className="h-4 w-28 rounded bg-gray-200" />
          </div>
        ))}
      </div>
    </div>
  );
}
