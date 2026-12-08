"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { usePhone } from "@/components/cabinet/usePhone";
import {
  DirectoryField,
  DirectoryFormSheet,
  DirectoryRow,
  DirectoryScreen,
  FIELD_CLASS,
  Highlight,
} from "@/components/admin/Directory";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  buildCityPayload,
  CITY_NAME_MAX,
  CITY_SUGGEST_MIN,
  cityLabel,
  createCity,
  deleteCity,
  draftFromCity,
  draftFromSuggestion,
  EMPTY_CITY_DRAFT,
  fetchCities,
  findDuplicate,
  suggestCities,
  updateCity,
  type AdminCity,
  type CityDraft,
  type CitySuggestion,
} from "@/lib/admin-cities";
import { plural } from "@/lib/format";

/**
 * Города — список, поиск, добавление через подсказки DaData.
 *
 * Регион, координаты центра и ключ ФИАС в форме не набирают: их подставляет
 * выбранная подсказка. Руками задаётся только название и вес сортировки, и это
 * не украшение формы, а её смысл. Координаты центра нужны ручке
 * `/api/cities/resolve`, которая определяет город по точке на карте; ключ ФИАС
 * различает тёзок. Набранные на слух, они молча ломают и то, и другое.
 *
 * **Правка названия сбрасывает подставленное.** В оригинале выбранная подсказка
 * оставляла регион и координаты в скрытых полях навсегда: стерев «Казань» и
 * набрав «Киров», человек сохранял Киров с координатами Казани и без единого
 * знака на экране. Здесь несовпадение имени с подсказкой очищает всё, что
 * приехало вместе с ней.
 */

type Sheet = { mode: "create" } | { mode: "edit"; city: AdminCity };

/**
 * Пауза перед запросом подсказки.
 *
 * Это не движение и к шкале из `globals.css` отношения не имеет: число говорит,
 * сколько ждать, что человек ещё печатает. DaData отвечает на каждый запрос и
 * считает их по тарифу.
 */
const SUGGEST_DEBOUNCE = 250;

