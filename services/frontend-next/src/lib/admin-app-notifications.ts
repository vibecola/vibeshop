import { apiFetch, type ApiRequestInit } from "./auth-client";

const BASE = "/api/admin/app-notifications";

export type NotificationAudience = {
  enabled_accounts: number;
  os_allowed_accounts: number;
  reachable_accounts: number;
  guest_allowed_installations: number;
  guest_reachable_installations: number;
  reachable_devices: number;
};

export type CampaignFields = {
  title: string;
  body: string;
  deep_link: string;
  expires_at: string;
};

export type PushCampaign = Omit<CampaignFields, "expires_at"> & {
  id: string;
  target_account_id: string | null;
  status: "draft" | "running" | "completed";
  expires_at: string | null;
  created_at: string | null;
  started_at: string | null;
  accepted: number;
  pending: number;
  skipped: number;
  failed: number;
};

async function request(path: string, fallback: string, init?: ApiRequestInit): Promise<Response> {
  const response = await apiFetch(`${BASE}${path}`, init);
  if (!response) throw new Error("Нет связи с сервером.");
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(typeof body?.detail === "string" ? body.detail : fallback);
  }
  return response;
}

export async function fetchNotificationAudience(signal?: AbortSignal): Promise<NotificationAudience> {
  const response = await request("/audience", "Не удалось загрузить аудиторию.", { signal });
  return response.json();
}

export async function fetchPushCampaigns(signal?: AbortSignal): Promise<PushCampaign[]> {
  const response = await request("/campaigns", "Не удалось загрузить рассылки.", { signal });
  const data = (await response.json()) as { campaigns: PushCampaign[] };
  return data.campaigns;
}

export async function savePushCampaign(id: string | null, fields: CampaignFields): Promise<PushCampaign> {
  const response = await request(id ? `/campaigns/${id}` : "/campaigns", "Не удалось сохранить рассылку.", {
    method: id ? "PATCH" : "POST",
    body: fields,
  });
  return response.json();
}

export async function startPushCampaign(id: string): Promise<PushCampaign> {
  const response = await request(`/campaigns/${id}/start`, "Не удалось запустить рассылку.", {
    method: "POST",
  });
  return response.json();
}

export async function testPushCampaign(id: string, accountId: string): Promise<void> {
  await request(`/campaigns/${id}/test`, "Не удалось поставить тестовый пуш в очередь.", {
    method: "POST",
    body: { account_id: accountId },
  });
}

export async function sendAccountPush(
  fields: Omit<CampaignFields, "expires_at"> & { account_id: string; request_id: string },
): Promise<PushCampaign> {
  const response = await request("/account-pushes", "Не удалось поставить пуш в очередь.", {
    method: "POST",
    body: fields,
  });
  return response.json();
}
