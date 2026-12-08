"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useToast } from "@/components/ui/Toast";
import {
  DEFAULT_UNIT,
  MAX_WORKS,
  conditionsChanged,
  countRows,
  formFrom,
  loadWorks,
  rowError,
  saveConditions,
  saveWorks,
  worksChanged,
  type UnitOption,
  type WorkRow,
  type WorkSuggestion,
  type WorksForm,
} from "@/lib/master-works";

/**
 * Состояние экрана «Услуги и цены».
 *
 * Устроено как профиль: `form` — то, что на экране, `baseline` — то, что на
 * сервере, «есть несохранённые изменения» — их сравнение. Всё уезжает одной
 * кнопкой, но двумя ручками и только туда, где что-то изменилось: прайс —
 * `PUT /me/works` (он заменяется целиком), условия — `PATCH /me`.
 */

export type LoadState = "loading" | "ready" | "error";

export function useMasterWorks() {
  const toast = useToast();
  const [state, setState] = useState<LoadState>("loading");
  const [form, setForm] = useState<WorksForm | null>(null);
  const [baseline, setBaseline] = useState<WorksForm | null>(null);
  const [units, setUnits] = useState<UnitOption[]>([]);
  const [saving, setSaving] = useState(false);
  const [attempt, setAttempt] = useState(0);

  const uidCounter = useRef(0);
  const nextUid = useCallback(() => `w${++uidCounter.current}`, []);

  useEffect(() => {
    let alive = true;
    void (async () => {
      setState("loading");
      const loaded = await loadWorks();
      if (!alive) return;
      if (!loaded.ok) {
        setState("error");
        return;
      }
      const snapshot = formFrom(loaded.works, loaded.conditions, nextUid);
      setUnits(loaded.works.units);
      setForm(snapshot);
      setBaseline(structuredClone(snapshot));
      setState("ready");
    })();
    return () => {
      alive = false;
    };
  }, [attempt, nextUid]);

  const dirty = useMemo(
    () => !!form && !!baseline && (worksChanged(form, baseline) || conditionsChanged(form, baseline)),
    [form, baseline],
  );

  const counts = useMemo(() => (form ? countRows(form) : { total: 0, priced: 0 }), [form]);

  const patch = useCallback((changes: Partial<Pick<WorksForm, "minOrder" | "note">>) => {
    setForm((current) => (current ? { ...current, ...changes } : current));
  }, []);

  const patchRow = useCallback((uid: string, changes: Partial<WorkRow>) => {
    setForm((current) =>
      current
        ? {
            ...current,
            groups: current.groups.map((group) => ({
              ...group,
              rows: group.rows.map((row) => (row.uid === uid ? { ...row, ...changes } : row)),
            })),
          }
        : current,
    );
  }, []);

  const removeRow = useCallback((uid: string) => {
    setForm((current) =>
      current
        ? {
            ...current,
            groups: current.groups.map((group) => ({
              ...group,
              rows: group.rows.filter((row) => row.uid !== uid),
            })),
          }
        : current,
    );
  }, []);

  /** Добавить работу из словаря или своими словами. Возвращает `uid` строки. */
  const addRow = useCallback(
    (specializationId: number, source: WorkSuggestion | string): string | null => {
      if (counts.total >= MAX_WORKS) {
        toast(`В прайсе не больше ${MAX_WORKS} работ`, "warning");
        return null;
      }
      const uid = nextUid();
      const row: WorkRow =
        typeof source === "string"
          ? {
              uid,
              workId: null,
              name: source,
              unit: DEFAULT_UNIT,
              canonical: false,
              from: "",
              to: "",
              typicalFrom: null,
              typicalTo: null,
            }
          : {
              uid,
              workId: source.work_id,
              name: source.name,
              unit: source.unit,
              canonical: true,
              from: "",
              to: "",
              typicalFrom: source.typical_price_from,
              typicalTo: source.typical_price_to,
            };
      setForm((current) =>
        current
          ? {
              ...current,
              groups: current.groups.map((group) =>
                group.specializationId === specializationId
                  ? { ...group, rows: [...group.rows, row] }
                  : group,
              ),
            }
          : current,
      );
      return uid;
    },
    [counts.total, nextUid, toast],
  );

  const save = useCallback(async () => {
    if (!form || !baseline || saving) return;
    const broken = form.groups.flatMap((group) => group.rows).find((row) => rowError(row));
    if (broken) {
      toast(`«${broken.name}»: ${rowError(broken)}`, "error");
      return;
    }

    setSaving(true);
    let next = form;
    if (worksChanged(form, baseline)) {
      const result = await saveWorks(form);
      if (!result.ok) {
        setSaving(false);
        toast(result.error, "error");
        return;
      }
      // Ответ сервера — источник правды: свои формулировки получили номер, а
      // совпавшие с алиасом словаря стали его работами.
      next = { ...formFrom(result.works, {}, nextUid), minOrder: form.minOrder, note: form.note };
    }
    if (conditionsChanged(form, baseline)) {
      const error = await saveConditions(form);
      if (error) {
        // Прайс уже сохранён: база сдвигается на него, условия остаются
        // несохранёнными и видны полосой.
        setForm(next);
        setBaseline({ ...structuredClone(next), minOrder: baseline.minOrder, note: baseline.note });
        setSaving(false);
        toast(error, "error");
        return;
      }
    }
    setForm(next);
    setBaseline(structuredClone(next));
    setSaving(false);
    toast("Сохранено");
  }, [form, baseline, saving, toast, nextUid]);

  const cancel = useCallback(() => {
    if (baseline) setForm(structuredClone(baseline));
  }, [baseline]);

  const unitLabel = useCallback(
    (unit: string) => units.find((option) => option.value === unit)?.label ?? "",
    [units],
  );

  return {
    state,
    form,
    units,
    unitLabel,
    counts,
    dirty,
    saving,
    patch,
    patchRow,
    removeRow,
    addRow,
    save,
    cancel,
    reload: () => setAttempt((value) => value + 1),
  };
}

export type MasterWorksController = ReturnType<typeof useMasterWorks>;
