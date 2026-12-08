"use client";

import { useEffect, useState } from "react";

import { STAT_KEYS, type HomeStats } from "@/lib/home-stats";

/**
 * Блок «Уже в Благоустрое»: счётчики и лента участников — порт первой части
 * static/js/home-beta.js.
 *
 * Цифры приходят дважды, и это не дублирование. Серверные (`initial`)
 * отрисованы в HTML, чтобы их видели краулеры и языковые модели: статистика —
 * ровно то, что они охотнее всего цитируют, а страница пересобирается раз в
 * час. Браузер затем уточняет их и дорисовывает ленту аватарок, которую в
 * HTML не впечатать: она случайно перемешана и живёт только в этом кадре.
 *
 * Округление и склонение здесь повторяют `src/lib/home-stats.ts` намеренно —
 * иначе после уточнения на клиенте числа прыгали бы на глазах у посетителя.
 *
 * Если Typesense недоступен и серверных цифр нет — секция остаётся скрытой.
 * Нули вместо неизвестного показывать нельзя: «0 компаний» — это не «мы ещё не
 * посчитали».
 */

type Chip = { key: string; avatar: string; name: string; role: string };

type SpecialistDoc = {
  full_name?: string;
  role?: string;
  avatar_thumbnail?: string;
  specializations?: string[];
};
type CompanyDoc = { name?: string; logo_thumbnail?: string };
type SearchResult<T> = {
  found?: number;
  hits?: Array<{ document?: T }>;
  facet_counts?: Array<{ counts?: Array<{ value: string; count: number }> }>;
};

function plural(count: number, one: string, few: string, many: string): string {
  const mod10 = count % 10;
  const mod100 = count % 100;
  if (mod10 === 1 && mod100 !== 11) return one;
  if (mod10 >= 2 && mod10 <= 4 && !(mod100 >= 12 && mod100 <= 14)) return few;
  return many;
}

/** 6566 → «6 500+ товаров»: большие числа округляем вниз до сотен. */
function format(count: number, one: string, few: string, many: string) {
  let shown = count;
  let suffix = "";
  if (count >= 1000) {
    shown = Math.floor(count / 100) * 100;
    suffix = "+";
  }
  return {
    value: shown.toLocaleString("ru-RU") + suffix,
    // Склоняем по показанному числу, а не по исходному.
    label: plural(shown, one, few, many),
  };
}

function shuffle<T>(items: T[]): T[] {
  const result = items.slice();
  for (let i = result.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [result[i], result[j]] = [result[j], result[i]];
  }
  return result;
}

