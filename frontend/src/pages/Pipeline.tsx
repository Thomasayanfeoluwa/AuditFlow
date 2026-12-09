import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Background,
  Controls,
  Edge,
  MarkerType,
  Node,
  ReactFlow,
} from "@xyflow/react";
import { Activity, Clock, ExternalLink, Layers } from "lucide-react";
import {
  fetchPipelineOverview,
  fetchRecordDetail,
  fetchRecordEvents,
  fetchRecords,
  RunEventItem,
  subscribeRecordEvents,
} from "../api/client";
import { StatusBadge } from "../components/StatusBadge";

interface StageMeta {
  id: string;
  label: string;
  eventStep?: string;
  x: number;
  y: number;
}

const STAGES: StageMeta[] = [
  { id: "intake", label: "1. Intake", x: 20, y: 120 },
  { id: "read", label: "2. Read File", x: 180, y: 120 },
  { id: "extract", label: "3. Reader 1", eventStep: "extract", x: 340, y: 120 },
  { id: "validate", label: "4. Rule Book", eventStep: "validate", x: 500, y: 120 },
  { id: "second_read", label: "5. Reader 2", eventStep: "second_read", x: 660, y: 120 },
  { id: "compare", label: "6. Compare", eventStep: "compare", x: 820, y: 120 },
  { id: "route", label: "7. Route", eventStep: "route", x: 980, y: 120 },
  { id: "investigate", label: "8. Investigator", x: 1150, y: 210 },
  { id: "approve", label: "9. Human Review", x: 1330, y: 210 },
  { id: "commit", label: "10. Save", x: 1520, y: 120 },
  { id: "deliver", label: "11. Deliver", x: 1680, y: 120 },
];

function nodeStyleForStatus(status: string): React.CSSProperties {
  switch (status) {
    case "finished":
    case "approved":
    case "auto_approved":
      return {
        background: "#ecfdf5",
        border: "2px solid #0f766e",
        color: "#115e59",
        borderRadius: 12,
        padding: 10,
        fontSize: 12,
        fontWeight: 600,
        width: 140,
      };
    case "started":
    case "running":
      return {
        background: "#eff6ff",
        border: "2px solid #0284c7",
        color: "#075985",
        borderRadius: 12,
        padding: 10,
        fontSize: 12,
        fontWeight: 600,
        width: 140,
      };
    case "waiting_human":
      return {
        background: "#fffbeb",
        border: "2px solid #d97706",
        color: "#92400e",
        borderRadius: 12,
        padding: 10,
        fontSize: 12,
        fontWeight: 600,
        width: 140,
      };
    case "failed":
    case "flagged":
      return {
        background: "#fff1f2",
        border: "2px solid #e11d48",
        color: "#9f1239",
        borderRadius: 12,
        padding: 10,
        fontSize: 12,
        fontWeight: 600,
        width: 140,
      };
    default:
      return {
        background: "#f8fafc",
        border: "1.5px solid #cbd5e1",
        color: "#475569",
        borderRadius: 12,
        padding: 10,
        fontSize: 12,
        fontWeight: 500,
        width: 140,
      };
  }
}

