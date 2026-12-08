"use client";

import * as Sentry from "@sentry/nextjs";
import { useEffect } from "react";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    Sentry.captureException(error);
  }, [error]);

  return (
    <html lang="ru">
      <body>
        <main style={{ maxWidth: 560, margin: "80px auto", padding: "0 24px" }}>
          <h1>Что-то пошло не так</h1>
          <p>Мы уже получили информацию об ошибке. Попробуйте загрузить страницу ещё раз.</p>
          <button type="button" onClick={reset}>
            Повторить
          </button>
        </main>
      </body>
    </html>
  );
}
