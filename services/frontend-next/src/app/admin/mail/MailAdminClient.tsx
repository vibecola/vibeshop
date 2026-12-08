"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminEmpty, AdminError, AdminSkeleton } from "@/components/admin/States";
import { Tabs } from "@/components/admin/Tabs";
import { Icon } from "@/components/icons";
import {
  fetchMailBounces,
  type MailBounce,
  type MailPeriod,
} from "@/lib/admin-mail";
import { num, plural } from "@/lib/format";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

import { shortDateTime } from "../procurement/EmailDelivery";

/**
 * Почта: чья почта отвечает отказом — нет ящика, нет такого домена, ящик переполнен.
 * Письмо в «Спаме» отказа не даёт, его отсюда не видно.
 */

type Load = "loading" | "ready" | "error";

const PERIODS: { value: MailPeriod; label: string }[] = [
  { value: "7", label: "7 дней" },
  { value: "30", label: "30 дней" },
  { value: "90", label: "90 дней" },
];

const BOX = "rounded-2xl border border-gray-100 bg-white shadow-sm";

function useLoad<T>(load: () => Promise<T>, deps: unknown[]): [T | null, Load, () => void] {
  const [data, setData] = useState<T | null>(null);
  const [state, setState] = useState<Load>("loading");
  const [key, setKey] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setState((prev) => (prev === "ready" ? prev : "loading"));
    load()
      .then((value) => {
        if (cancelled) return;
        setData(value);
        setState("ready");
      })
      .catch(() => {
        if (!cancelled) setState("error");
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, key]);
  return [data, state, () => setKey((value) => value + 1)];
}

function accountHref(bounce: MailBounce): string | null {
  const account = bounce.account;
  if (account?.company_id) return `/admin/companies/${account.company_id}`;
  if (account?.specialist_id) return `/admin/specialists/${account.specialist_id}`;
  return null;
}

function BounceRow({ bounce }: { bounce: MailBounce }) {
  const href = accountHref(bounce);
  const name = bounce.account?.name;
  return (
    <li className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-0.5 border-t border-gray-100 px-5 py-3 first:border-0 md:grid-cols-[minmax(0,1.1fr)_minmax(0,1.2fr)_minmax(0,1.3fr)_auto] md:items-center">
      <span className="min-w-0 truncate text-sm font-bold">
        {name && href ? (
          <Link href={href} className="text-neutral-text hover:text-primary">
            {name}
          </Link>
        ) : (
          <span className="font-normal text-neutral-text-secondary">{name ?? "адрес ничей"}</span>
        )}
      </span>
      <span className="justify-self-end text-xs text-neutral-text-secondary md:order-last">
        {shortDateTime(bounce.bounced_at)}
      </span>
      <span className="col-span-2 min-w-0 break-all text-[13px] text-neutral-text md:col-span-1">
        {bounce.address}
      </span>
      <span className="col-span-2 min-w-0 text-[13px] md:col-span-1" title={bounce.diagnostic ?? undefined}>
        <span className="text-red-600">{bounce.reason}</span>
        {bounce.bounces_count > 1 ? (
          <span className="text-neutral-text-secondary"> · {plural(bounce.bounces_count, "раз", "раза", "раз")}</span>
        ) : null}
        {bounce.account?.dismissed ? (
          <span className="text-neutral-text-secondary"> · отметил «адрес верный»</span>
        ) : null}
      </span>
    </li>
  );
}

export function MailAdminClient() {
  const [period, setPeriod] = useState<MailPeriod>("30");
  const [draft, setDraft] = useState("");
  const [q, setQ] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => setQ(draft.trim()), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [draft]);

  const [bounces, bouncesState, retryBounces] = useLoad(() => fetchMailBounces(period, q), [period, q]);

  return (
    <AdminPage
      title="Почта"
      description="Кому наши письма не доходят"
      actions={<Tabs value={period} options={PERIODS} onChange={setPeriod} ariaLabel="Период" />}
    >
      <div className="mt-4 flex flex-col gap-6 pb-8">
        <section className="flex flex-col gap-3">
          <div className="flex flex-col gap-3 px-1 sm:flex-row sm:items-center sm:justify-between">
            <h2 className="text-base font-bold text-neutral-text">
              Почта не доходит
              {bounces?.length ? (
                <span className="ml-1.5 font-normal text-neutral-text-secondary">{num(bounces.length)}</span>
              ) : null}
            </h2>
            <label className="flex h-11 w-full items-center gap-2 rounded-xl border border-neutral-border bg-white px-3 shadow-sm focus-within:border-primary sm:max-w-xs md:h-9">
              <Icon name="search" className="text-[20px] text-gray-400" />
              <input
                type="search"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                placeholder="Адрес, компания, специалист"
                className="min-w-0 flex-1 border-0 bg-transparent p-0 text-base text-neutral-text outline-none placeholder:text-gray-400 focus:ring-0 md:text-sm"
              />
            </label>
          </div>
          {bouncesState === "error" ? <AdminError onRetry={retryBounces} /> : null}
          {bouncesState === "loading" && !bounces ? <AdminSkeleton rows={4} height="h-14" /> : null}
          {bounces && bouncesState !== "error" ? (
            bounces.length ? (
              <ul className={BOX}>
                {bounces.map((bounce) => (
                  <BounceRow key={bounce.address} bounce={bounce} />
                ))}
              </ul>
            ) : (
              <AdminEmpty
                icon="mark_email_read"
                title={q ? "Ничего не нашлось" : "За этот период отказов не было"}
              />
            )
          ) : null}
        </section>
      </div>
    </AdminPage>
  );
}