export function Pipeline() {
  const { recordId } = useParams<{ recordId?: string }>();
  const [liveEvents, setLiveEvents] = useState<RunEventItem[]>([]);
  const [selectedStageId, setSelectedStageId] = useState<string | null>(null);

  const overviewQuery = useQuery({
    queryKey: ["pipeline-overview"],
    queryFn: fetchPipelineOverview,
    refetchInterval: 5000,
  });

  const recentQuery = useQuery({
    queryKey: ["pipeline-recent-records"],
    queryFn: () => fetchRecords({ limit: 20 }),
  });

  const detailQuery = useQuery({
    queryKey: ["record", recordId],
    queryFn: () => fetchRecordDetail(recordId!),
    enabled: Boolean(recordId),
    refetchInterval: (q) => {
      const st = q.state.data?.status;
      return st === "pending" || st === "processing" ? 2500 : false;
    },
  });

  const eventsQuery = useQuery({
    queryKey: ["record-events", recordId],
    queryFn: () => fetchRecordEvents(recordId!),
    enabled: Boolean(recordId),
  });

  useEffect(() => {
    if (eventsQuery.data) {
      setLiveEvents(eventsQuery.data);
    }
  }, [eventsQuery.data]);

  // Live SSE subscription when inspecting a running record
  useEffect(() => {
    if (!recordId) return;
    const status = detailQuery.data?.status;
    if (status && !["pending", "processing"].includes(status)) return;

    const unsubscribe = subscribeRecordEvents(
      recordId,
      (ev) => {
        setLiveEvents((prev) => {
          const idx = prev.findIndex((x) => x.id === ev.id);
          if (idx >= 0) {
            const next = [...prev];
            next[idx] = ev;
            return next;
          }
          return [...prev, ev];
        });
      },
      () => {
        detailQuery.refetch();
      },
      () => {
        // Fallback polling handled by React Query
      }
    );
    return unsubscribe;
  }, [recordId, detailQuery.data?.status]);

  const stageStates = useMemo(() => {
    const rec = detailQuery.data;
    const byStep: Record<string, RunEventItem> = {};
    for (const ev of liveEvents) {
      byStep[ev.step] = ev;
    }

    const recStatus = rec?.status || "pending";
    const isAutoApproved = recStatus === "auto_approved";
    const isApproved = recStatus === "approved";
    const isRejected = recStatus === "rejected";
    const isFlagged = ["needs_review", "needs_review_note", "blocked"].includes(
      recStatus
    );
    const hasRunSteps = liveEvents.length > 0 || recStatus !== "pending";

    const getStatus = (id: string): string => {
      if (id === "intake" || id === "read") {
        return hasRunSteps ? "finished" : "waiting";
      }
      const ev = byStep[id];
      if (ev) return ev.status;

      if (id === "investigate") {
        if (isAutoApproved) return "skipped";
        if (rec?.investigation_summary || (rec?.agent_steps.length || 0) > 0) {
          return "finished";
        }
        if (isFlagged || isApproved || isRejected) return "finished";
        return "waiting";
      }
      if (id === "approve") {
        if (isAutoApproved) return "skipped";
        if (isFlagged) return "waiting_human";
        if (isApproved || isRejected) return "finished";
        return "waiting";
      }
      if (id === "commit") {
        if (isAutoApproved || isApproved) return "finished";
        if (isRejected) return "rejected";
        return "waiting";
      }
      if (id === "deliver") {
        if (isAutoApproved || isApproved) return "finished";
        if (isRejected) return "skipped";
        return "waiting";
      }
      return "waiting";
    };

    return STAGES.map((st) => {
      const status = getStatus(st.id);
      const ev = byStep[st.id];
      return {
        ...st,
        status,
        durationMs: ev?.duration_ms ?? null,
        modelId: ev?.model_id ?? null,
      };
    });
  }, [detailQuery.data, liveEvents]);

  const flowNodes: Node[] = useMemo(
    () =>
      stageStates.map((st) => ({
        id: st.id,
        position: { x: st.x, y: st.y },
        data: {
          label: (
            <div className="text-center">
              <div>{st.label}</div>
              <div className="mt-1 text-[10px] uppercase opacity-80">
                {st.status.replace(/_/g, " ")}
              </div>
              {st.durationMs !== null && (
                <div className="mt-0.5 text-[10px] tabular-nums opacity-70">
                  {st.durationMs} ms
                </div>
              )}
            </div>
          ),
        },
        style: nodeStyleForStatus(st.status),
      })),
    [stageStates]
  );

  const flowEdges: Edge[] = useMemo(() => {
    const status = detailQuery.data?.status || "";
    const tookReviewPath = [
      "needs_review",
      "needs_review_note",
      "blocked",
      "approved",
      "rejected",
    ].includes(status);
    const tookAutoPath = status === "auto_approved";

    const edgeColor = (active: boolean) => (active ? "#0f766e" : "#94a3b8");

    return [
      { id: "e1", source: "intake", target: "read", animated: true },
      { id: "e2", source: "read", target: "extract" },
      { id: "e3", source: "extract", target: "validate" },
      { id: "e4", source: "validate", target: "second_read" },
      { id: "e5", source: "second_read", target: "compare" },
      { id: "e6", source: "compare", target: "route" },
      {
        id: "e7-auto",
        source: "route",
        target: "commit",
        label: "Clean",
        style: {
          stroke: edgeColor(tookAutoPath),
          strokeWidth: tookAutoPath ? 2.5 : 1.5,
        },
      },
      {
        id: "e7-review",
        source: "route",
        target: "investigate",
        label: "Flagged",
        style: {
          stroke: tookReviewPath ? "#d97706" : "#94a3b8",
          strokeWidth: tookReviewPath ? 2.5 : 1.5,
        },
      },
      {
        id: "e8",
        source: "investigate",
        target: "approve",
        style: { stroke: tookReviewPath ? "#d97706" : "#94a3b8" },
      },
      {
        id: "e9",
        source: "approve",
        target: "commit",
        style: {
          stroke: edgeColor(status === "approved"),
          strokeWidth: status === "approved" ? 2.5 : 1.5,
        },
      },
      {
        id: "e10",
        source: "commit",
        target: "deliver",
        style: {
          stroke: edgeColor(tookAutoPath || status === "approved"),
        },
      },
    ].map((e) => ({
      ...e,
      markerEnd: { type: MarkerType.ArrowClosed },
    }));
  }, [detailQuery.data?.status]);

  const selectedStage = stageStates.find((s) => s.id === selectedStageId);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Verification Pipeline
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            {recordId
              ? "Live step-by-step trace for one document. Click any node for details."
              : "Processing overview across all uploaded invoices and verification stages."}
          </p>
        </div>

        {recordId && (
          <Link
            to="/pipeline"
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:border-blue-700 hover:text-blue-800 dark:border-[#262C3A] dark:bg-[#12151C] dark:text-slate-200"
          >
            ← Back to Pipeline Overview
          </Link>
        )}
      </div>

      {/* Per-Document Mode */}
      {recordId && (
        <div className="space-y-4">
          {detailQuery.data && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
              <div className="flex items-center gap-3">
                <span className="font-semibold text-slate-900 dark:text-white">
                  {detailQuery.data.filename}
                </span>
                <StatusBadge status={detailQuery.data.status} />
              </div>
              <Link
                to={`/review/${recordId}`}
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-blue-700 hover:underline dark:text-blue-400"
              >
                <span>Open in Review</span>
                <ExternalLink className="h-3.5 w-3.5" />
              </Link>
            </div>
          )}

          <div className="grid gap-4 lg:grid-cols-12">
            {/* Desktop Interactive Flow Chart */}
            <div className="hidden h-[400px] overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-[#222733] dark:bg-[#12151C] md:block lg:col-span-8">
              <ReactFlow
                nodes={flowNodes}
                edges={flowEdges}
                fitView
                onNodeClick={(_evt, node) => setSelectedStageId(node.id)}
              >
                <Background />
                <Controls />
              </ReactFlow>
            </div>

            {/* Mobile Vertical Stepper */}
            <div className="space-y-2 md:hidden">
              {stageStates.map((st) => (
                <button
                  key={st.id}
                  type="button"
                  onClick={() => setSelectedStageId(st.id)}
                  className="flex w-full items-center justify-between rounded-xl border border-slate-200 bg-white px-4 py-3 text-left dark:border-[#222733] dark:bg-[#12151C]"
                >
                  <span className="text-sm font-medium text-slate-900 dark:text-white">
                    {st.label}
                  </span>
                  <StatusBadge status={st.status} />
                </button>
              ))}
            </div>

            {/* Side Panel */}
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-[#222733] dark:bg-[#12151C] lg:col-span-4">
              <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                Stage Details
              </h2>
              {selectedStage ? (
                <div className="mt-3 space-y-3 text-sm">
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-slate-900 dark:text-white">
                      {selectedStage.label}
                    </span>
                    <StatusBadge status={selectedStage.status} />
                  </div>
                  <div className="space-y-1.5 text-xs text-slate-600 dark:text-slate-300">
                    <div>
                      <strong>Duration:</strong>{" "}
                      <span className="tabular-nums">
                        {selectedStage.durationMs !== null
                          ? `${selectedStage.durationMs} ms`
                          : "—"}
                      </span>
                    </div>
                    <div>
                      <strong>Engine:</strong>{" "}
                      {selectedStage.modelId ||
                        (selectedStage.id === "extract"
                          ? detailQuery.data?.reader1_model_id || "Primary reader"
                          : selectedStage.id === "second_read"
                            ? detailQuery.data?.reader2_model_id || "Second reader"
                            : "Deterministic rules")}
                    </div>
                    {selectedStage.id === "investigate" &&
                      detailQuery.data?.investigation_summary && (
                        <div className="mt-2 rounded-lg bg-slate-50 p-2.5 dark:bg-slate-800">
                          <strong>Summary:</strong>{" "}
                          {detailQuery.data.investigation_summary}
                        </div>
                      )}
                  </div>
                </div>
              ) : (
                <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
                  Click any node on the flow chart to inspect timing and status details.
                </p>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Overview Mode */}
      {!recordId && (
        <div className="space-y-6">
          {overviewQuery.data && (
            <>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
                  <div className="flex items-center gap-2 text-xs font-medium text-slate-500">
                    <Layers className="h-4 w-4 text-blue-700 dark:text-blue-400" />
                    <span>Total Documents</span>
                  </div>
                  <div className="mt-2 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                    {overviewQuery.data.total_records}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
                  <div className="flex items-center gap-2 text-xs font-medium text-slate-500">
                    <Activity className="h-4 w-4 text-emerald-600" />
                    <span>Approved (Auto + Human)</span>
                  </div>
                  <div className="mt-2 text-2xl font-bold tabular-nums text-emerald-600">
                    {(overviewQuery.data.by_status.auto_approved || 0) +
                      (overviewQuery.data.by_status.approved || 0)}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
                  <div className="flex items-center gap-2 text-xs font-medium text-slate-500">
                    <Clock className="h-4 w-4 text-rose-500" />
                    <span>Waiting for Review</span>
                  </div>
                  <div className="mt-2 text-2xl font-bold tabular-nums text-rose-600">
                    {(overviewQuery.data.by_status.needs_review || 0) +
                      (overviewQuery.data.by_status.needs_review_note || 0) +
                      (overviewQuery.data.by_status.blocked || 0)}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
                  <div className="text-xs font-medium text-slate-500">
                    Rejected / Failed
                  </div>
                  <div className="mt-2 text-2xl font-bold tabular-nums text-slate-700 dark:text-slate-300">
                    {(overviewQuery.data.by_status.rejected || 0) +
                      (overviewQuery.data.by_status.failed || 0)}
                  </div>
                </div>
              </div>

              {/* Average Step Latency */}
              {overviewQuery.data.steps.length > 0 && (
                <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
                  <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                    Stage Performance
                  </h2>
                  <div className="mt-3 grid gap-3 sm:grid-cols-3 lg:grid-cols-5">
                    {overviewQuery.data.steps.map((st) => (
                      <div
                        key={st.step}
                        className="rounded-lg border border-slate-200 bg-slate-50/50 p-3 text-xs dark:border-[#222733] dark:bg-[#0E1117]/40"
                      >
                        <div className="font-semibold capitalize text-slate-900 dark:text-white">
                          {st.step.replace(/_/g, " ")}
                        </div>
                        <div className="mt-1 tabular-nums text-slate-500">
                          Finished: {st.finished} • Failed: {st.failed}
                        </div>
                        <div className="mt-0.5 font-medium tabular-nums text-blue-700 dark:text-blue-400">
                          Avg:{" "}
                          {st.avg_duration_ms !== null
                            ? `${st.avg_duration_ms} ms`
                            : "—"}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}

          {/* Recent Documents List to Inspect */}
          <div className="rounded-xl border border-slate-200 bg-white shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
            <div className="border-b border-slate-200 px-4 py-3 dark:border-[#222733]">
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                Select an Invoice to View Its Verification Trace
              </h2>
            </div>
            <div className="divide-y divide-slate-200 dark:divide-slate-800">
              {(recentQuery.data?.items || []).map((rec) => (
                <Link
                  key={rec.id}
                  to={`/pipeline/${rec.id}`}
                  className="flex items-center justify-between px-4 py-3 hover:bg-slate-50 dark:hover:bg-slate-800/40"
                >
                  <div>
                    <div className="text-sm font-medium text-slate-900 dark:text-white">
                      {rec.filename}
                    </div>
                    <div className="text-xs text-slate-500">
                      {rec.vendor || "Unknown supplier"} •{" "}
                      {new Date(rec.created_at).toLocaleString()}
                    </div>
                  </div>
                  <StatusBadge status={rec.status} />
                </Link>
              ))}
              {(recentQuery.data?.items || []).length === 0 && (
                <div className="p-8 text-center text-sm text-slate-500 dark:text-slate-400">
                  No documents uploaded yet. Upload a file in the Inbox first.
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}