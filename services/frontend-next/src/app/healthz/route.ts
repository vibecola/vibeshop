/**
 * Healthcheck для docker-compose. Наружу не публикуется: nginx проксирует в
 * этот сервис только /articles и /_next, так что /healthz виден лишь изнутри
 * сети. Проверяет ровно живость процесса — доступность api-server сюда не
 * входит намеренно, иначе рестарт бэкенда ронял бы и фронт.
 */
export const dynamic = "force-dynamic";

export function GET() {
  return Response.json({ status: "ok" });
}