export function HomeProof({ initial }: { initial: HomeStats | null }) {
  const [stats, setStats] = useState<HomeStats | null>(initial);
  const [chips, setChips] = useState<Chip[]>([]);

  useEffect(() => {
    let cancelled = false;

    (async () => {
      try {
        // Ключ поиска — публичный и с ограниченной областью: он выдаётся
        // отдельным эндпоинтом именно для виджета, а не берётся из бандла.
        const keyRes = await fetch(`${window.location.origin}/api/search/key/widget`, {
          credentials: "omit",
        });
        if (!keyRes.ok) return;
        const keyData = (await keyRes.json()) as { node_url?: string; key?: string };
        if (!keyData.node_url || !keyData.key) return;

        const searchRes = await fetch(`${keyData.node_url.replace(/\/+$/, "")}/multi_search`, {
          method: "POST",
          headers: {
            "X-TYPESENSE-API-KEY": keyData.key,
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            searches: [
              {
                collection: "specialists",
                q: "*",
                per_page: 100,
                facet_by: "role",
                include_fields: "full_name,role,avatar_thumbnail,specializations",
              },
              { collection: "companies", q: "*", per_page: 100, include_fields: "name,logo_thumbnail" },
              { collection: "products", q: "*", per_page: 1, include_fields: "id" },
            ],
          }),
        });
        if (!searchRes.ok) return;

        const data = (await searchRes.json()) as { results?: unknown[] };
        const results = data.results ?? [];
        const specResult = (results[0] ?? {}) as SearchResult<SpecialistDoc>;
        const compResult = (results[1] ?? {}) as SearchResult<CompanyDoc>;
        const prodResult = (results[2] ?? {}) as SearchResult<unknown>;

        const byRole = new Map(
          (specResult.facet_counts?.[0]?.counts ?? []).map((facet) => [facet.value, facet.count]),
        );
        const counts = {
          companies: compResult.found ?? 0,
          experts: byRole.get("expert") ?? 0,
          masters: byRole.get("master") ?? 0,
          products: prodResult.found ?? 0,
        };
        if (cancelled) return;
        if (!Object.values(counts).some((value) => value > 0)) return;

        setStats({
          companies: format(counts.companies, "компания", "компании", "компаний"),
          experts: format(counts.experts, "эксперт", "эксперта", "экспертов"),
          masters: format(counts.masters, "мастер", "мастера", "мастеров"),
          products: format(counts.products, "товар", "товара", "товаров"),
        });

        const collected: Chip[] = [];
        (specResult.hits ?? []).forEach((hit, index) => {
          const doc = hit.document ?? {};
          if (!doc.avatar_thumbnail || !doc.full_name) return;
          collected.push({
            key: `s${index}`,
            avatar: doc.avatar_thumbnail,
            name: doc.full_name,
            role:
              doc.role === "master"
                ? "Мастер"
                : (Array.isArray(doc.specializations) && doc.specializations[0]) || "Эксперт",
          });
        });
        (compResult.hits ?? []).forEach((hit, index) => {
          const doc = hit.document ?? {};
          if (!doc.logo_thumbnail || !doc.name) return;
          collected.push({
            key: `c${index}`,
            avatar: doc.logo_thumbnail,
            name: doc.name,
            role: "Компания",
          });
        });

        // Перемешиваем, чтобы специалисты и компании чередовались.
        setChips(shuffle(collected));
      } catch {
        // Не смогли — секция остаётся с серверными цифрами (или скрытой).
        // Ронять из-за ленты аватарок главную страницу не за что.
      }
    })();

    return () => {
      cancelled = true;
    };
  }, []);

  // Лента короче шести элементов выглядит не лентой, а случайным набором:
  // при бесшовной прокрутке в двух копиях одни и те же лица идут подряд.
  const showMarquee = chips.length >= 6;

  return (
    <section className="home-proof" id="home-proof" hidden={!stats}>
      <div className="home-inner">
        <p className="home-proof-kicker">Уже в Благоустрое</p>
        {/* Без чисел счётчиков нет и в HTML. Секция тогда `hidden`, но
            `hidden` прячет её только от глаз: краулеры и ИИ-агенты читают
            текст разметки и видели «0 компаний, 0 экспертов, 0 мастеров,
            0 товаров» — ровно ту ложь, от которой секцию прятали. */}
        {stats ? (
          <div className="home-stats">
            {STAT_KEYS.map((key) => (
              <div className="home-stat" key={key}>
                <div className="home-stat-num">{stats[key].value}</div>
                <div className="home-stat-label">{stats[key].label}</div>
              </div>
            ))}
          </div>
        ) : null}
      </div>
      {showMarquee ? (
        <div className="home-marquee" aria-hidden="true">
          <div
            className="home-marquee-track"
            style={{ animationDuration: `${Math.max(25, chips.length * 3)}s` }}
          >
            {/* Два одинаковых блока — так прокрутка замыкается без шва. */}
            {[0, 1].map((copy) => (
              <span className="home-marquee-group" key={copy}>
                {chips.map((chip) => (
                  <span className="home-chip" key={`${copy}-${chip.key}`}>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img className="home-chip-avatar" src={chip.avatar} alt="" loading="lazy" />
                    <span className="home-chip-text">
                      <span className="home-chip-name">{chip.name}</span>
                      <span className="home-chip-role">{chip.role}</span>
                    </span>
                  </span>
                ))}
              </span>
            ))}
          </div>
        </div>
      ) : null}
    </section>
  );
}
