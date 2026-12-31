import { apiClient } from "./client";

export interface SystemSettings {
  email_pull_paused: boolean;
  /** Whether the automatic scheduler can even start on THIS server - set once at deploy time
   *  (EMAIL_POLL_MINUTES), not from this screen. <= 0 means the background loop never starts
   *  at all, no matter what email_pull_paused says - a separate question from "paused". */
  email_poll_minutes: number;
  extraction_paused: boolean;
  /** Never any part of the key itself, not even masked - a partial value is still
   *  something "anyone can take". Changing it is a write-only action. */
  openai_api_key_set: boolean;
  /** A SEPARATE key from the one above (see setOpenAIAdminKey) - only used to read real
   *  spend for Spend Analytics, never to make calls. */
  openai_admin_key_set: boolean;
  /** The test server's own OpenAI account - read for Finance > Expenses only. */
  openai_sit_admin_key_set: boolean;
  email_poll_workers: number;
  /** What THIS server can actually sustain (one thread per CPU core) - a hard ceiling,
   *  not a suggestion; the backend refuses anything above it. */
  max_email_poll_workers: number;
  /** How many real ERP submissions (browser automation) run at once across the whole app -
   *  see app/core/erp_queue.py. Defaults to 1: two jobs approved moments apart no longer run
   *  two simultaneous ERP logins against the same account. */
  erp_script_workers: number;
  max_erp_script_workers: number;
  /** Auto: the server sizes the ERP worker pool itself from free memory, CPU cores and load,
   *  on every queued run. `_value` is what Auto would pick right now. */
  erp_script_workers_auto?: boolean;
  erp_script_workers_auto_value?: number;
  /** Large-job lane + practice AI (SIT only). */
  large_job_parallel_calls?: number;
  practice_ai_mode?: "off" | "record" | "replay";
  practice_ai_allowed?: boolean;
  /** Manually entered (see setOpenAIBalance) - OpenAI has no API, not even the Admin key,
   *  that returns account credit balance or its expiry. null when never set. */
  openai_balance_usd: number | null;
  /** YYYY-MM-DD, or null if never set / no expiry entered. */
  openai_balance_expiry: string | null;
  /** Which engine production document classification and field extraction use -
   *  "document_text" (the document's own text) or "page_images" (the page image, read by
   *  the vision model). These were named after the models of the day until 7 Dec 2026
   *  ("ocr_gpt4o_mini" / "gpt5_mini_vision"); the model is a separate setting and had long
   *  since moved on, so they are named after what they do. Never affects the
   *  Template Wizard's own training flow, which always stays on OCR text + gpt-4o-mini. */
  extraction_engine: "document_text" | "page_images";
  /** How many pooled keys (see listOpenAIKeyPool) are actually in rotation right now. 0
   *  means every OpenAI call still uses the single key above. */
  openai_key_pool_active_count: number;
  /** The AI models in use right now (server .env), the same for every template. */
  ai_models: {
    /** What reads every document's pages: the vision model when the engine reads page images. */
    document_model: string;
    reads_page_images: boolean;
    /** Text-only calls (some computed fields, small helpers). */
    text_model: string;
    vision_model: string;
  };
}

export const EXTRACTION_ENGINE_OPTIONS: { value: SystemSettings["extraction_engine"]; label: string }[] = [
  { value: "document_text", label: "The document's own text" },
  { value: "page_images", label: "The page images (AI vision)" },
];

export async function getSystemSettings(): Promise<SystemSettings> {
  const { data } = await apiClient.get<SystemSettings>("/system-settings");
  return data;
}

/** Turning this ON also clears any message caught mid-read - it was opened but nothing
 *  completed for it, so the response reports how many were cleared back to retriable. */
export async function setEmailPullPaused(
  paused: boolean,
): Promise<SystemSettings & { cleared_in_progress: number }> {
  const { data } = await apiClient.post<SystemSettings & { cleared_in_progress: number }>(
    "/system-settings/email-pull",
    { paused },
  );
  return data;
}

export async function setExtractionPaused(paused: boolean): Promise<SystemSettings> {
  const { data } = await apiClient.post<SystemSettings>("/system-settings/extraction", { paused });
  return data;
}

