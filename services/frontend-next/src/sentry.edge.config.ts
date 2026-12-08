import * as Sentry from "@sentry/nextjs";
import { INTERNAL_API_BASE_URL } from "@/lib/env";
import {
  beforeSendServerTransaction,
  SENTRY_DSN,
  SENTRY_RELEASE,
  serverTracesSampler,
} from "@/lib/sentry-config";

Sentry.init({
  dsn: SENTRY_DSN,
  release: SENTRY_RELEASE,
  tracesSampler: serverTracesSampler,
  tracePropagationTargets: [INTERNAL_API_BASE_URL],
  sendDefaultPii: false,
  beforeSendTransaction: beforeSendServerTransaction,
});
