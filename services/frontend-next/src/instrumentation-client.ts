import * as Sentry from "@sentry/nextjs";
import {
  beforeSendBrowserError,
  browserTracesSampler,
  SENTRY_DENY_URLS,
  SENTRY_DSN,
  SENTRY_IGNORE_ERRORS,
  SENTRY_RELEASE,
} from "@/lib/sentry-config";

Sentry.init({
  dsn: SENTRY_DSN,
  release: SENTRY_RELEASE,
  tunnel: "/error",
  // Заголовок трассы браузер по умолчанию кладёт только в запросы своего
  // origin — это и есть /api/ за nginx, так что tracePropagationTargets не нужен.
  tracesSampler: browserTracesSampler,
  sendDefaultPii: false,
  denyUrls: SENTRY_DENY_URLS,
  ignoreErrors: SENTRY_IGNORE_ERRORS,
  beforeSend: beforeSendBrowserError,
});

export const onRouterTransitionStart = Sentry.captureRouterTransitionStart;
