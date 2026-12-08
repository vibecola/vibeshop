import * as Sentry from "@sentry/nextjs";
import { INTERNAL_API_BASE_URL } from "@/lib/env";
import {
  beforeSendServerError,
  beforeSendServerTransaction,
  SENTRY_DSN,
  SENTRY_RELEASE,
  SENTRY_SERVER_IGNORE_ERRORS,
  serverTracesSampler,
} from "@/lib/sentry-config";

Sentry.init({
  dsn: SENTRY_DSN,
  release: SENTRY_RELEASE,
  tracesSampler: serverTracesSampler,
  // Node по умолчанию кладёт sentry-trace в любой исходящий запрос. Серверу
  // нужен только api-server — по нему трасса страницы и продолжается.
  tracePropagationTargets: [INTERNAL_API_BASE_URL],
  sendDefaultPii: false,
  ignoreErrors: SENTRY_SERVER_IGNORE_ERRORS,
  beforeSend: beforeSendServerError,
  beforeSendTransaction: beforeSendServerTransaction,
});