/** Takes effect on the very next job, no restart. Refused (400, message in
 *  err.response.data.detail) for anything other than the two known engine values. */
export async function setExtractionEngine(
  engine: SystemSettings["extraction_engine"],
): Promise<{ extraction_engine: SystemSettings["extraction_engine"]; valid_extraction_engines: string[] }> {
  const { data } = await apiClient.post<{
    extraction_engine: SystemSettings["extraction_engine"];
    valid_extraction_engines: string[];
  }>("/system-settings/extraction-engine", { engine });
  return data;
}

export interface Mailbox {
  user_id: string;
  full_name: string;
  tenant_id: string | null;
  tenant_name: string | null;
  mail_provider: string | null;
  mail_email: string;
  is_active: boolean;
  /** Per-mailbox switch - independent of the whole-system email_pull_paused flag above.
   *  Stopping one operator's mailbox never touches anyone else's. */
  mail_paused: boolean;
}

/** Every operator mailbox connected anywhere in the system (Gmail, Zoho, ...), across every
 *  tenant - this screen is Super Admin/system-wide, not scoped to one tenant. The shared
 *  inbox (configured in .env) has no per-row identity and is not included here. */
export async function listMailboxes(): Promise<Mailbox[]> {
  const { data } = await apiClient.get<Mailbox[]>("/system-settings/mailboxes");
  return data;
}

export async function setMailboxPaused(
  userId: string,
  paused: boolean,
): Promise<{ user_id: string; mail_paused: boolean }> {
  const { data } = await apiClient.post<{ user_id: string; mail_paused: boolean }>(
    `/system-settings/mailboxes/${userId}/pause`,
    { paused },
  );
  return data;
}

/** Verified live against OpenAI before being saved - rejects with a 400 (message in
 *  err.response.data.detail) if the key itself is invalid, so nothing gets saved on a typo.
 *  Applied immediately: the very next AI call anywhere in the app uses it, no restart. */
export async function setOpenAIApiKey(apiKey: string): Promise<{ openai_api_key_set: boolean }> {
  const { data } = await apiClient.post<{ openai_api_key_set: boolean }>(
    "/system-settings/openai-key",
    { api_key: apiKey },
  );
  return data;
}

/** Refused (400, message in err.response.data.detail) rather than clamped if it is above
 *  what this server can sustain - see max_email_poll_workers on the settings response. */
export async function setEmailPollWorkers(count: number): Promise<{ email_poll_workers: number }> {
  const { data } = await apiClient.post<{ email_poll_workers: number }>(
    "/system-settings/workers",
    { count },
  );
  return data;
}

/** Takes effect on the next ERP submission, no restart - the shared pool resizes itself. */
export async function setErpScriptWorkers(count: number): Promise<{ erp_script_workers: number }> {
  const { data } = await apiClient.post<{ erp_script_workers: number }>(
    "/system-settings/erp-workers",
    { count },
  );
  return data;
}

/** Auto on: every queued ERP run sizes the pool from this server's free memory, CPU cores and
 *  load. Off: the saved number again. Typing a number and saving also turns Auto off. */
export async function setErpScriptWorkersAuto(on: boolean): Promise<{ erp_script_workers_auto: boolean; erp_script_workers: number }> {
  const { data } = await apiClient.post<{ erp_script_workers_auto: boolean; erp_script_workers: number }>(
    "/system-settings/erp-workers/auto",
    { on },
  );
  return data;
}

/** What the ERP submission queue is doing right now.
 *
 *  `backend` is "redis" once REDIS_URL points at a reachable server, "memory" otherwise -
 *  and "memory" is not a fault, it is the original behaviour, just with a backlog that does
 *  not survive a restart. `waiting`/`running` are null there, because an in-process pool has
 *  no way to report them. */
export interface ErpQueueStatus {
  backend: "redis" | "memory";
  waiting: number | null;
  running: number | null;
  workers: number;
  max_workers: number;
}

