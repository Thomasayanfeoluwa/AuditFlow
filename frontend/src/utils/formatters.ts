function formatBytesShort(bytes: unknown): string {
  const n = Number(bytes);
  if (!Number.isFinite(n) || n <= 0) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

const EVENT_LABELS: Record<string, string> = {
  "document.uploaded": "Document Uploaded",
  "company.registered": "Workspace Created",
  "sandbox.created": "Temporary Workspace Started",
  "user.created": "Team Member Added",
  "user.updated": "Team Member Updated",
  "connector.updated": "Integration Updated",
  "connector.tested": "Integration Tested",
  "connector.success": "Integration Delivered",
  "connector.failed": "Integration Failed",
  "xero.connected": "Xero Connected",
  "chat.action_proposed": "Assistant Action Proposed",
  "chat.action_confirmed": "Assistant Action Confirmed",
  "chat.action_cancelled": "Assistant Action Cancelled",
  approve: "Approved",
  "decision.approve": "Approved",
  modify: "Modified",
  "decision.modify": "Modified",
  reject: "Rejected",
  "decision.reject": "Rejected",
  rule_override: "Rule Override",
};

export function formatEventLabel(eventType: string): string {
  return (
    EVENT_LABELS[eventType] ||
    eventType
      .replace(/[._]/g, " ")
      .replace(/\b\w/g, (c) => c.toUpperCase())
  );
}

export function formatAuditSummary(
  eventType: string,
  payload: Record<string, unknown> | null | undefined
): string {
  const p = payload || {};

  if (eventType === "document.uploaded") {
    const name = String(p.filename || "document");
    const ftype = p.file_type ? String(p.file_type).toUpperCase() : "";
    const size = formatBytesShort(p.size_bytes);
    const meta = [ftype, size].filter(Boolean).join(" · ");
    return meta ? `Uploaded ${name} (${meta})` : `Uploaded ${name}`;
  }

  if (
    eventType === "approve" ||
    eventType === "modify" ||
    eventType === "reject" ||
    eventType.startsWith("decision.")
  ) {
    const parts: string[] = [];
    if (p.reason) parts.push(`Reason: ${String(p.reason)}`);
    if (p.instruction) parts.push(`Instruction: "${String(p.instruction)}"`);
    if (p.edits && typeof p.edits === "object") {
      const keys = Object.keys(p.edits as Record<string, unknown>);
      if (keys.length > 0) parts.push(`Edited: ${keys.join(", ")}`);
    }
    return parts.length > 0 ? parts.join(" • ") : "Decision recorded";
  }

  if (eventType === "rule_override") {
    const rule = p.rule_id ? String(p.rule_id) : "Rule";
    const fld = p.field ? ` (${String(p.field)})` : "";
    const reason = p.reason ? ` — ${String(p.reason)}` : "";
    return `Overrode ${rule}${fld}${reason}`;
  }

  if (eventType === "connector.success") {
    const name = String(p.connector || "integration");
    const ext = p.external_id ? ` (Ref: ${String(p.external_id)})` : "";
    return `Delivered to ${name}${ext}`;
  }

  if (eventType === "connector.failed") {
    const name = String(p.connector || "integration");
    const err = p.error ? ` — ${String(p.error)}` : "";
    return `Delivery to ${name} failed${err}`;
  }

  if (eventType === "connector.tested") {
    const name = String(p.connector || "integration");
    return p.ok === false
      ? `Test check failed for ${name}`
      : `Verified ${name} configuration`;
  }

  if (eventType === "connector.updated") {
    const name = String(p.connector || "integration");
    return p.enabled ? `Enabled ${name}` : `Disabled ${name}`;
  }

  if (eventType === "xero.connected") {
    const org = String(p.tenant_name || p.tenant_id || "Xero organization");
    return `Authorized ${org}`;
  }

  if (eventType === "user.created" || eventType === "user.updated") {
    const target = String(p.target_email || "user");
    const role = p.role ? ` (${String(p.role)})` : "";
    return `${target}${role}`;
  }

  // Clean plain fallback (no raw curly braces)
  const pairs = Object.entries(p)
    .filter(([, v]) => v !== null && v !== undefined && v !== "")
    .slice(0, 4)
    .map(([k, v]) => `${k.replace(/_/g, " ")}: ${typeof v === "object" ? "updated" : String(v)}`);
  return pairs.length > 0 ? pairs.join(" • ") : "Recorded";
}

const TOOL_TITLES: Record<string, string> = {
  search_document: "Document Text Search",
  get_vendor_history: "Supplier History Check",
  find_possible_duplicates: "Duplicate Bill Check",
  re_read_region: "Page Re-Read",
  check_xero_for_bill: "Xero Bill Lookup",
  ask_reviewer: "Reviewer Question",
};

export function formatToolStep(
  toolName: string,
  resultSummary?: string | null
): { title: string; summary: string } {
  const title =
    TOOL_TITLES[toolName] ||
    toolName.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

  if (!resultSummary) return { title, summary: "Completed" };

  try {
    const data = JSON.parse(resultSummary) as Record<string, unknown>;
    if (data.status === "not_available") {
      return {
        title,
        summary: String(data.note || "Not available for this document"),
      };
    }
    if (data.status === "error") {
      return { title, summary: String(data.error || "Check unavailable") };
    }

    if (toolName === "search_document") {
      const count = Number(data.match_count || 0);
      const matches = Array.isArray(data.matches) ? data.matches : [];
      const firstPage =
        matches.length > 0 && typeof matches[0] === "object" && matches[0] !== null
          ? (matches[0] as Record<string, unknown>).page_number
          : null;
      return {
        title,
        summary:
          count > 0
            ? `Found ${count} matching passage${count === 1 ? "" : "s"}${firstPage ? ` (page ${String(firstPage)})` : ""}`
            : "No matching passages found",
      };
    }

    if (toolName === "get_vendor_history") {
      const cnt = Number(data.invoice_count || 0);
      const vendor = String(data.vendor || "this supplier");
      return {
        title,
        summary: `Found ${cnt} past invoice${cnt === 1 ? "" : "s"} for ${vendor}`,
      };
    }

    if (toolName === "find_possible_duplicates") {
      const cnt = Number(data.match_count || 0);
      return {
        title,
        summary:
          cnt > 0
            ? `Found ${cnt} possible duplicate${cnt === 1 ? "" : "s"}`
            : "No matching duplicates found",
      };
    }

    if (toolName === "re_read_region") {
      const page = data.page_number ? `page ${String(data.page_number)}` : "document";
      return { title, summary: `Re-checked ${page}` };
    }

    if (toolName === "check_xero_for_bill") {
      const cnt = Number(data.match_count || 0);
      return {
        title,
        summary:
          cnt > 0
            ? `Found ${cnt} matching bill${cnt === 1 ? "" : "s"} in Xero`
            : "No matching bill found in Xero",
      };
    }

    if (toolName === "ask_reviewer") {
      return {
        title,
        summary: data.question ? String(data.question) : "Asked reviewer for clarification",
      };
    }
  } catch {
    // Result is already plain text
  }

  return { title, summary: resultSummary };
}