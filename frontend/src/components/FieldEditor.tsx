import { AlertOctagon, AlertTriangle, CheckCircle2, Quote } from "lucide-react";
import { EvidenceQuote, FlagItem, LineItem } from "../api/client";

export interface InvoiceFormValues {
  vendor: string;
  invoice_number: string;
  invoice_date: string;
  currency: string;
  subtotal: string;
  tax: string;
  total: string;
}

interface FieldEditorProps {
  values: InvoiceFormValues;
  initialValues: InvoiceFormValues;
  onChange: (field: keyof InvoiceFormValues, value: string) => void;
  flags: FlagItem[];
  reader1Values?: Record<string, unknown> | null;
  reader2Values?: Record<string, unknown> | null;
  reader2Quotes?: Record<string, EvidenceQuote> | null;
  lineItems: LineItem[];
  disabled?: boolean;
}

interface FieldMeta {
  key: keyof InvoiceFormValues;
  label: string;
  placeholder: string;
  type?: "text" | "date";
}

const FIELD_DEFS: FieldMeta[] = [
  { key: "vendor", label: "Vendor (Supplier)", placeholder: "e.g. Acme Corp" },
  {
    key: "invoice_number",
    label: "Invoice Number",
    placeholder: "e.g. INV-1001",
  },
  {
    key: "invoice_date",
    label: "Invoice Date",
    placeholder: "YYYY-MM-DD",
    type: "date",
  },
  {
    key: "currency",
    label: "Currency (3-letter code)",
    placeholder: "e.g. NGN, USD, EUR",
  },
  { key: "subtotal", label: "Subtotal (Before Tax)", placeholder: "0.00" },
  { key: "tax", label: "Tax Amount", placeholder: "0.00" },
  { key: "total", label: "Total Amount", placeholder: "0.00" },
];

function formatVal(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  return String(v);
}

