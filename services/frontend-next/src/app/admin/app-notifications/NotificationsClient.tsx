"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";

import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  fetchNotificationAudience,
  fetchPushCampaigns,
  savePushCampaign,
  sendAccountPush,
  startPushCampaign,
  testPushCampaign,
  type CampaignFields,
  type NotificationAudience,
  type PushCampaign,
} from "@/lib/admin-app-notifications";
import { num, plural } from "@/lib/format";

const EMPTY_FIELDS: CampaignFields = { title: "", body: "", deep_link: "", expires_at: "" };
const STATUS: Record<PushCampaign["status"], string> = {
  draft: "Черновик",
  running: "Отправляется",
  completed: "Завершена",
};
const RESULTS = [
  { field: "accepted", label: "Принято провайдером" },
  { field: "pending", label: "В обработке" },
  { field: "skipped", label: "Пропущено" },
  { field: "failed", label: "Ошибки" },
] as const;

const CARD = "rounded-2xl border border-neutral-border bg-white p-4 shadow-sm sm:p-5";
const INPUT = "block min-h-11 w-full rounded-lg border-neutral-border text-base sm:text-sm";
const BUTTON = "inline-flex min-h-11 items-center justify-center rounded-lg border border-neutral-border px-4 text-sm font-bold text-neutral-text hover:bg-gray-50 disabled:opacity-50";
const PRIMARY = "inline-flex min-h-11 items-center justify-center rounded-lg bg-primary px-4 text-sm font-bold text-white hover:bg-primary-dark disabled:opacity-50";

function fieldsOf(campaign?: PushCampaign): CampaignFields {
  if (!campaign) return EMPTY_FIELDS;
  const { title, body, deep_link, expires_at } = campaign;
  if (!expires_at) return { title, body, deep_link, expires_at: "" };
  const date = new Date(expires_at);
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return { title, body, deep_link, expires_at: local.toISOString().slice(0, 16) };
}

function displayDate(value: string) {
  return new Date(value).toLocaleString("ru-RU", { dateStyle: "medium", timeStyle: "short" });
}

