"use client";

import { useEffect, useState } from "react";

import { loadCompanyProfile } from "@/lib/company-profile";

import { AdminCrumbs } from "./AdminCrumbs";

/**
 * Крошки «Компании → <название> → <экран>» на админских страницах компании.
 *
 * Название приезжает в браузере, а не с сервера, и это не лень: страницы
 * раздела грузят всё своё в браузере, и один серверный запрос ради строки в
 * крошках задержал бы первый кадр ради текста, который никто не читает первым.
 * Пока названия нет, стоит «Компания #41»: пустое место на его месте прыгало
 * бы шириной, когда название приедет.
 *
 * Вынесено из экрана импорта, потому что экранов компании в админке несколько,
 * и вторая копия этой цепочки разъехалась бы с первой на первой же правке.
 *
 * Серверная страница, отдающая крошки пропом клиентскому экрану, ставит им
 * `key="crumbs"`. Без него React в деве ругается «Each child in a list should
 * have a unique key», хотя список тут ни при чём. Пока модуль этого файла не
 * догружен, Flight-клиент отдаёт элемент ленивой обёрткой. `jsxs` помечает
 * проверенными только обычные элементы, а не обёртку. Развернувшись среди
 * соседей в `<div>` экрана, элемент приходит без ключа и без отметки. Поэтому
 * предупреждение и плавает: оно бывает, только если чанк не успел загрузиться.
 */
export function CompanyCrumbs({
  companyId,
  current,
}: {
  companyId: number;
  /** Название текущего экрана: последнее звено, уже без ссылки. */
  current: string;
}) {
  const [name, setName] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    void loadCompanyProfile(companyId).then((company) => {
      if (alive) setName(company?.name ?? null);
    });
    return () => {
      alive = false;
    };
  }, [companyId]);

  return (
    <AdminCrumbs
      links={[
        { href: "/admin/companies", label: "Компании" },
        {
          href: `/admin/companies/${companyId}`,
          label: name ?? `Компания #${companyId}`,
        },
      ]}
      current={current}
    />
  );
}
