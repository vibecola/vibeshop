# Зависимости отдельным слоем: пересобирается только при изменении
# package-lock.json, а не при каждой правке кода.
FROM node:24-alpine AS deps

WORKDIR /app
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci


FROM node:24-alpine AS builder

WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .

# SITE_ORIGIN нужен уже на сборке: он попадает в metadataBase и в canonical,
# а те вычисляются при пререндере, а не в рантайме.
ARG SITE_ORIGIN=
ENV SITE_ORIGIN=${SITE_ORIGIN}
ARG NEXT_PUBLIC_MEDIA_ORIGIN=
ENV NEXT_PUBLIC_MEDIA_ORIGIN=${NEXT_PUBLIC_MEDIA_ORIGIN}

# Та же причина, что у SITE_ORIGIN: PublicRuntime и TrackerScripts читают эти
# две переменные при рендере, а публичные страницы (и кабинет) пререндерятся
# здесь, а не по запросу. В environment: сервиса в docker-compose их не
# хватает — до статических страниц он не доходит вовсе, и без ARG'ов здесь
# страницы навсегда получали бы дев-фолбэк из src/lib/env.ts (адрес трекера
# на 127.0.0.1:3001), даже когда рантайм настроен правильно.
ARG UMAMI_SCRIPT_URL=
ARG UMAMI_WEBSITE_ID=
ENV UMAMI_SCRIPT_URL=${UMAMI_SCRIPT_URL}
ENV UMAMI_WEBSITE_ID=${UMAMI_WEBSITE_ID}

# Slug организации и проекта нужны Sentry CLI во время сборки для загрузки
# sourcemaps в GlitchTip. Они не секретные; SENTRY_AUTH_TOKEN будет передан
# отдельно через BuildKit secret, когда токен будет создан.
ARG SENTRY_URL=
ARG SENTRY_ORG=
ARG SENTRY_PROJECT=
ENV SENTRY_URL=${SENTRY_URL}
ENV SENTRY_ORG=${SENTRY_ORG}
ENV SENTRY_PROJECT=${SENTRY_PROJECT}

# Git sha сборки — release в GlitchTip (NEC-589), CI передаёт тот же sha, что
# ставит тегом образа. Две переменные из одного значения: SENTRY_RELEASE читает
# плагин Sentry, привязывая к нему загружаемые sourcemaps, а NEXT_PUBLIC_ Next
# вшивает в оба бандла для Sentry.init. Разойтись им нельзя — sourcemaps под
# одним release, события под другим не свяжутся. Пустой — сборка не из CI:
# без release нет и запасного DSN (src/lib/sentry-config.ts), локальная сборка
# в боевой проект не пишет.
ARG SENTRY_RELEASE=
ENV SENTRY_RELEASE=${SENTRY_RELEASE}
ENV NEXT_PUBLIC_SENTRY_RELEASE=${SENTRY_RELEASE}

# ASSET_VERSION — то же самое: ?v= в ссылках на /static уезжает в HTML, часть
# которого пререндерится здесь.
#
# Пустым остаться не может, и это принципиально. Файлы в /static/ лежат в общем
# томе под неизменными именами, а nginx отдаёт их с `immutable` ровно тем
# ссылкам, где есть ?v=. Без подписи заменённое фото или логотип до побывавшего
# на сайте посетителя не доедет вовсе — при том, что compose передаёт сюда
# ${GIT_SHA:-}, а GIT_SHA в окружении деплоя никто не выставляет. Поэтому
# фолбэк на отметку времени сборки: она уникальна на выкат и, в отличие от
# времени старта процесса, переживает рестарт контейнера. Тот же приём, что в
# services/frontend/Dockerfile.
#
# Значение считается один раз и кладётся в файл, а не вычисляется в каждой
# стадии: runner ниже читает тот же файл. Посчитай его `date` дважды — и
# пререндеренные страницы ссылались бы на ?v=A, а рисующийся по запросу /login
# (ему нужен секрет капчи) — на ?v=B, то есть каждый посетитель качал бы один
# и тот же шрифт и логотип по два раза.
ARG ASSET_VERSION=
RUN echo "${ASSET_VERSION:-$(date -u +%Y%m%d%H%M%S)}" > /app/.asset_version

ENV NEXT_TELEMETRY_DISABLED=1
# Кэш сборки Next между запусками docker build. Без него каждый образ
# собирается вхолодную: слой с исходниками меняется на любой правке, а
# .next/cache живёт внутри него и умирает вместе с ним. Кэш-маунт BuildKit
# лежит вне слоёв, переживает пересборку и в образ не попадает — ровно как
# соседний маунт на /root/.npm. В standalone он тоже не уезжает: туда
# копируется только server и трассированные модули.
#
# В CI раннер одноразовый, и сам маунт с ним умирает: `cache-to: type=gha`
# сохраняет слои, но не кэш-маунты. Поэтому build.yml переносит содержимое
# маунта через actions/cache (buildkit-cache-dance) — target здесь и
# cache-map там обязаны совпадать.
RUN --mount=type=secret,id=sentry_auth_token \
    --mount=type=cache,target=/app/.next/cache \
    SENTRY_AUTH_TOKEN="$(cat /run/secrets/sentry_auth_token)" \
    ASSET_VERSION="$(cat /app/.asset_version)" \
    npm run build


FROM node:24-alpine AS runner

WORKDIR /app
ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
ENV PORT=3000
ENV HOSTNAME=0.0.0.0

# Не root: образ node создаёт пользователя node сам, отдельный useradd не нужен.
USER node

# output: "standalone" собирает в .next/standalone минимальный сервер вместе с
# нужными модулями. static и public он в себя не включает — их копируем рядом.
COPY --from=builder --chown=node:node /app/.next/standalone ./
COPY --from=builder --chown=node:node /app/.next/static ./.next/static
COPY --from=builder --chown=node:node /app/public ./public

# Статика (шрифты, картинки, иконки для писем api-server, шаблон импорта)
# переехала сюда из services/frontend вместе с гашением той половины. Раздаёт
# её nginx прямо с диска из тома frontend-static, а наполняет том одноразовый
# сервис frontend-static-seed — на этом же образе, потому и лежит она здесь.
#
# Каталог называется static_init, а не static: в проде /app/static перекрыт
# самим томом, и распакуй мы файлы туда, монтирование их бы спрятало. Тот же
# приём был в services/frontend/Dockerfile, оттуда он и переехал.
COPY --from=builder --chown=node:node /app/static ./static_init

# Та же метка, что видел пререндер. Страницы, которые рисуются на запрос (вход —
# из-за секрета капчи), собирают ссылки на /static уже здесь, и без неё у них
# не было бы ?v=, хотя у пререндеренных он есть. Читаем из файла, потому что
# ENV из файла в Dockerfile не задать, а второй ARG разъехался бы с первым.
COPY --from=builder --chown=node:node /app/.asset_version ./.asset_version

EXPOSE 3000

CMD ["sh", "-c", "exec env ASSET_VERSION=\"$(cat /app/.asset_version)\" node server.js"]
