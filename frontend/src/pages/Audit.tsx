import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, Search, ShieldAlert } from "lucide-react";
import { fetchAuditEvents } from "../api/client";
import { formatAuditSummary, formatEventLabel } from "../utils/formatters";

const EVENT_TYPES = [
  { value: "", label: "All events" },
  { value: "document.uploaded", label: "Document uploaded" },
  { value: "approve", label: "Approved" },
  { value: "modify", label: "Modified" },
  { value: "reject", label: "Rejected" },
  { value: "connector.success", label: "Integration delivered" },
  { value: "connector.failed", label: "Integration failed" },
  { value: "xero.connected", label: "Xero connected" },
];

export function Audit() {
  const [actor, setActor] = useState("");
  const [eventType, setEventType] = useState("");
  const [recordId, setRecordId] = useState("");
  const [offset, setOffset] = useState(0);
  const limit = 25;

  const auditQuery = useQuery({
    queryKey: ["audit-events", actor, eventType, recordId, offset],
    queryFn: () =>
      fetchAuditEvents({
        actor: actor.trim() || undefined,
        event_type: eventType || undefined,
        record_id: recordId.trim() || undefined,
        limit,
        offset,
      }),
  });

  const items = auditQuery.data?.items || [];
  const total = auditQuery.data?.total || 0;

  return (
    <div className="space-y-6">
      <div>
        <div className="flex items-center gap-2.5">
          <ShieldAlert className="h-6 w-6 text-blue-700 dark:text-blue-400" />
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Audit Trail
          </h1>
        </div>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Permanent, append-only ledger of every upload, edit, approval decision, and delivery.
        </p>
      </div>

      {/* Filters */}
      <div className="grid gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-[#222733] dark:bg-[#12151C] sm:grid-cols-3">
        <div>
          <label
            htmlFor="audit-actor"
            className="block text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400"
          >
            User / Email
          </label>
          <div className="relative mt-1">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              id="audit-actor"
              type="text"
              value={actor}
              onChange={(e) => {
                setOffset(0);
                setActor(e.target.value);
              }}
              placeholder="e.g. finance@company.com"
              className="w-full rounded-lg border border-slate-300 bg-white py-1.5 pl-8 pr-3 text-sm text-slate-900 focus:border-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-700/15 dark:border-[#262C3A] dark:bg-[#0E1117] dark:text-white dark:focus:border-blue-500"
            />
          </div>
        </div>

        <div>
          <label
            htmlFor="audit-event-type"
            className="block text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400"
          >
            Event Type
          </label>
          <select
            id="audit-event-type"
            value={eventType}
            onChange={(e) => {
              setOffset(0);
              setEventType(e.target.value);
            }}
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 focus:border-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-700/15 dark:border-[#262C3A] dark:bg-[#0E1117] dark:text-white dark:focus:border-blue-500"
          >
            {EVENT_TYPES.map((et) => (
              <option key={et.value} value={et.value}>
                {et.label}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label
            htmlFor="audit-record-id"
            className="block text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400"
          >
            Invoice Reference (UUID)
          </label>
          <input
            id="audit-record-id"
            type="text"
            value={recordId}
            onChange={(e) => {
              setOffset(0);
              setRecordId(e.target.value);
            }}
            placeholder="Filter by record UUID..."
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-700/15 dark:border-[#262C3A] dark:bg-[#0E1117] dark:text-white dark:focus:border-blue-500"
          />
        </div>
      </div>

      {/* Audit Table */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
        {auditQuery.isLoading ? (
          <div className="space-y-3 p-6">
            {[1, 2, 3].map((n) => (
              <div
                key={n}
                className="h-10 animate-pulse rounded-lg bg-slate-100 dark:bg-slate-800"
              />
            ))}
          </div>
        ) : auditQuery.isError ? (
          <div className="p-8 text-center">
            <AlertCircle className="mx-auto h-8 w-8 text-rose-500" />
            <p className="mt-2 text-sm text-slate-700 dark:text-slate-300">
              {(auditQuery.error as Error).message}
            </p>
          </div>
        ) : items.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500 dark:text-slate-400">
            No audit events match your current filters.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 uppercase text-slate-500 dark:border-[#222733] dark:bg-[#0E1117]/60 dark:text-slate-400">
                <tr>
                  <th className="px-4 py-3 font-semibold">When</th>
                  <th className="px-4 py-3 font-semibold">Event</th>
                  <th className="px-4 py-3 font-semibold">Actor</th>
                  <th className="px-4 py-3 font-semibold">Record</th>
                  <th className="px-4 py-3 font-semibold">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {items.map((ev) => (
                  <tr
                    key={ev.id}
                    className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40"
                  >
                    <td className="whitespace-nowrap px-4 py-3 text-slate-600 dark:text-slate-400">
                      {new Date(ev.created_at).toLocaleString()}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 font-semibold text-slate-900 dark:text-white">
                      {formatEventLabel(ev.event_type)}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-slate-700 dark:text-slate-300">
                      {ev.actor}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 font-mono">
                      {ev.record_id ? (
                        <Link
                          to={`/review/${ev.record_id}`}
                          className="text-blue-700 hover:underline dark:text-blue-400"
                        >
                          {ev.record_id.slice(0, 8)}...
                        </Link>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="max-w-md truncate px-4 py-3 text-xs text-slate-600 dark:text-slate-300">
                      {formatAuditSummary(ev.event_type, ev.payload)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        {total > limit && (
          <div className="flex items-center justify-between border-t border-slate-200 px-4 py-3 text-xs text-slate-600 dark:border-[#222733] dark:text-slate-400">
            <span>
              Showing {offset + 1}–{Math.min(offset + limit, total)} of {total}
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={offset === 0}
                onClick={() => setOffset((o) => Math.max(0, o - limit))}
                className="rounded border border-slate-300 px-3 py-1 disabled:opacity-40 dark:border-[#262C3A]"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={offset + limit >= total}
                onClick={() => setOffset((o) => o + limit)}
                className="rounded border border-slate-300 px-3 py-1 disabled:opacity-40 dark:border-[#262C3A]"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}