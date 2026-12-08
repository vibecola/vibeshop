"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { EMPTY_QUERY, searchCompanies, type CompanyDoc } from "@/lib/admin-companies";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Развилка «чей каталог импортируем».
 *
 * На FastAPI здесь стояло поле «Введите ID компании» и кнопка «Выбрать
 * компанию»: экран открывался пустым и требовал число, которого человек с
 * собой обычно не приносил. Узнать его было негде, кроме как открыть список
 * компаний в соседней вкладке и переписать цифры из адреса.
 *
 * Поэтому здесь поиск по названию, а не поле для id. Компании ищутся тем же
 * запросом, что и на `/admin/companies` — `searchCompanies` по админскому
 * ключу Typesense, второго описания того же документа заводить не надо.
 *
 * Поле id при этом осталось: у поддержки id часто уже есть (он в письме, в
 * задаче, в адресе присланной ссылки), и заставлять её искать по названию то,
 * что уже названо числом, было бы шагом назад.
 */


type State = "idle" | "loading" | "done" | "error";

export function CompanyGateClient() {
  const [text, setText] = useState("");
  const [companies, setCompanies] = useState<CompanyDoc[]>([]);
  const [state, setState] = useState<State>("idle");
  const [companyId, setCompanyId] = useState("");

  const requestId = useRef(0);

  useEffect(() => {
    const query = text.trim();
    const timer = setTimeout(() => {
      // Ответы нумерованы: при быстром вводе выдача от более раннего запроса
      // приходит позже и без номера перезаписала бы актуальную.
      const id = ++requestId.current;
      setState("loading");

      void (async () => {
        try {
          const result = await searchCompanies({ ...EMPTY_QUERY, search: query });
          if (id !== requestId.current) return;
          setCompanies(result.companies);
          setState("done");
        } catch {
          if (id !== requestId.current) return;
          setState("error");
        }
      })();
    }, SEARCH_DEBOUNCE_MS);

    return () => clearTimeout(timer);
  }, [text]);

  const trimmedId = companyId.trim();
  const idIsValid = /^\d+$/.test(trimmedId);

  return (
    <div className="flex flex-col gap-6">
      <section className="rounded-2xl border border-neutral-border bg-white p-5 shadow-sm">
        <h2 className="text-base font-bold text-neutral-text">Найдите компанию</h2>
        <p className="mt-1 text-sm text-neutral-text-secondary">
          Дальше откроется тот же экран импорта, который видит сама компания.
        </p>

        <div className="relative mt-4">
          <span className="material-symbols-outlined absolute left-3 top-1/2 -translate-y-1/2 text-[18px] text-neutral-text-secondary">
            search
          </span>
          <input
            type="search"
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="Название компании"
            className="w-full rounded-lg border border-neutral-border py-2.5 pl-9 pr-4 text-sm font-medium text-neutral-text transition-colors duration-fast ease-settle focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/30"
          />
        </div>

        <div className="mt-4">
          {state === "error" ? (
            <p className="text-sm text-neutral-text-secondary">
              Поиск не ответил. Откройте компанию из списка компаний.
            </p>
          ) : state === "done" && companies.length === 0 ? (
            <p className="text-sm text-neutral-text-secondary">
              По этому запросу компаний нет.
            </p>
          ) : (
            <ul className="flex flex-col divide-y divide-neutral-border">
              {companies.map((company) => (
                <li key={company.id}>
                  <Link
                    href={`/admin/companies/${company.id}/catalog-import`}
                    className="flex items-center gap-3 py-3 transition-colors duration-fast ease-settle hover:bg-gray-50"
                  >
                    <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-[#f0f2f4]">
                      <span className="material-symbols-outlined text-[19px] text-neutral-text-secondary">
                        storefront
                      </span>
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-semibold text-neutral-text">
                        {company.name}
                      </span>
                      <span className="block text-xs text-neutral-text-secondary">
                        id {company.id}
                      </span>
                    </span>
                    <span className="material-symbols-outlined text-[19px] text-neutral-text-secondary">
                      chevron_right
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <section className="rounded-2xl border border-neutral-border bg-white p-5 shadow-sm">
        <h2 className="text-base font-bold text-neutral-text">Или откройте по номеру</h2>
        <p className="mt-1 text-sm text-neutral-text-secondary">
          Номер компании виден в адресе её карточки.
        </p>

        <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:items-center">
          <div className="relative w-full sm:max-w-xs">
            <span className="material-symbols-outlined absolute left-3 top-1/2 -translate-y-1/2 text-[18px] text-neutral-text-secondary">
              tag
            </span>
            <input
              type="text"
              inputMode="numeric"
              value={companyId}
              onChange={(event) => setCompanyId(event.target.value)}
              placeholder="например, 42"
              className="w-full rounded-lg border border-neutral-border py-2.5 pl-9 pr-4 text-sm font-medium text-neutral-text transition-colors duration-fast ease-settle focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/30"
            />
          </div>
          {/* Ссылка, а не кнопка с `router.push`: адрес известен заранее, и
              открыть его в новой вкладке — обычное дело для поддержки. */}
          <Link
            href={idIsValid ? `/admin/companies/${trimmedId}/catalog-import` : "#"}
            aria-disabled={!idIsValid}
            tabIndex={idIsValid ? undefined : -1}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-4 py-2.5 text-sm font-bold transition-colors duration-fast ease-settle ${
              idIsValid
                ? "bg-primary text-white hover:bg-primary-dark"
                : "pointer-events-none bg-gray-100 text-neutral-text-secondary"
            }`}
          >
            <span className="material-symbols-outlined text-[18px]">arrow_forward</span>
            Открыть
          </Link>
        </div>
      </section>
    </div>
  );
}
