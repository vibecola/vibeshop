import { SENTRY_DSN } from "@/lib/sentry-config";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const MAX_ENVELOPE_BYTES = 1_000_000;

// Без DSN отчёты выключены (e2e-сборка): туннелю некуда слать, и он молча
// принимает конверт, а не падает при загрузке модуля.
const envelopeUrl = SENTRY_DSN ? buildEnvelopeUrl(SENTRY_DSN) : null;

function buildEnvelopeUrl(raw: string): URL {
  const dsn = new URL(raw);
  const projectId = dsn.pathname.split("/").filter(Boolean).at(-1);
  if (!projectId) {
    throw new Error("GlitchTip DSN does not contain a project ID");
  }
  const url = new URL(`/api/${encodeURIComponent(projectId)}/envelope/`, dsn.origin);
  url.searchParams.set("sentry_key", dsn.username);
  url.searchParams.set("sentry_version", "7");
  return url;
}

export async function POST(request: Request) {
  if (!envelopeUrl) return new Response(null, { status: 204 });
  const declaredLength = Number(request.headers.get("content-length"));
  if (Number.isFinite(declaredLength) && declaredLength > MAX_ENVELOPE_BYTES) {
    return Response.json({ status: "payload_too_large" }, { status: 413 });
  }

  const body = await request.arrayBuffer();
  if (body.byteLength === 0) {
    return Response.json({ status: "empty_envelope" }, { status: 400 });
  }
  if (body.byteLength > MAX_ENVELOPE_BYTES) {
    return Response.json({ status: "payload_too_large" }, { status: 413 });
  }

  try {
    const upstream = await fetch(envelopeUrl, {
      method: "POST",
      headers: {
        "Content-Type": request.headers.get("content-type") ?? "text/plain;charset=UTF-8",
      },
      body,
      cache: "no-store",
    });

    const headers = new Headers();
    for (const name of ["retry-after", "x-sentry-rate-limits"]) {
      const value = upstream.headers.get(name);
      if (value) headers.set(name, value);
    }

    return new Response(await upstream.arrayBuffer(), {
      status: upstream.status,
      headers,
    });
  } catch {
    return Response.json({ status: "upstream_unavailable" }, { status: 502 });
  }
}
