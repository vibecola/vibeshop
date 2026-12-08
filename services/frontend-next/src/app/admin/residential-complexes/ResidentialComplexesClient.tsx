"use client";

import { useEffect, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { FIELD } from "@/components/cabinet/sections";
import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import { type City, loadCities } from "@/lib/cities";
import {
  type ResidentialComplex,
  createComplex,
  loadAllComplexes,
  updateComplex,
} from "@/lib/residential-complexes";

/**
 * Справочник ЖК одного города: добавить, переименовать, скрыть.
 *
 * Удаления нет: на ЖК ссылаются проекты. Скрытый ЖК пропадает из выбора в
 * формах, а у проектов, где он уже стоит, остаётся. Город у ЖК с проектами
 * сервер сменить не даст, поэтому смены города здесь нет вовсе.
 */

const byName = (a: ResidentialComplex, b: ResidentialComplex) => a.name.localeCompare(b.name, "ru");

export function ResidentialComplexesClient() {
  const toast = useToast();
  const [cities, setCities] = useState<City[]>([]);
  const [cityId, setCityId] = useState<number | null>(null);
  const [items, setItems] = useState<ResidentialComplex[] | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<{ id: number; name: string } | null>(null);

  useEffect(() => {
    loadCities().then(setCities);
  }, []);

  useEffect(() => {
    if (cityId === null) {
      setItems(null);
      return;
    }
    let alive = true;
    setItems(null);
    loadAllComplexes(cityId).then((result) => {
      if (!alive) return;
      if (result.ok) {
        setItems([...result.value].sort(byName));
      } else {
        setItems([]);
        toast(result.error, "error");
      }
    });
    return () => {
      alive = false;
    };
  }, [cityId, toast]);

  const replace = (next: ResidentialComplex) =>
    setItems((prev) => (prev ?? []).map((item) => (item.id === next.id ? next : item)).sort(byName));

  const add = async () => {
    if (cityId === null || !draft.trim()) return;
    setBusy(true);
    const result = await createComplex(cityId, draft.trim());
    setBusy(false);
    if (!result.ok) {
      toast(result.error, "error");
      return;
    }
    setDraft("");
    setItems((prev) => [...(prev ?? []), result.value].sort(byName));
    toast(`ЖК «${result.value.name}» добавлен`, "success");
  };

  const rename = async () => {
    if (!editing || !editing.name.trim()) return;
    setBusy(true);
    const result = await updateComplex(editing.id, { name: editing.name.trim() });
    setBusy(false);
    if (!result.ok) {
      toast(result.error, "error");
      return;
    }
    setEditing(null);
    replace(result.value);
  };

  const toggle = async (item: ResidentialComplex) => {
    setBusy(true);
    const result = await updateComplex(item.id, { is_active: !item.is_active });
    setBusy(false);
    if (!result.ok) {
      toast(result.error, "error");
      return;
    }
    replace(result.value);
  };

  return (
    <AdminPage
      title="Жилые комплексы"
      description="Список для поля «Жилой комплекс» в проектах. По нему сайт собирает подборки работ."
    >
      <section className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm md:p-6">
        <label htmlFor="rc-city" className="mb-1.5 block text-sm font-medium text-gray-700">
          Город
        </label>
        <select
          id="rc-city"
          value={cityId ?? ""}
          onChange={(event) => setCityId(event.target.value ? Number(event.target.value) : null)}
          className={FIELD}
        >
          <option value="">Выберите город</option>
          {cities.map((city) => (
            <option key={city.id} value={city.id}>
              {city.name}
            </option>
          ))}
        </select>

        {cityId !== null ? (
          <form
            className="mt-4 flex gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              void add();
            }}
          >
            <input
              type="text"
              value={draft}
              maxLength={150}
              placeholder="Название без «ЖК», например Левобережье"
              aria-label="Название нового ЖК"
              onChange={(event) => setDraft(event.target.value)}
              className={FIELD}
            />
            <button
              type="submit"
              disabled={busy || !draft.trim()}
              className="flex shrink-0 items-center gap-1.5 rounded-lg bg-primary px-4 text-sm font-bold text-white disabled:opacity-60"
            >
              <Icon name="add" className="text-lg" />
              Добавить
            </button>
          </form>
        ) : null}
      </section>

      {cityId !== null ? (
        <section className="rounded-xl border border-gray-100 bg-white shadow-sm">
          {items === null ? (
            <p className="p-4 text-sm text-gray-400">Загрузка…</p>
          ) : items.length === 0 ? (
            <p className="p-4 text-sm text-gray-500">В этом городе ЖК пока нет.</p>
          ) : (
            <ul className="divide-y divide-gray-100">
              {items.map((item) => (
                <li key={item.id} className="flex items-center gap-2 px-4 py-3">
                  {editing?.id === item.id ? (
                    <form
                      className="flex flex-1 gap-2"
                      onSubmit={(event) => {
                        event.preventDefault();
                        void rename();
                      }}
                    >
                      <input
                        type="text"
                        autoFocus
                        value={editing.name}
                        maxLength={150}
                        aria-label="Новое название ЖК"
                        onChange={(event) => setEditing({ id: item.id, name: event.target.value })}
                        className={FIELD}
                      />
                      <button
                        type="submit"
                        disabled={busy}
                        aria-label="Сохранить название"
                        className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-primary text-white"
                      >
                        <Icon name="check" className="text-lg" />
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditing(null)}
                        aria-label="Отменить"
                        className="flex size-10 shrink-0 items-center justify-center rounded-lg border border-gray-200"
                      >
                        <Icon name="close" className="text-lg" />
                      </button>
                    </form>
                  ) : (
                    <>
                      <span
                        className={`min-w-0 flex-1 truncate text-sm ${
                          item.is_active ? "text-neutral-text" : "text-gray-400 line-through"
                        }`}
                      >
                        {item.name}
                      </span>
                      <button
                        type="button"
                        onClick={() => setEditing({ id: item.id, name: item.name })}
                        aria-label={`Переименовать ${item.name}`}
                        className="flex size-9 items-center justify-center rounded-lg text-gray-500 md:hover:bg-gray-50"
                      >
                        <Icon name="edit" className="text-lg" />
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void toggle(item)}
                        aria-label={item.is_active ? `Скрыть ${item.name}` : `Вернуть ${item.name}`}
                        title={item.is_active ? "Скрыть из выбора" : "Вернуть в выбор"}
                        className="flex size-9 items-center justify-center rounded-lg text-gray-500 md:hover:bg-gray-50"
                      >
                        <Icon
                          name={item.is_active ? "visibility" : "visibility_off"}
                          className="text-lg"
                        />
                      </button>
                    </>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      ) : null}
    </AdminPage>
  );
}
