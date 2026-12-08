"use client";

import { useEffect, useState } from "react";

import { Section, Toggle } from "@/components/cabinet/sections";
import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import { loadSearchIndexing, saveSearchIndexing, type SearchIndexing } from "@/lib/search-indexing";

/**
 * Карточка «Показывать профиль в Яндексе и Google».
 *
 * Сохраняется сразу, мимо общей кнопки «Сохранить», как занятость мастера:
 * это согласие, а не поле формы. Его нельзя оставить «несохранённым» и
 * откатить «Отменой».
 *
 * Включение идёт через текст согласия: первое нажатие раскрывает его, второе
 * («Согласен») отправляет вместе с версией текста. Выключение без вопросов:
 * отозвать согласие можно всегда и сразу.
 */
export function SearchIndexingSection() {
  const toast = useToast();
  const [state, setState] = useState<SearchIndexing | null>(null);
  const [failed, setFailed] = useState(false);
  const [asking, setAsking] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let alive = true;
    loadSearchIndexing().then((result) => {
      if (!alive) return;
      if (result.ok) setState(result.value);
      else setFailed(true);
    });
    return () => {
      alive = false;
    };
  }, []);

  // Карточка второстепенная: если настройка не загрузилась, профилю это не
  // мешает, и пустой серый блок с ошибкой здесь хуже, чем ничего.
  if (failed || !state) return null;

  const save = async (enabled: boolean) => {
    setSaving(true);
    const result = await saveSearchIndexing(enabled, state.consent_version);
    setSaving(false);
    if (!result.ok) {
      toast(result.error, "error");
      return;
    }
    setState(result.value);
    setAsking(false);
    toast(enabled ? "Профиль откроется поисковикам" : "Профиль закрыт от поисковиков", "success");
  };

  const onToggle = (value: boolean) => {
    if (value) setAsking(true);
    // Согласия ещё нет, текст только раскрыт: выключение просто его прячет.
    else if (!state.enabled) setAsking(false);
    else void save(false);
  };

  const on = state.enabled;

  return (
    <Section className="p-3.5 md:p-8">
      <div className="flex items-center gap-3">
        <div
          className={`flex size-10 shrink-0 items-center justify-center rounded-lg border ${
            on ? "border-emerald-100 bg-emerald-50" : "border-gray-200 bg-gray-50"
          }`}
        >
          <Icon
            name={on ? "person_search" : "search_off"}
            className={`text-[22px] ${on ? "text-emerald-600" : "text-gray-400"}`}
          />
        </div>
        <div className="min-w-0 flex-1">
          <h2 className="text-[15px] font-bold leading-tight text-neutral-text md:text-base">
            {on ? "Профиль виден в Яндексе и Google" : "Профиль скрыт от Яндекса и Google"}
          </h2>
          <p className="mt-0.5 text-[13px] leading-snug text-neutral-text-secondary md:text-sm">
            {on
              ? "Клиенты могут найти вас по имени, городу и работам."
              : "Включите, чтобы клиенты находили вас через поиск."}
          </p>
        </div>
        <Toggle
          checked={on || asking}
          onChange={onToggle}
          label="Показывать профиль в Яндексе и Google"
          color="green"
          disabled={saving}
        />
      </div>

      {asking && !on ? (
        <div className="mt-3.5 rounded-lg border border-gray-100 bg-gray-50 p-3.5 md:mt-5 md:p-5">
          <p className="text-[13px] font-bold text-neutral-text md:text-sm">Согласие на публикацию</p>
          <p className="mt-1.5 text-[13px] leading-relaxed text-neutral-text-secondary md:text-sm">
            {state.consent_text}
          </p>
          <div className="mt-3.5 flex flex-col gap-2 sm:flex-row">
            <button
              type="button"
              onClick={() => void save(true)}
              disabled={saving}
              className="flex h-11 items-center justify-center rounded-xl bg-primary px-5 text-[15px] font-bold text-white transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] disabled:opacity-60 md:hover:bg-blue-600"
            >
              Согласен, показывать
            </button>
            <button
              type="button"
              onClick={() => setAsking(false)}
              disabled={saving}
              className="flex h-11 items-center justify-center rounded-xl border border-gray-200 bg-white px-5 text-[15px] font-bold text-neutral-text transition-[scale] duration-fast ease-out active:scale-[0.98]"
            >
              Не сейчас
            </button>
          </div>
        </div>
      ) : null}
    </Section>
  );
}
