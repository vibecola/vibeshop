/**
 * Подсказки об обновлениях: что аккаунт уже видел.
 *
 * Форма ответов — `ToursResponse` и `TourSeenResponse` из
 * `api-server/app/routers/tours.py`. Отметки живут в состоянии прогона:
 * `toursSeen` (какие id считать виденными на старте) и `toursMarked` (что
 * записал сайт по ходу теста), чтобы спек мог проверить, чем показ
 * закончился.
 */

export async function handle({ path, method, json, state, readBody }) {
  if (path === "/api/users/me/tours" && method === "GET") {
    if (state.userStatus !== 200) return json(state.userStatus, { detail: "нет сессии" });
    const seen = String(state.toursSeen ?? "")
      .split(",")
      .filter(Boolean)
      .map((tour_id) => ({
        tour_id,
        outcome: "completed",
        step: 0,
        seen_at: "2026-09-01T00:00:00Z",
      }));
    return json(200, { seen, account_created_at: state.accountCreatedAt });
  }

  const mark = path.match(/^\/api\/users\/me\/tours\/([a-z0-9-]+)$/);
  if (mark && method === "PUT") {
    if (state.userStatus !== 200) return json(state.userStatus, { detail: "нет сессии" });
    const body = JSON.parse((await readBody()) || "{}");
    state.toursMarked.push({ tour_id: mark[1], outcome: body.outcome, step: body.step ?? 0 });
    return json(200, {
      tour_id: mark[1],
      outcome: body.outcome,
      step: body.step ?? 0,
      seen_at: new Date().toISOString(),
    });
  }

  return false;
}