export function CitiesClient() {
  const toast = useToast();
  const confirm = useConfirm();

  const [cities, setCities] = useState<AdminCity[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [loadError, setLoadError] = useState("");
  const [search, setSearch] = useState("");

  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [draft, setDraft] = useState<CityDraft>(EMPTY_CITY_DRAFT);
  const [picked, setPicked] = useState<CitySuggestion | null>(null);
  const [formError, setFormError] = useState("");
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState(false);

  const [suggestions, setSuggestions] = useState<CitySuggestion[]>([]);
  /** Почему подсказок нет. Пусто — значит сервис ответил. */
  const [suggestError, setSuggestError] = useState("");
  const [suggesting, setSuggesting] = useState(false);
  const [suggestOpen, setSuggestOpen] = useState(false);
  const suggestAbort = useRef<AbortController | null>(null);
  const phone = usePhone();

  const load = useCallback(async () => {
    try {
      setCities(await fetchCities());
      setState("ready");
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Не удалось загрузить города.");
      setState("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const shown = useMemo(() => {
    const collator = new Intl.Collator("ru");
    const query = search.trim().toLowerCase();
    return [...cities]
      .filter((city) => !query || city.name.toLowerCase().includes(query))
      .sort((a, b) => collator.compare(a.name, b.name));
  }, [cities, search]);

  /**
   * Подсказки спрашиваются по паузе в наборе, а ответ на устаревший запрос
   * отменяется, а не проверяется задним числом. `apiFetch` умеет `signal`, и
   * пустить сюда сырой `fetch` ради отмены было бы запросом мимо обновления
   * токена.
   */
  const nameForSuggest = sheetOpen ? draft.name.trim() : "";
  useEffect(() => {
    if (nameForSuggest.length < CITY_SUGGEST_MIN) {
      setSuggestions([]);
      setSuggestError("");
      setSuggestOpen(false);
      return;
    }
    const timer = window.setTimeout(() => {
      suggestAbort.current?.abort();
      const controller = new AbortController();
      suggestAbort.current = controller;
      setSuggesting(true);
      suggestCities(nameForSuggest, controller.signal)
        .then((result) => {
          setSuggestions(result.items);
          setSuggestError(result.error);
          setSuggestOpen(true);
        })
        .catch(() => {
          /* отмена или обрыв: подсказок просто нет, форма работает без них */
        })
        .finally(() => {
          if (suggestAbort.current === controller) setSuggesting(false);
        });
    }, SUGGEST_DEBOUNCE);
    return () => window.clearTimeout(timer);
  }, [nameForSuggest]);

  const openCreate = () => {
    setSheet({ mode: "create" });
    setDraft(EMPTY_CITY_DRAFT);
    setPicked(null);
    setFormError("");
    setSuggestions([]);
    setSuggestOpen(false);
    setSheetOpen(true);
  };

  const openEdit = (city: AdminCity) => {
    setSheet({ mode: "edit", city });
    setDraft(draftFromCity(city));
    setPicked(null);
    setFormError("");
    setSuggestions([]);
    setSuggestOpen(false);
    setSheetOpen(true);
  };

  const changeName = (value: string) => {
    setFormError("");
    setDraft((prev) => {
      // Имя разошлось с выбранной подсказкой: регион и координаты были её, а не
      // этого города, и оставлять их здесь значит подписать чужие координаты
      // новым именем.
      if (picked && value.trim() !== picked.name) {
        return { ...prev, name: value, region: "", fiasId: "", lat: "", lon: "" };
      }
      return { ...prev, name: value };
    });
    if (picked && value.trim() !== picked.name) setPicked(null);
  };

  const pick = (suggestion: CitySuggestion) => {
    setDraft((prev) => draftFromSuggestion(suggestion, prev.sortWeight));
    setPicked(suggestion);
    setSuggestOpen(false);
    setFormError("");
  };

  const submit = async () => {
    if (!sheet) return;
    const built = buildCityPayload(draft);
    if ("error" in built) {
      setFormError(built.error);
      return;
    }
    const editingId = sheet.mode === "edit" ? sheet.city.id : null;
    const duplicate = findDuplicate(cities, built.payload, editingId);
    if (duplicate) {
      setFormError(`Город «${cityLabel(duplicate)}» уже в справочнике.`);
      return;
    }

    setSaving(true);
    setFormError("");
    try {
      if (editingId === null) {
        const created = await createCity(built.payload);
        setCities((prev) => [...prev, created]);
        toast("Город добавлен");
      } else {
        const saved = await updateCity(editingId, built.payload);
        setCities((prev) => prev.map((city) => (city.id === saved.id ? saved : city)));
        toast("Город сохранён");
      }
      setSheetOpen(false);
    } catch (error) {
      setFormError(error instanceof Error ? error.message : "Не удалось сохранить город.");
    } finally {
      setSaving(false);
    }
  };

  const remove = async (city: AdminCity) => {
    const ok = await confirm({
      title: "Удалить город?",
      message: `«${cityLabel(city)}» исчезнет из географии компаний и специалистов, которые его выбрали. У точек продаж в этом городе город опустеет. Вернуть его нельзя.`,
      confirmLabel: "Удалить",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      await deleteCity(city.id);
      setCities((prev) => prev.filter((item) => item.id !== city.id));
      setSheetOpen(false);
      toast("Город удалён");
    } catch (error) {
      toast(error instanceof Error ? error.message : "Не удалось удалить город.", "error");
    } finally {
      setBusy(false);
    }
  };

  const hasCoords = draft.lat !== "" && draft.lon !== "";

  return (
    <AdminPage
      title="Города"
      description="Города, которые видно в выборе на сайте и в приложении."
      actions={
        <button
          type="button"
          onClick={openCreate}
          disabled={state !== "ready"}
          className="inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:cursor-not-allowed disabled:opacity-40"
        >
          <span className="material-symbols-outlined text-[19px]">add</span>
          Добавить город
        </button>
      }
    >
      <DirectoryScreen
        state={state}
        errorText={loadError}
        onRetry={() => {
          setState("loading");
          void load();
        }}
        search={search}
        onSearchChange={setSearch}
        searchPlaceholder="Поиск по названию города"
        count={cities.length ? plural(shown.length, "город", "города", "городов") : ""}
        hint={
          <span className="flex items-start gap-2">
            <span className="material-symbols-outlined mt-px shrink-0 text-[17px]">info</span>
            <span>
              Вес сортировки поднимает город выше в выборе. Города с одинаковым
              весом идут по алфавиту.
            </span>
          </span>
        }
        total={cities.length}
        shown={shown.length}
        onResetSearch={() => setSearch("")}
        empty={{
          icon: "location_city",
          title: "Городов пока нет",
          text: "Добавьте первый город, чтобы его можно было выбрать на сайте.",
          action: (
            <button
              type="button"
              onClick={openCreate}
              className="inline-flex h-10 items-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white transition-colors hover:bg-primary-dark"
            >
              <span className="material-symbols-outlined text-[19px]">add</span>
              Добавить город
            </button>
          ),
        }}
      >
        <div className="flex flex-col gap-2">
          {shown.map((city) => (
            <DirectoryRow
              key={city.id}
              icon="location_city"
              label={cityLabel(city)}
              disabled={busy}
              title={<Highlight text={city.name} query={search} />}
              meta={
                <>
                  <span>ID {city.id}</span>
                  {city.region ? <span>{city.region}</span> : null}
                  {city.lat !== null && city.lon !== null ? (
                    <span className="inline-flex items-center gap-0.5 text-emerald-600">
                      <span className="material-symbols-outlined text-[13px]">location_on</span>
                      центр задан
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-0.5 text-amber-600">
                      <span className="material-symbols-outlined text-[13px]">location_off</span>
                      без координат
                    </span>
                  )}
                  {city.sort_weight ? <span>вес {city.sort_weight}</span> : null}
                </>
              }
              onEdit={() => openEdit(city)}
              onDelete={() => void remove(city)}
            />
          ))}
        </div>
      </DirectoryScreen>

      <DirectoryFormSheet
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
        title={sheet?.mode === "edit" ? "Изменить город" : "Добавить город"}
        error={formError}
        saving={saving}
        onSubmit={() => void submit()}
        onDelete={sheet?.mode === "edit" ? () => void remove(sheet.city) : undefined}
      >
        {/* Список подсказок закрывается, когда фокус ушёл за пределы поля
            вместе с ним: проверка по `relatedTarget`, а не `onBlur` у самого
            `input`. Иначе уход на кнопку подсказки закрывал бы список раньше,
            чем по ней нажмут. */}
        <div
          className="relative"
          onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
              setSuggestOpen(false);
            }
          }}
        >
          <DirectoryField
            label="Название города"
            required
            hint="Начните вводить и выберите из подсказок. Регион и координаты подставятся сами."
            counter={{ length: draft.name.length, max: CITY_NAME_MAX }}
          >
            <span className="relative block">
              <input
                type="text"
                value={draft.name}
                autoComplete="off"
                role="combobox"
                aria-expanded={suggestOpen}
                aria-autocomplete="list"
                onChange={(event) => changeName(event.target.value)}
                onFocus={() => {
                  if (suggestions.length) setSuggestOpen(true);
                }}
                placeholder="Например: Киров"
                className={FIELD_CLASS}
              />
              {suggesting ? (
                <span className="material-symbols-outlined absolute right-3 top-1/2 -translate-y-1/2 animate-spin text-[17px] text-neutral-text-secondary">
                  progress_activity
                </span>
              ) : null}
            </span>
          </DirectoryField>

          {suggestOpen ? (
            /* Список стоит под всем полем, а не под самим `input`: высота
               подписи и подсказки известна только вёрстке, и вписанное сюда
               число было бы её второй записью.
               На телефоне он не всплывает, а стоит в потоке формы: всплывающий
               список внутри прокрутки шторки с поднятой клавиатурой обрезался
               бы на полстроки, а шторка прокручивается — пусть растёт форма. */
            <div
              className={
                phone
                  ? "mt-2 overflow-hidden rounded-lg border border-neutral-border bg-white"
                  : "absolute inset-x-0 top-full z-20 max-h-60 overflow-y-auto rounded-lg border border-neutral-border bg-white shadow-xl"
              }
            >
              {suggestError ? (
                /* «Город не нашёлся» здесь было бы неправдой: сервис подсказок
                   не отвечал, и сохранять город без координат центра из-за
                   этого не нужно. */
                <p className="px-4 py-3 text-sm text-amber-700">{suggestError}</p>
              ) : suggestions.length === 0 ? (
                <p className="px-4 py-3 text-sm text-neutral-text-secondary">
                  Город не нашёлся. Можно сохранить как есть, без координат.
                </p>
              ) : (
                suggestions.map((suggestion) => (
                  <button
                    key={`${suggestion.fias_id ?? suggestion.name}`}
                    type="button"
                    onClick={() => pick(suggestion)}
                    className="flex min-h-11 w-full flex-col items-start justify-center gap-0.5 border-b border-neutral-border/60 px-4 py-2.5 text-left transition-colors last:border-0 hover:bg-gray-50 active:bg-gray-100"
                  >
                    <span className="text-sm text-neutral-text">{suggestion.label}</span>
                    <span className="text-xs text-neutral-text-secondary">
                      {suggestion.lat === null ? "Без координат центра" : "С координатами центра"}
                    </span>
                  </button>
                ))
              )}
            </div>
          ) : null}
        </div>

        <div className="rounded-lg border border-neutral-border bg-[#f8f9fb] p-3.5">
          <p className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary">
            <span className="material-symbols-outlined text-[14px]">auto_awesome</span>
            Приезжает из подсказки
          </p>
          <dl className="mt-2.5 flex flex-col gap-1.5 text-sm">
            <div className="flex justify-between gap-3">
              <dt className="text-neutral-text-secondary">Регион</dt>
              <dd className="min-w-0 break-words text-right font-medium text-neutral-text">
                {draft.region || "не задан"}
              </dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-neutral-text-secondary">Центр города</dt>
              <dd className="font-medium text-neutral-text">
                {hasCoords ? `${draft.lat}, ${draft.lon}` : "не задан"}
              </dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-neutral-text-secondary">Ключ ФИАС</dt>
              <dd className="min-w-0 break-all text-right font-mono text-xs text-neutral-text">
                {draft.fiasId || "не задан"}
              </dd>
            </div>
          </dl>
          {!hasCoords ? (
            <p className="mt-2.5 text-xs leading-relaxed text-amber-700">
              Без координат город не подставится по точке на карте. Выберите его
              из подсказок.
            </p>
          ) : null}
        </div>

        <DirectoryField
          label="Вес сортировки"
          hint="Чем больше, тем выше город в выборе. Задаётся вручную."
        >
          <input
            type="number"
            min={0}
            step={1}
            value={draft.sortWeight}
            onChange={(event) => {
              setDraft((prev) => ({ ...prev, sortWeight: event.target.value }));
              setFormError("");
            }}
            className={FIELD_CLASS}
          />
        </DirectoryField>
      </DirectoryFormSheet>
    </AdminPage>
  );
}