export function NotificationsClient() {
  const [audience, setAudience] = useState<NotificationAudience | null>(null);
  const [campaigns, setCampaigns] = useState<PushCampaign[]>([]);
  const [reload, setReload] = useState(0);
  const [loadError, setLoadError] = useState("");
  const [selection, setSelection] = useState<string | null | undefined>();
  const [fields, setFields] = useState(EMPTY_FIELDS);
  const [accountId, setAccountId] = useState("");
  const [targetAccountId, setTargetAccountId] = useState("");
  const [accountMode, setAccountMode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState("");
  const editor = useRef<HTMLDivElement>(null);
  const personalRequest = useRef<{ key: string; id: string } | null>(null);
  const confirm = useConfirm();
  const toast = useToast();
  const campaign = campaigns.find((item) => item.id === selection);
  const editable = selection === null || campaign?.status === "draft";
  const hasRunningCampaign = campaigns.some((item) => item.status === "running");
  const initialFields = fieldsOf(campaign);
  const dirty = editable && (Boolean(accountMode && targetAccountId) || Object.keys(fields).some((name) => {
    const key = name as keyof CampaignFields;
    return fields[key] !== initialFields[key];
  }));
  const hasText = Boolean(fields.title.trim() && fields.body.trim());
  const populated = hasText && Boolean(fields.deep_link.trim() && fields.expires_at);
  const expiresAt = new Date(fields.expires_at).getTime();
  const stale = populated && expiresAt <= Date.now();
  const canSend = Boolean(campaign && editable && populated && !dirty && !stale && !busy);
  const validAccount = /^[1-9][0-9]{0,18}$/.test(accountId.trim());
  const target = targetAccountId.trim();
  const validTarget = /^[1-9][0-9]{0,18}$/.test(target) && BigInt(target) <= 9223372036854775807n;
  useUnsavedGuard(Boolean(dirty));

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([
      fetchNotificationAudience(controller.signal),
      fetchPushCampaigns(controller.signal),
    ]).then(([nextAudience, nextCampaigns]) => {
      if (controller.signal.aborted) return;
      setAudience(nextAudience);
      setCampaigns(nextCampaigns);
      setLoadError("");
    }).catch((error: Error) => {
      if (!controller.signal.aborted) setLoadError(error.message);
    });
    return () => controller.abort();
  }, [reload]);

  useEffect(() => {
    if (!hasRunningCampaign || busy) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const items = await fetchPushCampaigns(controller.signal);
        if (!controller.signal.aborted) setCampaigns(items);
      } catch {
        // Keep the last known counters while the next poll is pending.
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(refresh, 5_000);
      }
    }
    timer = setTimeout(refresh, 5_000);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [busy, hasRunningCampaign]);

  async function open(next: PushCampaign | null, personal = false) {
    if (busy || (next && next.id === selection) || (!next && selection === null && personal === accountMode)) return;
    if (dirty && !await confirm({
      title: "Сбросить изменения?",
      confirmLabel: "Сбросить",
      danger: true,
    })) return;
    setSelection(next?.id ?? null);
    setAccountMode(personal);
    setTargetAccountId("");
    setFields(fieldsOf(next ?? undefined));
    setActionError("");
    if (window.matchMedia("(max-width: 1023px)").matches) {
      requestAnimationFrame(() => editor.current?.scrollIntoView({ block: "nearest" }));
    }
  }

  function remember(saved: PushCampaign) {
    setCampaigns((previous) => previous.some((item) => item.id === saved.id)
      ? previous.map((item) => item.id === saved.id ? saved : item)
      : [saved, ...previous]);
    setSelection(saved.id);
    setAccountMode(false);
    setTargetAccountId("");
    setFields(fieldsOf(saved));
  }

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setActionError("");
    try {
      await action();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Не удалось выполнить действие.");
    } finally {
      setBusy(false);
    }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (accountMode) {
      if (busy || !validTarget || !hasText) return;
      const payload = {
        account_id: target,
        title: fields.title.trim(),
        body: fields.body.trim(),
        deep_link: fields.deep_link.trim(),
      };
      void perform(async () => {
        if (!await confirm({
          title: `Отправить пуш аккаунту №${target}?`,
          confirmLabel: "Отправить пуш",
          icon: "notifications",
        })) return;
        const key = JSON.stringify(payload);
        if (personalRequest.current?.key !== key) {
          personalRequest.current = { key, id: crypto.randomUUID() };
        }
        remember(await sendAccountPush({ ...payload, request_id: personalRequest.current.id }));
        personalRequest.current = null;
        toast("Пуш поставлен в очередь");
      });
      return;
    }
    if (busy || !editable || !dirty || !populated || expiresAt <= Date.now()) return;
    void perform(async () => {
      remember(await savePushCampaign(campaign?.id ?? null, {
        title: fields.title.trim(),
        body: fields.body.trim(),
        deep_link: fields.deep_link.trim(),
        expires_at: new Date(expiresAt).toISOString(),
      }));
      toast("Черновик сохранён");
    });
  }

  function launch() {
    if (!campaign || !canSend) return;
    void perform(async () => {
      const currentAudience = await fetchNotificationAudience();
      setAudience(currentAudience);
      const { reachable_accounts, guest_reachable_installations = 0 } = currentAudience;
      if (!reachable_accounts && !guest_reachable_installations) {
        throw new Error("Сейчас некому отправить рассылку.");
      }
      const recipients = [
        reachable_accounts ? plural(reachable_accounts, "аккаунт", "аккаунта", "аккаунтов") : "",
        guest_reachable_installations
          ? plural(guest_reachable_installations, "гостевое устройство", "гостевых устройства", "гостевых устройств")
          : "",
      ].filter(Boolean).join(" и ");
      if (!await confirm({
        title: "Запустить рассылку?",
        message: `Можно отправить: ${recipients}.`,
        confirmLabel: "Запустить",
        danger: true,
        icon: "notifications",
      })) return;
      remember(await startPushCampaign(campaign.id));
      toast("Рассылка запущена");
    });
  }

  function sendTest() {
    if (!campaign || !canSend || !validAccount) return;
    void perform(async () => {
      await testPushCampaign(campaign.id, accountId.trim());
      toast("Тестовый пуш поставлен в очередь");
    });
  }

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-5">
      <h1 className="text-xl font-bold text-neutral-text sm:text-2xl">Уведомления приложения</h1>
      {loadError ? (
        <div className={CARD} role="alert">
          <p className="text-sm text-error-text">{loadError}</p>
          <button type="button" className={`${BUTTON} mt-3`} onClick={() => {
            setLoadError("");
            setReload((value) => value + 1);
          }}>Повторить</button>
        </div>
      ) : !audience ? (
        <p role="status" className="text-sm text-neutral-text-secondary">Загрузка…</p>
      ) : (
        <>
          <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {([
              ["Включили уведомления", audience.enabled_accounts],
              ["Разрешили на телефоне", audience.os_allowed_accounts],
              ["Гостевые устройства с разрешением", audience.guest_allowed_installations ?? 0],
              ["Доступно устройств для рассылки", audience.reachable_devices ?? 0],
            ] as const).map(([label, count]) => (
              <div key={label} className={CARD}>
                <dt className="text-sm text-neutral-text-secondary">{label}</dt>
                <dd className="mt-1 text-2xl font-bold tabular-nums text-neutral-text">{num(count)}</dd>
              </div>
            ))}
          </dl>
          <div className="grid items-start gap-5 lg:grid-cols-[minmax(16rem,20rem)_minmax(0,1fr)]">
            <section className={CARD} aria-labelledby="campaign-list">
              <h2 id="campaign-list" className="text-base font-bold text-neutral-text">Рассылки</h2>
              <div className="mt-3 flex flex-wrap gap-2">
                <button type="button" className={PRIMARY} disabled={busy || (selection === null && !accountMode)}
                  onClick={() => void open(null)}>Новая рассылка</button>
                <button type="button" className={BUTTON} disabled={busy || accountMode}
                  onClick={() => void open(null, true)}>Пуш аккаунту</button>
              </div>
              {campaigns.length > 0 && (
                <ul className="mt-3 divide-y divide-neutral-border lg:max-h-[55vh] lg:overflow-y-auto">
                  {campaigns.map((item) => (
                    <li key={item.id}>
                      <button type="button" disabled={busy} onClick={() => void open(item)}
                        aria-pressed={selection === item.id}
                        className={`w-full rounded-lg px-3 py-2.5 text-left text-sm hover:bg-gray-50
                          ${selection === item.id ? "bg-blue-50 text-primary" : "text-neutral-text"}`}>
                        <span className="block break-words font-semibold">{item.title}</span>
                        <span className="mt-1 block text-xs text-neutral-text-secondary">
                          {item.target_account_id && `Аккаунт №${item.target_account_id} · `}{STATUS[item.status]}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <div ref={editor} className="scroll-mt-4">
              {editable ? (
                <section className={CARD} aria-labelledby="campaign-title">
                  <h2 id="campaign-title" className="mb-4 text-base font-bold text-neutral-text">
                    {accountMode ? "Пуш аккаунту" : campaign ? "Черновик рассылки" : "Новая рассылка"}
                  </h2>
                  <form onSubmit={save} className="grid gap-4">
                    <fieldset disabled={busy} className="grid gap-4">
                      {accountMode && (
                        <label className="grid gap-1 text-sm font-semibold">ID аккаунта приложения
                          <input required inputMode="numeric" maxLength={19} className={INPUT} value={targetAccountId}
                            onChange={(event) => setTargetAccountId(event.target.value)} />
                        </label>
                      )}
                      <label className="grid gap-1 text-sm font-semibold">Заголовок
                        <input required maxLength={100} className={INPUT} value={fields.title}
                          onChange={(event) => setFields({ ...fields, title: event.target.value })} />
                      </label>
                      <label className="grid gap-1 text-sm font-semibold">Текст
                        <textarea required maxLength={360} rows={3} className={INPUT} value={fields.body}
                          onChange={(event) => setFields({ ...fields, body: event.target.value })} />
                      </label>
                      <label className="grid gap-1 text-sm font-semibold">{accountMode ? "Ссылка (необязательно)" : "Ссылка"}
                        <input required={!accountMode} maxLength={512} placeholder="https://erablaga.ru/p/…" className={INPUT} value={fields.deep_link}
                          onChange={(event) => setFields({ ...fields, deep_link: event.target.value })} />
                      </label>
                      {!accountMode && <label className="grid gap-1 text-sm font-semibold sm:w-fit">Срок актуальности
                        <input required type="datetime-local" className={INPUT} value={fields.expires_at}
                          onChange={(event) => setFields({ ...fields, expires_at: event.target.value })} />
                      </label>}
                    </fieldset>
                    {stale && <p className="text-sm text-error-text">Выберите срок в будущем.</p>}
                    <div className="flex flex-wrap gap-2">
                      {accountMode ? (
                        <button type="submit" className={PRIMARY} disabled={busy || !validTarget || !hasText}>
                          Отправить пуш
                        </button>
                      ) : (
                        <button type="submit" className={BUTTON} disabled={busy || !dirty || !populated || stale}>
                          Сохранить
                        </button>
                      )}
                      {campaign && <button type="button" className={PRIMARY} disabled={!canSend} onClick={launch}>
                        Запустить
                      </button>}
                    </div>
                  </form>
                  {campaign && (
                    <div className="mt-5 flex flex-wrap items-end gap-2 border-t border-neutral-border pt-4">
                      <label className="grid w-full gap-1 text-sm font-semibold sm:w-auto">ID тестового аккаунта
                        <input className={INPUT} inputMode="numeric" value={accountId} maxLength={19}
                          onChange={(event) => setAccountId(event.target.value)} />
                      </label>
                      <button type="button" className={BUTTON} disabled={!canSend || !validAccount} onClick={sendTest}>
                        Отправить тест
                      </button>
                    </div>
                  )}
                  {actionError && <p role="alert" className="mt-3 text-sm text-error-text">{actionError}</p>}
                </section>
              ) : campaign && (
                <section className={CARD} aria-labelledby="campaign-title">
                  <h2 id="campaign-title" className="break-words text-base font-bold text-neutral-text">{campaign.title}</h2>
                  <p className="mt-1 whitespace-pre-wrap break-words text-sm text-neutral-text">{campaign.body}</p>
                  {campaign.deep_link && <p className="mt-2 break-all text-sm text-neutral-text-secondary">{campaign.deep_link}</p>}
                  <p className="mt-2 text-sm text-neutral-text-secondary">
                    {campaign.target_account_id && `Аккаунт №${campaign.target_account_id} · `}{STATUS[campaign.status]}
                    {campaign.expires_at && ` · Срок до ${displayDate(campaign.expires_at)}`}
                  </p>
                  <dl className="mt-4 grid grid-cols-2 gap-3 border-t border-neutral-border pt-4" aria-label="Результаты по устройствам">
                    {RESULTS.map(({ field, label }) => (
                      <div key={field}>
                        <dt className="text-sm text-neutral-text-secondary">{label}</dt>
                        <dd className="text-lg font-bold tabular-nums text-neutral-text">{num(campaign[field])}</dd>
                      </div>
                    ))}
                  </dl>
                </section>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