export function FieldEditor({
  values,
  initialValues,
  onChange,
  flags,
  reader1Values,
  reader2Values,
  reader2Quotes,
  lineItems,
  disabled = false,
}: FieldEditorProps) {
  const lineSum = lineItems.reduce((acc, item) => {
    const n = Number(item.amount ?? 0);
    return Number.isFinite(n) ? acc + n : acc;
  }, 0);
  const subtotalNum = Number(values.subtotal || 0);
  const lineSumMatches =
    lineItems.length === 0 ||
    (Number.isFinite(subtotalNum) && Math.abs(lineSum - subtotalNum) <= 0.02);

  return (
    <div className="space-y-4">
      <div className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white shadow-sm dark:divide-slate-800 dark:border-slate-800 dark:bg-slate-900">
        {FIELD_DEFS.map(({ key, label, placeholder, type }) => {
          const fieldFlags = flags.filter((f) => f.field === key);
          const hasHard = fieldFlags.some((f) => f.severity === "hard");
          const hasSoft = !hasHard && fieldFlags.some((f) => f.severity === "soft");
          const isEdited = values[key] !== initialValues[key];

          const r1 = reader1Values?.[key];
          const r2 = reader2Values?.[key];
          const quoteObj = reader2Quotes?.[key];

          const rowBorder = hasHard
            ? "bg-rose-50/50 dark:bg-rose-950/20"
            : hasSoft
              ? "bg-amber-50/40 dark:bg-amber-950/15"
              : "";

          const inputBorder = hasHard
            ? "border-rose-400 focus:border-rose-500 ring-1 ring-rose-300 dark:border-rose-700 dark:ring-rose-800"
            : hasSoft
              ? "border-amber-400 focus:border-amber-500 dark:border-amber-700"
              : "border-slate-300 focus:border-indigo-500 dark:border-slate-700";

          return (
            <div key={key} className={`p-4 ${rowBorder}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label
                  htmlFor={`field-${key}`}
                  className="text-xs font-semibold uppercase tracking-wide text-slate-700 dark:text-slate-300"
                >
                  {label}
                  {isEdited && (
                    <span className="ml-2 rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700 dark:bg-indigo-900/60 dark:text-indigo-300">
                      Edited
                    </span>
                  )}
                </label>

                {hasHard ? (
                  <span className="inline-flex items-center gap-1 text-xs font-medium text-rose-700 dark:text-rose-400">
                    <AlertOctagon className="h-3.5 w-3.5" />
                    Flagged
                  </span>
                ) : hasSoft ? (
                  <span className="inline-flex items-center gap-1 text-xs font-medium text-amber-700 dark:text-amber-400">
                    <AlertTriangle className="h-3.5 w-3.5" />
                    Note
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700 dark:text-emerald-400">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Verified
                  </span>
                )}
              </div>

              <input
                id={`field-${key}`}
                type={type || "text"}
                disabled={disabled}
                value={values[key]}
                onChange={(e) => onChange(key, e.target.value)}
                placeholder={placeholder}
                className={`mt-1.5 w-full rounded-lg border bg-white px-3 py-2 text-sm font-medium text-slate-900 focus:outline-none disabled:bg-slate-100 dark:bg-slate-950 dark:text-white dark:disabled:bg-slate-800 ${inputBorder}`}
              />

              {/* Plain-English flag messages for this field */}
              {fieldFlags.map((fl, idx) => (
                <p
                  key={`${fl.rule_id}-${idx}`}
                  className={`mt-1.5 text-xs font-medium ${
                    fl.severity === "hard"
                      ? "text-rose-700 dark:text-rose-400"
                      : "text-amber-700 dark:text-amber-400"
                  }`}
                >
                  {fl.rule_id}: {fl.message}
                </p>
              ))}

              {/* Reader 1 vs Reader 2 comparison + evidence quote */}
              {(reader1Values || reader2Values || quoteObj?.quote) && (
                <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500 dark:text-slate-400">
                  <span>
                    <strong className="font-medium text-slate-700 dark:text-slate-300">
                      Reader 1:
                    </strong>{" "}
                    {formatVal(r1)}
                  </span>
                  <span>
                    <strong className="font-medium text-slate-700 dark:text-slate-300">
                      Reader 2:
                    </strong>{" "}
                    {formatVal(r2)}
                  </span>
                  {quoteObj?.quote && (
                    <span className="inline-flex items-center gap-1 italic text-slate-600 dark:text-slate-300">
                      <Quote className="h-3 w-3 shrink-0 text-slate-400" />
                      &ldquo;{quoteObj.quote}&rdquo;
                      {quoteObj.page ? ` (p.${quoteObj.page})` : ""}
                    </span>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Line Items Table + Automatic Sum Check */}
      {lineItems.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between border-b border-slate-200 px-4 py-2.5 dark:border-slate-800">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-700 dark:text-slate-300">
              Line Items ({lineItems.length})
            </h3>
            {lineSumMatches ? (
              <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700 dark:text-emerald-400">
                <CheckCircle2 className="h-3.5 w-3.5" />
                Sum ({lineSum.toFixed(2)}) matches Subtotal
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 text-xs font-medium text-rose-700 dark:text-rose-400">
                <AlertOctagon className="h-3.5 w-3.5" />
                Sum ({lineSum.toFixed(2)}) ≠ Subtotal ({subtotalNum.toFixed(2)})
              </span>
            )}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-500 dark:bg-slate-800/60 dark:text-slate-400">
                <tr>
                  <th className="px-4 py-2 font-medium">Description</th>
                  <th className="px-4 py-2 text-right font-medium">Qty</th>
                  <th className="px-4 py-2 text-right font-medium">Unit Price</th>
                  <th className="px-4 py-2 text-right font-medium">Amount</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {lineItems.map((li, i) => (
                  <tr key={i} className="text-slate-700 dark:text-slate-300">
                    <td className="px-4 py-2">{li.description}</td>
                    <td className="px-4 py-2 text-right">{formatVal(li.quantity)}</td>
                    <td className="px-4 py-2 text-right">{formatVal(li.unit_price)}</td>
                    <td className="px-4 py-2 text-right font-medium">
                      {formatVal(li.amount)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}