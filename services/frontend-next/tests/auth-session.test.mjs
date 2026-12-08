import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

/**
 * Сессия кабинета: инварианты, которые держатся на трёх файлах сразу и глазами
 * не проверяются.
 *
 * Тест сторожит правила, а не их формулировку: имена строк и числа берутся из
 * исходников, а не переписываются сюда второй раз.
 */

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SERVICES = join(ROOT, "..");
const API_SERVER_CONFIG = join(SERVICES, "api-server", "app", "config.py");

function read(path) {
  return readFileSync(path, "utf8");
}

function next(relativePath) {
  return read(join(ROOT, relativePath));
}

test("обновление по расписанию успевает до смерти access-токена", () => {
  const guard = next("src/components/cabinet/SessionGuard.tsx");
  const config = read(API_SERVER_CONFIG);

  const scheduled = guard.match(/REFRESH_EVERY_MS\s*=\s*(\d+)\s*\*\s*60_000/);
  assert.ok(scheduled, "не нашли REFRESH_EVERY_MS");

  const lifetime = config.match(/ACCESS_TOKEN_EXPIRE_MINUTES:\s*int\s*=\s*(\d+)/);
  assert.ok(lifetime, "не нашли ACCESS_TOKEN_EXPIRE_MINUTES");

  const minutes = Number(scheduled[1]);
  const limit = Number(lifetime[1]);

  // Расписание, доросшее до серверного срока, перестаёт что-либо значить:
  // обновление приходит ровно тогда, когда кука уже мертва.
  assert.ok(
    minutes < limit,
    `обновление раз в ${minutes} мин при токене на ${limit} мин`,
  );
  // И запас должен остаться заметным: точки отсчёта у клиента нет, кука HttpOnly.
  assert.ok(minutes <= limit * 0.8, `запас всего ${limit - minutes} мин`);
});

test("сокет поддержки чинит куку сам, а не ждёт соседний запрос", () => {
  const socket = next("src/lib/support-socket.ts");

  // Резервный опрос бейджа при живом сокете выключен, поэтому «сейчас кто-нибудь
  // рядом обновит куку» — неверное допущение: на 4401 сокет остаётся
  // единственным, кто вообще знает про истёкший токен.
  assert.match(socket, /import\s*\{[^}]*\btryRefreshToken\b[^}]*\}\s*from\s*"\.\/auth-client"/);
  // И `blocked` по авторизации обязан сниматься входом в соседней вкладке:
  // выхода из этого состояния своими силами у сокета нет.
  assert.match(socket, /import\s*\{[^}]*\bsubscribeSession\b[^}]*\}\s*from\s*"\.\/auth-client"/);
});

test("мёртвая сессия доходит до человека одним окном на весь кабинет", () => {
  const chrome = next("src/components/cabinet/CabinetChrome.tsx");
  const guard = next("src/components/cabinet/SessionGuard.tsx");

  // Каркас один на оба кабинета и админку, значит и владелец вопроса один.
  assert.equal(chrome.match(/<SessionGuard\b[^>]*\/>/g)?.length, 1);
  // Окно ведёт на вход и помнит, где человек стоял: без `next` вход выглядит
  // как «ничего не произошло».
  assert.match(guard, /\/login\?next=/);
});

test("страница входа спрашивает о сессии ту ручку, что есть в api-server", () => {
  const client = next("src/lib/auth-client.ts");
  const router = read(join(SERVICES, "api-server", "app", "routers", "auth_session.py"));
  const versions = read(join(SERVICES, "api-server", "app", "api_versions.py"));

  // Гость на /login не должен получать 401 вовсе: CrowdSec банит за пять POST с
  // 401, и два refresh на загрузку набирали это за три F5.
  assert.match(client, /fetch\(`\$\{apiBase\(\)\}\/api\/auth\/session`/);
  assert.match(router, /@router\.get\(\s*"\/auth\/session"/);
  // Только под /api: refresh-кука стоит на path=/api/auth, под /api/v1 её нет.
  const web = versions.slice(versions.indexOf("def build_web"));
  assert.match(web, /auth_session_router\.router/);
  // Имена полей — договор двух сервисов.
  for (const field of ["authenticated", "refreshable"]) {
    assert.match(client, new RegExp(`body\\.${field}|body\\?\\.${field}`));
    assert.match(router, new RegExp(`${field}=`));
  }
});

test("отказ Typesense по ключу выбрасывает ключ из кэша", () => {
  const typesense = next("src/lib/typesense.ts");

  // Часы клиента — единственная проверка годности ключа в кэше, и когда они
  // врут, повторять запрос с тем же ключом можно вечно.
  assert.match(typesense, /forgetSearchKey\(scope\)/);
  assert.match(typesense, /status === 401 \|\| status === 403/);
});