/** Every queue and the servers working them - see app/core/queue_status.py. */
export interface QueueRow {
  name: "mail" | "mail_large" | "extract" | "erp";
  label: string;
  waiting: number;
  running: number;
  oldest_wait_seconds: number | null;
  stale: boolean;
}
export interface QueueServer {
  host: string;
  role: string;
  seen_seconds_ago: number;
  mail_workers: number;
  extract_workers: number;
  erp_workers: number;
  mail_queue_on: boolean;
  extract_queue_on: boolean;
  mail_polling: boolean;
  ocr_engine: string;
}
export interface QueuesStatus {
  redis: boolean;
  queues: QueueRow[];
  servers: QueueServer[];
  warnings: string[];
  stale_after_seconds?: number;
}

export async function getQueuesStatus(): Promise<QueuesStatus> {
  const { data } = await apiClient.get<QueuesStatus>("/system-settings/queues");
  return data;
}

export async function getErpQueueStatus(): Promise<ErpQueueStatus> {
  const { data } = await apiClient.get<ErpQueueStatus>("/system-settings/erp-queue");
  return data;
}

export interface OpenAIPoolKey {
  id: string;
  label: string;
  is_active: boolean;
  sort_order: number;
}

/** Every pooled key, by label only - never the key itself. Each should normally come from a
 *  SEPARATE OpenAI Project (OpenAI meters rate limits per project, so keys from the same
 *  project share one TPM/RPM budget and spreading calls across them would not help at all -
 *  only keys from different projects each bring their own separate budget). The backend
 *  round-robins across active keys and skips one temporarily if it hits a blocking error -
 *  see app/core/openai_pool.py. With no keys here, every call falls back to the single key
 *  above, exactly as before this existed. */
export async function listOpenAIKeyPool(): Promise<OpenAIPoolKey[]> {
  const { data } = await apiClient.get<OpenAIPoolKey[]>("/system-settings/openai-key-pool");
  return data;
}

/** Verified live against OpenAI before being saved, same as the single key - rejects with a
 *  400 (message in err.response.data.detail) if OpenAI itself rejects it. */
export async function addOpenAIKeyPoolKey(label: string, apiKey: string): Promise<OpenAIPoolKey> {
  const { data } = await apiClient.post<OpenAIPoolKey>("/system-settings/openai-key-pool", {
    label,
    api_key: apiKey,
  });
  return data;
}

/** Takes a key out of rotation (hit its billing limit, being retired) without losing its
 *  label the way deleting it would - pass true to bring it back. */
export async function setOpenAIKeyPoolKeyActive(id: string, isActive: boolean): Promise<OpenAIPoolKey> {
  const { data } = await apiClient.patch<OpenAIPoolKey>(`/system-settings/openai-key-pool/${id}`, {
    is_active: isActive,
  });
  return data;
}

export async function deleteOpenAIKeyPoolKey(id: string): Promise<void> {
  await apiClient.delete(`/system-settings/openai-key-pool/${id}`);
}

export interface SpendAnalyticsDay {
  date: string;
  jobs: number;
  documents: number;
  pages: number;
  characters: number;
  estimated_tokens: number;
  zero_result_jobs: number;
}

export interface SpendAnalyticsTotals {
  jobs: number;
  documents: number;
  pages: number;
  characters: number;
  estimated_tokens: number;
  zero_result_jobs: number;
  /** Every page billed in the range (billing ledger), re-runs included - what the invoice counts. */
  billed_pages: number;
  billed_rerun_pages: number;
}

export interface SpendAnalytics {
  start: string;
  end: string;
  totals: SpendAnalyticsTotals;
  days: SpendAnalyticsDay[];
}

/** Platform-wide (every tenant) jobs/documents/pages, and an ESTIMATED token count derived
 *  from the actual OCR text volume this system read (~4 characters/token) — not the real
 *  OpenAI bill, which this app never records anywhere. start/end are inclusive YYYY-MM-DD
 *  dates; omit both for the last 30 days ending today. */
export async function getSpendAnalytics(start?: string, end?: string): Promise<SpendAnalytics> {
  const { data } = await apiClient.get<SpendAnalytics>("/system-settings/spend-analytics", {
    params: { ...(start ? { start } : {}), ...(end ? { end } : {}) },
  });
  return data;
}

/** OpenAI's own "Admin API key" (Organization > Admin keys on platform.openai.com) - a
 *  SEPARATE credential from the regular API key above. That regular key is used to MAKE
 *  calls and has no permission to read what those calls cost; this one is the only key type
 *  OpenAI allows to read organization-level cost/usage data. Verified live before saving. */
