export const API_URL =
  (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") ||
  "http://localhost:8000";

const TOKEN_KEY = "ledgewise_session_token";
const USER_KEY = "ledgewise_session_user";

export type Role = "uploader" | "reviewer" | "admin";

export interface UsageInfo {
  company_name: string;
  usage_count: number;
  usage_limit: number | null;
  remaining: number | null;
  is_unrestricted: boolean;
}

export interface User {
  id: string;
  email: string;
  name: string;
  role: Role;
  company_id?: string | null;
  is_creator?: boolean;
  usage?: UsageInfo;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
  usage: UsageInfo;
}

export interface TeamUser {
  id: string;
  email: string;
  name: string;
  role: Role;
  is_active: boolean;
  is_creator: boolean;
  created_at: string;
}

export interface FlagItem {
  rule_id: string;
  field?: string | null;
  severity: "hard" | "soft";
  message: string;
  reader1_value?: string | null;
  reader2_value?: string | null;
  quote?: string | null;
  quote_verified?: boolean | null;
  extra?: Record<string, unknown>;
}

export interface LineItem {
  position?: number;
  description: string;
  quantity?: string | number | null;
  unit_price?: string | number | null;
  amount?: string | number | null;
}

export interface RecordSummary {
  id: string;
  document_id: string;
  filename: string;
  file_type: string;
  mime_type?: string | null;
  size_bytes: number;
  uploaded_by?: string | null;
  batch_id?: string | null;
  vendor?: string | null;
  invoice_number?: string | null;
  invoice_date?: string | null;
  currency?: string | null;
  subtotal?: string | null;
  tax?: string | null;
  total?: string | null;
  status: string;
  flags: FlagItem[];
  version: number;
  created_at: string;
  updated_at: string;
}

export interface EvidenceQuote {
  value?: string | null;
  quote?: string | null;
  page?: number | null;
}

export interface AgentStepItem {
  id: string;
  step_number: number;
  tool_name: string;
  arguments: Record<string, unknown>;
  result_summary?: string | null;
  duration_ms?: number | null;
  created_at: string;
}

export interface DecisionItem {
  id: string;
  action: "approve" | "reject" | "modify";
  edits?: Record<string, unknown> | null;
  instruction?: string | null;
  reason?: string | null;
  user_id: string;
  user_role: string;
  record_version: number;
  created_at: string;
}

export interface AuditItem {
  id: string;
  record_id?: string | null;
  event_type: string;
  actor: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface RecordDetail extends RecordSummary {
  reader1_model_id?: string | null;
  reader2_model_id?: string | null;
  line_items: LineItem[];
  reader1_values?: Record<string, unknown> | null;
  reader2_values?: Record<string, unknown> | null;
  reader2_quotes?: Record<string, EvidenceQuote> | null;
  investigation_summary?: string | null;
  investigator_actions: Array<Record<string, unknown>>;
  decision_rounds: number;
  agent_steps: AgentStepItem[];
  decisions: DecisionItem[];
  audit_events: AuditItem[];
}

export interface PendingStatus {
  is_pending: boolean;
  pending_type: "review" | "investigator_question" | null;
  record_version: number;
  packet?: Record<string, unknown>;
  question?: string;
}

export interface RunEventItem {
  id: string;
  record_id: string;
  step: string;
  status: string;
  model_id?: string | null;
  started_at: string;
  finished_at?: string | null;
  duration_ms?: number | null;
}

export interface PipelineOverview {
  total_records: number;
  by_status: Record<string, number>;
  steps: Array<{
    step: string;
    started: number;
    finished: number;
    failed: number;
    avg_duration_ms: number | null;
  }>;
}

export interface PipelineOverview {
  total_records: number;
  by_status: Record<string, number>;
  steps: Array<{
    step: string;
    started: number;
    finished: number;
    failed: number;
    avg_duration_ms: number | null;
  }>;
}

export interface SystemMetrics {
  observability: {
    langfuse_enabled: boolean;
    langfuse_host: string;
    input_masking_enabled: boolean;
    structured_logging: boolean;
    environment: string;
    app_version: string;
  };
  quality: {
    total_records: number;
    by_status: Record<string, number>;
    flagged_records: number;
    second_reader_flagged: number;
    second_reader_catch_rate: number | null;
    extra_reviews_from_second_reader: number;
    duplicate_blocks: number;
    flags_by_rule: Record<string, number>;
    human_correction_rate: number | null;
    corrections_by_field: Record<string, number>;
    flag_precision: number | null;
    silent_error_rate: number | null;
    safety_catch_rate: number | null;
    routing_accuracy: number | null;
  };
  operations: {
    auto_approved_count: number;
    approved_count: number;
    rejected_count: number;
    pending_review_count: number;
    auto_approve_rate: number | null;
    review_rate: number | null;
    time_to_approval_median_sec: number | null;
    time_to_approval_p95_sec: number | null;
    stage_latency: Record<
      string,
      {
        count: number;
        started: number;
        finished: number;
        failed: number;
        avg_ms: number | null;
        median_ms: number | null;
        p95_ms: number | null;
      }
    >;
    total_cost_usd: number;
    avg_cost_per_doc_usd: number;
    investigator: {
      investigated_records: number;
      total_tool_calls: number;
      avg_tool_calls_per_doc: number;
      questions_asked: number;
      questions_per_investigated_doc: number;
      total_cost_usd: number;
      avg_cost_per_doc_usd: number;
    };
  };
  decisions: {
    total_decisions: number;
    reviewed_records: number;
    mix: Record<string, number>;
    avg_modify_rounds: number;
  };
  connectors: {
    total_attempts: number;
    success_count: number;
    failed_count: number;
    success_rate: number | null;
    by_connector: Record<
      string,
      { total: number; success: number; failed: number }
    >;
    xero_total_match_rate: number | null;
  };
  chat: {
    threads_count: number;
    messages_count: number;
    feedback_up: number;
    feedback_down: number;
    thumbs_up_rate: number | null;
  };
  exports: {
    total_exports: number;
    completed_exports: number;
    failed_exports: number;
    success_rate: number | null;
  };
  exam: {
    file: string;
    generated_at: string | null;
    mode: string | null;
    split: string | null;
    doc_count: number;
    silent_error_rate: number | null;
    safety_catch_rate: number | null;
    routing_accuracy: number | null;
    all_fields_accuracy: number | null;
    false_alarm_rate: number | null;
    field_accuracy: Record<string, number>;
  } | null;
  aux_evals: {
    retrieval: Record<string, unknown> | null;
    chat: Record<string, unknown> | null;
    investigator: Record<string, unknown> | null;
  };
}

export interface BatchSummary {
  id: string;
  uploaded_by: string;
  file_count: number;
  status: string;
  created_at: string;
}

export interface BatchDetail extends BatchSummary {
  counts: Record<string, number>;
  items: Array<{
    record_id: string;
    filename: string;
    file_type: string;
    size_bytes: number;
    status: string;
    vendor?: string | null;
    total?: string | null;
    currency?: string | null;
  }>;
}

export type ConnectorType =
  | "slack"
  | "sheets"
  | "excel"
  | "word"
  | "xero"
  | "quickbooks"
  | "dropbox"
  | "gmail"
  | "notion"
  | "outlook"
  | "onedrive"
  | "zoho_books"
  | "google_drive"
  | "box"
  | "freshbooks"
  | "teams"
  | "airtable"
  | "zoho_mail";

export interface ConnectorInfo {
  connector_type: ConnectorType;
  enabled: boolean;
  configured: boolean;
  config: Record<string, unknown>;
  updated_at: string | null;
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

function apiNetworkError(path: string, cause: unknown): Error {
  if (cause instanceof Error && cause.name === "AbortError") {
    return cause;
  }

  const requestUrl = `${API_URL}${path}`;
  let endpoint = requestUrl;
  try {
    const url = new URL(requestUrl);
    endpoint = `${url.origin}${url.pathname}`;
  } catch {
    endpoint = `${API_URL}${path.split("?")[0]}`;
  }

  const frontendOrigin =
    typeof window === "undefined"
      ? "unknown frontend origin"
      : window.location.origin;
  const browserDetail =
    cause instanceof Error && cause.message
      ? ` Browser detail: ${cause.message}`
      : "";

  return new ApiError(
    `No response from API endpoint ${endpoint} (frontend: ${frontendOrigin}). Verify VITE_API_URL, backend reachability, and CORS_ORIGINS.${browserDetail}`,
    0
  );
}

export function getStoredToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function getStoredUser(): User | null {
  const raw = sessionStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as User;
  } catch {
    return null;
  }
}

export function saveSession(token: string, user: User): void {
  sessionStorage.setItem(TOKEN_KEY, token);
  sessionStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearSession(): void {
  sessionStorage.removeItem(TOKEN_KEY);
  sessionStorage.removeItem(USER_KEY);
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(init.headers || {});
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const requestUrl = `${API_URL}${path}`;
  let resp: Response;
  try {
    resp = await fetch(requestUrl, { ...init, headers });
  } catch (error) {
    throw apiNetworkError(path, error);
  }

  if (resp.status === 401) {
    clearSession();
    throw new ApiError("Invalid credentials or session expired.", 401);
  }

  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const data = (await resp.json()) as { detail?: string };
      if (data.detail) detail = data.detail;
    } catch {
      // Ignore parse error on non-JSON body
    }
    throw new ApiError(detail, resp.status);
  }

  return (await resp.json()) as T;
}

export async function signIn(email: string, password: string): Promise<User> {
  const data = await request<AuthResponse>("/signin", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
  const mergedUser: User = { ...data.user, usage: data.usage };
  saveSession(data.access_token, mergedUser);
  return mergedUser;
}

export async function signUp(payload: {
  company_name: string;
  name: string;
  email: string;
  password: string;
}): Promise<User> {
  const data = await request<AuthResponse>("/signup", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  const mergedUser: User = { ...data.user, usage: data.usage };
  saveSession(data.access_token, mergedUser);
  return mergedUser;
}

export async function startSandbox(): Promise<User> {
  const data = await request<AuthResponse>("/sandbox", {
    method: "POST",
  });
  const mergedUser: User = { ...data.user, usage: data.usage };
  saveSession(data.access_token, mergedUser);
  return mergedUser;
}

export async function fetchMe(): Promise<User> {
  const user = await request<User>("/me");
  const token = getStoredToken();
  if (token) saveSession(token, user);
  return user;
}

export async function fetchUsers(): Promise<TeamUser[]> {
  return request<TeamUser[]>("/users");
}

export async function createTeamUser(payload: {
  name: string;
  email: string;
  password: string;
  role: Role;
}): Promise<TeamUser> {
  return request<TeamUser>("/users", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateTeamUser(
  userId: string,
  payload: { role?: Role; is_active?: boolean }
): Promise<TeamUser> {
  return request<TeamUser>(`/users/${userId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function fetchConnectors(): Promise<ConnectorInfo[]> {
  return request<ConnectorInfo[]>("/connectors");
}

export async function updateConnector(
  connectorType: string,
  payload: { enabled: boolean; config: Record<string, unknown> }
): Promise<ConnectorInfo> {
  return request<ConnectorInfo>(`/connectors/${connectorType}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export interface ConnectorLogItem {
  id: string;
  record_id?: string | null;
  connector_name: string;
  status: string;
  attempt: number;
  response_payload?: Record<string, unknown> | null;
  error_message?: string | null;
  created_at: string;
}

export interface ConnectorActionResult {
  ok: boolean;
  status: string;
  connector_name?: string;
  external_id?: string | null;
  detail?: Record<string, unknown>;
  error_message?: string | null;
}

export async function testConnector(
  connectorType: string,
  live = true
): Promise<{ ok: boolean; message: string }> {
  const qs = live ? "?live=true" : "";
  return request<{ ok: boolean; message: string }>(
    `/connectors/${connectorType}/test${qs}`,
    { method: "POST" }
  );
}

export async function fetchConnectorLogs(params?: {
  connector_name?: string;
  status_filter?: string;
  limit?: number;
}): Promise<{ total: number; items: ConnectorLogItem[] }> {
  const qs = new URLSearchParams();
  if (params?.connector_name) qs.set("connector_name", params.connector_name);
  if (params?.status_filter) qs.set("status_filter", params.status_filter);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  const query = qs.toString() ? `?${qs.toString()}` : "";
  return request<{ total: number; items: ConnectorLogItem[] }>(
    `/connectors/log${query}`
  );
}

export async function retryConnectorLogEntry(
  logId: string
): Promise<ConnectorActionResult> {
  return request<ConnectorActionResult>(`/connectors/log/${logId}/retry`, {
    method: "POST",
  });
}

export async function startXeroOAuth(): Promise<{
  authorize_url: string;
  redirect_uri: string;
}> {
  return request<{ authorize_url: string; redirect_uri: string }>(
    "/connect/xero"
  );
}

export async function pushRecordToXero(
  recordId: string
): Promise<ConnectorActionResult> {
  return request<ConnectorActionResult>(`/records/${recordId}/push/xero`, {
    method: "POST",
  });
}

export async function pushRecordToNotion(
  recordId: string
): Promise<ConnectorActionResult> {
  return request<ConnectorActionResult>(`/records/${recordId}/push/notion`, {
    method: "POST",
  });
}

export async function pushRecordToAirtable(
  recordId: string
): Promise<ConnectorActionResult> {
  return request<ConnectorActionResult>(`/records/${recordId}/push/airtable`, {
    method: "POST",
  });
}

export async function pushRecordToZohoBooks(
  recordId: string
): Promise<ConnectorActionResult> {
  return request<ConnectorActionResult>(`/records/${recordId}/push/zoho_books`, {
    method: "POST",
  });
}

export async function pushRecordToFreshBooks(
  recordId: string
): Promise<ConnectorActionResult> {
  return request<ConnectorActionResult>(`/records/${recordId}/push/freshbooks`, {
    method: "POST",
  });
}

export type OAuthConnectorProvider =
  | "slack"
  | "sheets"
  | "xero"
  | "quickbooks"
  | "dropbox"
  | "gmail"
  | "notion"
  | "outlook"
  | "onedrive"
  | "zoho_books"
  | "google_drive"
  | "box"
  | "freshbooks"
  | "teams"
  | "airtable"
  | "zoho_mail";

export interface ConnectorOptionChoice {
  value: string;
  label: string;
}

export interface ConnectorOptionField {
  key: string;
  label: string;
  required: boolean;
  options: ConnectorOptionChoice[];
  blocker?: string | null;
  hint?: string | null;
  selected?: string | null;
}

export interface ConnectorOptionsResponse {
  ok: boolean;
  provider: string;
  blocker?: string | null;
  fields: ConnectorOptionField[];
}

export async function fetchComposioStatus(): Promise<{
  configured: boolean;
  providers: Record<string, boolean>;
}> {
  return request<{ configured: boolean; providers: Record<string, boolean> }>(
    "/connectors/composio/status"
  );
}

export async function fetchConnectorOptions(
  provider: OAuthConnectorProvider,
  params?: Record<string, string | undefined>,
  refresh = false
): Promise<ConnectorOptionsResponse> {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params || {})) {
    if (v && v.trim()) qs.set(k, v.trim());
  }
  if (refresh) qs.set("refresh", "true");
  const query = qs.toString() ? `?${qs.toString()}` : "";
  return request<ConnectorOptionsResponse>(
    `/connectors/${provider}/options${query}`
  );
}

export async function startConnectorOAuth(
  provider: OAuthConnectorProvider
): Promise<{ authorize_url: string; redirect_uri: string }> {
  return request<{ authorize_url: string; redirect_uri: string }>(
    `/connect/composio/${provider}`
  );
}

export async function disconnectConnector(
  connectorType: ConnectorType
): Promise<ConnectorInfo> {
  return request<ConnectorInfo>(`/connectors/${connectorType}`, {
    method: "DELETE",
  });
}

export interface ConnectorSyncResult {
  ok: boolean;
  queued_count?: number;
  skipped_count?: number;
  queued?: Array<{ record_id?: string; filename: string }>;
  skipped?: Array<{ filename: string; reason?: string }>;
  errors?: string[];
  message?: string;
}

export async function syncConnector(
  provider:
    | "dropbox"
    | "gmail"
    | "outlook"
    | "onedrive"
    | "google_drive"
    | "box"
    | "zoho_mail"
): Promise<ConnectorSyncResult> {
  return request<ConnectorSyncResult>(`/connectors/${provider}/sync`, {
    method: "POST",
  });
}

export async function pushRecordToQuickBooks(
  recordId: string
): Promise<ConnectorActionResult> {
  return request<ConnectorActionResult>(
    `/records/${recordId}/push/quickbooks`,
    { method: "POST" }
  );
}

export async function fetchRecords(params?: {
  status_filter?: string;
  search?: string;
  limit?: number;
  offset?: number;
}): Promise<{ items: RecordSummary[]; total: number }> {
  const qs = new URLSearchParams();
  if (params?.status_filter) qs.set("status_filter", params.status_filter);
  if (params?.search) qs.set("search", params.search);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const query = qs.toString() ? `?${qs.toString()}` : "";
  return request<{ items: RecordSummary[]; total: number }>(`/records${query}`);
}

export async function fetchRecordDetail(recordId: string): Promise<RecordDetail> {
  return request<RecordDetail>(`/records/${recordId}`);
}

export async function fetchRecordDocumentUrl(recordId: string): Promise<{
  url: string;
  mimeType: string;
  textContent?: string;
}> {
  const token = getStoredToken();
  const headers: Record<string, string> = {};
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const path = `/records/${recordId}/document`;
  let resp: Response;
  try {
    resp = await fetch(`${API_URL}${path}`, { headers });
  } catch (error) {
    throw apiNetworkError(path, error);
  }
  if (!resp.ok) {
    throw new ApiError("Could not load original document preview.", resp.status);
  }
  const mimeType = resp.headers.get("Content-Type") || "application/octet-stream";
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  let textContent: string | undefined;
  if (mimeType.startsWith("text/") || mimeType.includes("csv")) {
    textContent = await blob.text();
  }
  return { url, mimeType, textContent };
}

export async function fetchRecordPending(recordId: string): Promise<PendingStatus> {
  return request<PendingStatus>(`/records/${recordId}/pending`);
}

export async function fetchRecordEvents(recordId: string): Promise<RunEventItem[]> {
  return request<RunEventItem[]>(`/records/${recordId}/events`);
}

export function subscribeRecordEvents(
  recordId: string,
  onEvent: (ev: RunEventItem) => void,
  onDone: () => void,
  onError: (err: Error) => void
): () => void {
  const controller = new AbortController();
  const token = getStoredToken();
  const path = `/records/${recordId}/events?stream=true`;

  (async () => {
    try {
      let resp: Response;
      try {
        resp = await fetch(`${API_URL}${path}`, {
          headers: {
            Accept: "text/event-stream",
            ...(token ? { Authorization: `Bearer ${token}` } : {}),
          },
          signal: controller.signal,
        });
      } catch (error) {
        throw apiNetworkError(path, error);
      }
      if (!resp.ok || !resp.body) {
        throw new ApiError("Could not connect to live event stream.", resp.status);
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const parts = buffer.split("\n\n");
        buffer = parts.pop() || "";

        for (const chunk of parts) {
          if (chunk.startsWith(":")) continue;
          if (chunk.includes("event: done")) {
            onDone();
            return;
          }
          const dataLine = chunk
            .split("\n")
            .find((l) => l.startsWith("data: "));
          if (dataLine) {
            const parsed = JSON.parse(dataLine.slice(6)) as RunEventItem;
            onEvent(parsed);
          }
        }
      }
      onDone();
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        onError(err as Error);
      }
    }
  })();

  return () => controller.abort();
}

export async function fetchPipelineOverview(): Promise<PipelineOverview> {
  return request<PipelineOverview>("/pipeline/overview");
}

export async function fetchMetrics(): Promise<SystemMetrics> {
  return request<SystemMetrics>("/metrics");
}

export async function fetchAuditEvents(params?: {
  record_id?: string;
  actor?: string;
  event_type?: string;
  limit?: number;
  offset?: number;
}): Promise<{ total: number; items: AuditItem[] }> {
  const qs = new URLSearchParams();
  if (params?.record_id) qs.set("record_id", params.record_id);
  if (params?.actor) qs.set("actor", params.actor);
  if (params?.event_type) qs.set("event_type", params.event_type);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const query = qs.toString() ? `?${qs.toString()}` : "";
  return request<{ total: number; items: AuditItem[] }>(`/audit${query}`);
}

export async function uploadSingleFile(file: File): Promise<{ record_id: string }> {
  const form = new FormData();
  form.append("file", file);
  return request<{ record_id: string }>("/ingest", {
    method: "POST",
    body: form,
  });
}

export async function uploadBatch(files: File[]): Promise<{
  batch_id: string;
  file_count: number;
  accepted_count: number;
  rejected_count: number;
  accepted: Array<{ record_id: string; filename: string }>;
  rejected: Array<{ filename: string; reason: string }>;
  status: string;
}> {
  const form = new FormData();
  for (const f of files) {
    form.append("files", f);
  }
  return request("/batches", {
    method: "POST",
    body: form,
  });
}

export async function fetchBatches(): Promise<BatchSummary[]> {
  return request<BatchSummary[]>("/batches");
}

export async function fetchBatchDetail(batchId: string): Promise<BatchDetail> {
  return request<BatchDetail>(`/batches/${batchId}`);
}

export async function submitDecision(
  recordId: string,
  payload: {
    action: "approve" | "reject" | "modify";
    record_version: number;
    decision_key?: string;
    reason?: string;
    edits?: Record<string, unknown>;
    instruction?: string;
    instruction_mode?: "note" | "research";
  }
): Promise<{ status: string; action: string }> {
  return request(`/records/${recordId}/decision`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function submitInvestigatorAnswer(
  recordId: string,
  answer: string
): Promise<{ status: string; record_id: string }> {
  return request(`/records/${recordId}/investigator-answer`, {
    method: "POST",
    body: JSON.stringify({ answer }),
  });
}

// ---------------------------------------------------------------------------
// Chat Assistant API
// ---------------------------------------------------------------------------

export interface ChatCitation {
  label: string;
  recordId?: string;
  documentId?: string;
  filename?: string;
  page_number?: number;
}

export interface ChatProposedAction {
  id: string;
  action_type?: string;
  title: string;
  description: string;
  targetRecord?: string;
  arguments?: Record<string, unknown>;
  status: "pending" | "confirmed" | "cancelled" | "expired";
  expires_at?: string;
  confirmed_at?: string | null;
}

export interface ChatMessageDto {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: ChatCitation[];
  tool_calls?: Array<Record<string, unknown>>;
  proposed_action?: ChatProposedAction | null;
  feedback?: "up" | "down" | null;
  created_at?: string;
}

export interface ChatThreadSummary {
  id: string;
  title: string;
  record_id?: string | null;
  created_at: string;
  updated_at: string;
}

export interface ChatThreadDetail extends ChatThreadSummary {
  messages: ChatMessageDto[];
  pending_actions: ChatProposedAction[];
}

export interface ChatDonePayload {
  thread_id: string;
  user_message_id: string;
  assistant_message_id: string;
  content: string;
  citations: ChatCitation[];
  proposed_actions: ChatProposedAction[];
  tool_calls: Array<Record<string, unknown>>;
}

export async function createChatThread(payload?: {
  title?: string;
  record_id?: string | null;
}): Promise<ChatThreadSummary> {
  return request<ChatThreadSummary>("/chat/threads", {
    method: "POST",
    body: JSON.stringify(payload || {}),
  });
}

export async function fetchChatThreads(): Promise<ChatThreadSummary[]> {
  return request<ChatThreadSummary[]>("/chat/threads");
}

export async function fetchChatThread(
  threadId: string
): Promise<ChatThreadDetail> {
  return request<ChatThreadDetail>(`/chat/threads/${threadId}`);
}

export function streamChatMessage(
  threadId: string,
  payload: { message: string; file?: File | null },
  callbacks: {
    onStatus?: (message: string) => void;
    onCitation?: (citation: ChatCitation) => void;
    onAction?: (action: ChatProposedAction) => void;
    onDelta?: (text: string) => void;
    onDone?: (done: ChatDonePayload) => void;
    onError?: (err: Error) => void;
  }
): () => void {
  const controller = new AbortController();
  const token = getStoredToken();

  (async () => {
    try {
      const headers = new Headers();
      if (token) headers.set("Authorization", `Bearer ${token}`);
      headers.set("Accept", "text/event-stream");

      let body: BodyInit;
      if (payload.file) {
        const form = new FormData();
        form.append("message", payload.message);
        form.append("stream", "true");
        form.append("file", payload.file);
        body = form;
      } else {
        headers.set("Content-Type", "application/json");
        body = JSON.stringify({ message: payload.message, stream: true });
      }

      const path = `/chat/threads/${threadId}/messages`;
      let resp: Response;
      try {
        resp = await fetch(`${API_URL}${path}`, {
          method: "POST",
          headers,
          body,
          signal: controller.signal,
        });
      } catch (error) {
        throw apiNetworkError(path, error);
      }

      if (resp.status === 401) {
        clearSession();
        throw new ApiError("Session expired. Please sign in again.", 401);
      }

      if (!resp.ok || !resp.body) {
        let detail = `Chat request failed (${resp.status})`;
        try {
          const errData = (await resp.json()) as { detail?: string };
          if (errData.detail) detail = errData.detail;
        } catch {
          // ignore non-JSON error
        }
        throw new ApiError(detail, resp.status);
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split("\n\n");
        buffer = frames.pop() || "";

        for (const frame of frames) {
          if (!frame.trim() || frame.startsWith(":")) continue;

          let eventType = "message";
          const dataLines: string[] = [];
          for (const line of frame.split("\n")) {
            if (line.startsWith("event: ")) {
              eventType = line.slice(7).trim();
            } else if (line.startsWith("data: ")) {
              dataLines.push(line.slice(6));
            }
          }
          if (dataLines.length === 0) continue;

          const parsed = JSON.parse(dataLines.join("\n")) as Record<
            string,
            unknown
          >;

          if (eventType === "status" || eventType === "tool_start") {
            callbacks.onStatus?.(String(parsed.message || "Working..."));
          } else if (eventType === "citation" && parsed.citation) {
            callbacks.onCitation?.(parsed.citation as ChatCitation);
          } else if (eventType === "action" && parsed.action) {
            callbacks.onAction?.(parsed.action as ChatProposedAction);
          } else if (eventType === "delta" && typeof parsed.text === "string") {
            callbacks.onDelta?.(parsed.text);
          } else if (eventType === "done") {
            callbacks.onDone?.(parsed as unknown as ChatDonePayload);
          } else if (eventType === "error") {
            throw new ApiError(
              String(parsed.detail || "Chat error"),
              Number(parsed.status_code || 500)
            );
          }
        }
      }
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        callbacks.onError?.(err as Error);
      }
    }
  })();

  return () => controller.abort();
}

export async function confirmChatAction(actionId: string): Promise<{
  status: string;
  action: ChatProposedAction;
  record_id?: string;
  record_status?: string;
}> {
  return request(`/chat/actions/${actionId}/confirm`, { method: "POST" });
}

export async function cancelChatAction(actionId: string): Promise<{
  status: string;
  action: ChatProposedAction;
}> {
  return request(`/chat/actions/${actionId}/cancel`, { method: "POST" });
}

export async function submitChatFeedback(
  messageId: string,
  vote: "up" | "down"
): Promise<{ message_id: string; feedback: string; langfuse_sent: boolean }> {
  return request(`/chat/messages/${messageId}/feedback`, {
    method: "POST",
    body: JSON.stringify({ vote }),
  });
}

// ---------------------------------------------------------------------------
// Creator-Only Platform Overview (metadata & aggregate counts only)
// ---------------------------------------------------------------------------

export interface CreatorWorkspaceUser {
  id: string;
  name: string;
  email: string;
  role: Role;
  is_active: boolean;
  is_creator: boolean;
  created_at: string;
}

export interface CreatorWorkspaceSummary {
  id: string;
  name: string;
  workspace_type: "creator" | "sandbox" | "registered";
  usage_count: number;
  usage_limit: number | null;
  remaining: number | null;
  user_count: number;
  record_count: number;
  chat_thread_count: number;
  chat_message_count: number;
  created_at: string;
  users: CreatorWorkspaceUser[];
}

export interface CreatorOverviewResponse {
  summary: {
    total_workspaces: number;
    registered_companies: number;
    sandbox_workspaces: number;
    total_users: number;
    total_uploads_used: number;
    total_records_count: number;
    total_chat_messages: number;
  };
  workspaces: CreatorWorkspaceSummary[];
}

export async function fetchCreatorOverview(): Promise<CreatorOverviewResponse> {
  return request<CreatorOverviewResponse>("/creator/overview");
}

// ---------------------------------------------------------------------------
// Analytics & Charts (/plots)
// ---------------------------------------------------------------------------

export interface ChartCatalogItem {
  key: string;
  name: string;
  group: string;
  chart_type: string;
  description: string;
  min_data_desc: string;
  is_currency_specific: boolean;
}

export interface GeneratedChartItem {
  chart_key: string;
  name: string;
  group: string;
  title: string;
  currency: string | null;
  file_path: string;
  filename: string;
  base64_image: string;
  record_count: number;
  created_at: string;
}

export interface SkippedChartItem {
  chart_key: string;
  currency: string;
  reason: string;
}

export interface GeneratePlotsResponse {
  ok: boolean;
  total_generated: number;
  total_skipped: number;
  generated: GeneratedChartItem[];
  skipped: SkippedChartItem[];
  currencies_detected: string[];
}

export async function fetchPlotCatalog(): Promise<ChartCatalogItem[]> {
  return request<ChartCatalogItem[]>("/plots/catalog");
}

export async function generatePlots(): Promise<GeneratePlotsResponse> {
  return request<GeneratePlotsResponse>("/plots", { method: "POST" });
}

export interface ExportHistoryItem {
  id: string;
  user_id: string;
  export_type: string;
  record_count: number | null;
  status: string;
  download_url: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface BackgroundExportJobResponse {
  export_id: string;
  export_type: string;
  status: string;
  download_url: string;
  expires_at: string;
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

async function downloadAuthenticatedFile(
  path: string,
  fallbackFilename: string
): Promise<{ blob: Blob; filename: string }> {
  const token = getStoredToken();
  const headers: Record<string, string> = {};
  if (token) headers["Authorization"] = `Bearer ${token}`;

  let resp: Response;
  try {
    resp = await fetch(`${API_URL}${path}`, { headers });
  } catch (error) {
    throw apiNetworkError(path, error);
  }
  if (!resp.ok) {
    let detail = `Download failed (${resp.status})`;
    try {
      const errData = (await resp.json()) as { detail?: string };
      if (errData.detail) detail = errData.detail;
    } catch {
      // ignore non-JSON errors
    }
    throw new ApiError(detail, resp.status);
  }
  const cd = resp.headers.get("Content-Disposition") || "";
  const match = cd.match(/filename="?([^"]+)"?/i);
  const filename = match ? match[1] : fallbackFilename;
  const blob = await resp.blob();
  return { blob, filename };
}

function buildExportQuery(params?: {
  status_filter?: string;
  vendor?: string;
  currency?: string;
  search?: string;
}): string {
  const qs = new URLSearchParams();
  if (params?.status_filter) qs.set("status_filter", params.status_filter);
  if (params?.vendor) qs.set("vendor", params.vendor);
  if (params?.currency) qs.set("currency", params.currency);
  if (params?.search) qs.set("search", params.search);
  const str = qs.toString();
  return str ? `?${str}` : "";
}

export async function downloadRecordPdf(
  recordId: string
): Promise<{ blob: Blob; filename: string }> {
  return downloadAuthenticatedFile(
    `/records/${recordId}/export.pdf`,
    `evidence_${recordId.slice(0, 8)}.pdf`
  );
}

export async function downloadRecordsExcel(params?: {
  status_filter?: string;
  vendor?: string;
  currency?: string;
  search?: string;
}): Promise<{ blob: Blob; filename: string }> {
  return downloadAuthenticatedFile(
    `/records/export.xlsx${buildExportQuery(params)}`,
    "ledgewise_records.xlsx"
  );
}

export async function downloadRecordsCsv(params?: {
  status_filter?: string;
  vendor?: string;
  currency?: string;
  search?: string;
}): Promise<{ blob: Blob; filename: string }> {
  return downloadAuthenticatedFile(
    `/records/export.csv${buildExportQuery(params)}`,
    "ledgewise_records.csv"
  );
}

export async function downloadRecordsJson(params?: {
  status_filter?: string;
  vendor?: string;
  currency?: string;
  search?: string;
}): Promise<{ blob: Blob; filename: string }> {
  return downloadAuthenticatedFile(
    `/records/export.json${buildExportQuery(params)}`,
    "ledgewise_records.json"
  );
}

export async function downloadExecutiveReportPdf(
  statusFilter?: string
): Promise<{ blob: Blob; filename: string }> {
  const qs = statusFilter
    ? `?status_filter=${encodeURIComponent(statusFilter)}`
    : "";
  return downloadAuthenticatedFile(
    `/report.pdf${qs}`,
    "ledgewise_executive_report.pdf"
  );
}

export async function downloadBatchExport(
  batchId: string,
  format: "csv" | "xlsx" | "json"
): Promise<{ blob: Blob; filename: string }> {
  return downloadAuthenticatedFile(
    `/batches/${batchId}/export.${format}`,
    `batch_${batchId.slice(0, 8)}.${format}`
  );
}

export async function fetchExportsHistory(): Promise<ExportHistoryItem[]> {
  return request<ExportHistoryItem[]>("/exports");
}

export async function createBackgroundExport(payload: {
  export_type: "xlsx" | "csv" | "json" | "report_pdf";
  status_filter?: string;
  vendor?: string;
  currency?: string;
  search?: string;
}): Promise<BackgroundExportJobResponse> {
  return request<BackgroundExportJobResponse>("/exports", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function downloadFromSignedPath(
  relativeUrl: string,
  fallbackFilename: string
): Promise<{ blob: Blob; filename: string }> {
  return downloadAuthenticatedFile(relativeUrl, fallbackFilename);
}