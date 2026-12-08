"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Загрузка одной картинки сразу при выборе — логотип компании, портрет
 * специалиста.
 *
 * Файл уезжает в бакет, как только его выбрали (после обрезки, где она есть),
 * а на карточку встаёт только по «Сохранить»/«Далее»: сервер отдаёт адреса и
 * ничего не пишет, поэтому «Отмена» по-прежнему ничего не оставляет на сайте.
 * Так долгая загрузка с телефона идёт, пока человек заполняет остальное, а
 * ошибка видна на превью сразу, а не через минуту после «Сохранить».
 *
 * Выбрали другой файл, пока ехал прежний, — ответ прежнего отбрасывается:
 * сравнение по самому обещанию, а не по флагу, потому что флаг пришлось бы
 * сбрасывать в каждом месте, где выбор меняется.
 */

export type UploadStatus = "idle" | "uploading" | "error" | "done";

export function usePendingUpload<P, R>(upload: (payload: P) => Promise<R>) {
  const [status, setStatus] = useState<UploadStatus>("idle");
  const [error, setError] = useState<string | null>(null);

  const uploadRef = useRef(upload);
  useEffect(() => {
    uploadRef.current = upload;
  }, [upload]);

  const payload = useRef<P | null>(null);
  const current = useRef<Promise<R | null> | null>(null);

  const run = useCallback((value: P): Promise<R | null> => {
    payload.current = value;
    setStatus("uploading");
    setError(null);
    const promise: Promise<R | null> = uploadRef.current(value).then(
      (result) => {
        if (current.current === promise) setStatus("done");
        return result;
      },
      (reason: unknown) => {
        if (current.current === promise) {
          setStatus("error");
          setError(reason instanceof Error ? reason.message : "Не удалось загрузить файл");
        }
        return null;
      },
    );
    current.current = promise;
    return promise;
  }, []);

  /** Начать загрузку выбранного. Прежняя, если ещё едет, больше не в счёт. */
  const start = useCallback((value: P) => void run(value), [run]);

  /** «Повторить» после ошибки — тот же файл ещё раз. */
  const retry = useCallback(() => {
    if (payload.current !== null) void run(payload.current);
  }, [run]);

  /** Выбор отменён или уже сохранён: ничего не ждём и ничего не показываем. */
  const reset = useCallback(() => {
    payload.current = null;
    current.current = null;
    setStatus("idle");
    setError(null);
  }, []);

  /**
   * Дождаться загрузки перед сохранением. `undefined` — ничего не выбрано,
   * `null` — загрузка не удалась (ошибку уже показывает превью).
   */
  const settle = useCallback(async (): Promise<R | null | undefined> => {
    const promise = current.current;
    if (!promise) return undefined;
    return promise;
  }, []);

  return { status, error, start, retry, reset, settle };
}