export async function setOpenAIAdminKey(apiKey: string): Promise<{ openai_admin_key_set: boolean }> {
  const { data } = await apiClient.post<{ openai_admin_key_set: boolean }>(
    "/system-settings/openai-admin-key",
    { api_key: apiKey },
  );
  return data;
}

export async function disconnectOpenAIAdminKey(): Promise<{ openai_admin_key_set: boolean }> {
  const { data } = await apiClient.delete<{ openai_admin_key_set: boolean }>(
    "/system-settings/openai-admin-key",
  );
  return data;
}

/** The Admin key of the TEST server's own OpenAI account: its cost is an expense of its own in Finance. */
export async function setOpenAISitAdminKey(apiKey: string): Promise<void> {
  await apiClient.post("/system-settings/openai-sit-admin-key", { api_key: apiKey });
}
export async function disconnectOpenAISitAdminKey(): Promise<void> {
  await apiClient.delete("/system-settings/openai-sit-admin-key");
}

export interface OpenAICostDay {
  date: string;
  usd: number;
  input_tokens: number;
  output_tokens: number;
}

export interface OpenAICosts {
  connected: boolean;
  start: string;
  end: string;
  total_usd: number;
  total_input_tokens: number;
  total_output_tokens: number;
  days: OpenAICostDay[];
}

/** The REAL dollar figure and real token counts, straight from OpenAI - not spend-analytics's
 *  character-based estimate. connected=false (never a thrown error) when no Admin key has
 *  been saved yet. */
export async function getOpenAICosts(start?: string, end?: string): Promise<OpenAICosts> {
  const { data } = await apiClient.get<OpenAICosts>("/system-settings/openai-costs", {
    params: { ...(start ? { start } : {}), ...(end ? { end } : {}) },
  });
  return data;
}

/** Manually entered - OpenAI has no API (not even the Admin key) that returns account
 *  balance or its expiry, so a Super Admin types it in after checking platform.openai.com.
 *  Pass balanceUsd=null to clear it back to "not set". */
/** The manually entered OpenAI balance alone - readable by Super Admin and Finance (AI Cost > Overview). */
export async function getOpenAIBalance(): Promise<{ openai_balance_usd: number | null; openai_balance_expiry: string | null }> {
  const { data } = await apiClient.get<{ openai_balance_usd: number | null; openai_balance_expiry: string | null }>(
    "/system-settings/openai-balance");
  return data;
}

export async function setOpenAIBalance(
  balanceUsd: number | null,
  expiryDate: string | null,
): Promise<{ openai_balance_usd: number | null; openai_balance_expiry: string | null }> {
  const { data } = await apiClient.post<{ openai_balance_usd: number | null; openai_balance_expiry: string | null }>(
    "/system-settings/openai-balance",
    { balance_usd: balanceUsd, expiry_date: expiryDate },
  );
  return data;
}

export interface UsdInrRate {
  rate: number;
  as_of: string;
}

/** Live 1 USD -> INR rate (European Central Bank's own daily reference rate, via Frankfurter -
 *  see app/core/currency.py). Used to show the real OpenAI spend and the manually-entered
 *  balance in INR alongside USD. */
export async function getUsdInrRate(): Promise<UsdInrRate> {
  const { data } = await apiClient.get<UsdInrRate>("/system-settings/usd-inr-rate");
  return data;
}

// ---- large-job lane + practice AI --------------------------------------------------------------

export interface LargeJobLaneStatus {
  updated_at?: string;
  current: { label: string; started_at: string } | null;
  waiting_emails: { label: string; queued_at: string }[];
  waiting_extractions: { job_id: string; reference: string; requested_at?: string }[];
}

export async function getLargeJobLaneStatus(): Promise<LargeJobLaneStatus> {
  const { data } = await apiClient.get<LargeJobLaneStatus>("/system-settings/large-job-lane");
  return data;
}

export async function setLargeJobSettings(body: {
  parallel_calls?: number;
  practice_ai_mode?: "off" | "record" | "replay";
}): Promise<{ large_job_parallel_calls: number; practice_ai_mode: "off" | "record" | "replay" }> {
  const { data } = await apiClient.post("/system-settings/large-job", body);
  return data;
}
