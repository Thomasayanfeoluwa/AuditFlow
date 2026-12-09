export type ConnectorBrandKey =
  | "slack"
  | "sheets"
  | "excel"
  | "word"
  | "xero"
  | "quickbooks"
  | "outlook"
  | "onedrive"
  | "sharepoint"
  | "dropbox"
  | "gmail"
  | "yahoo"
  | "zoho"
  | "google_drive"
  | "box"
  | "notion"
  | "airtable"
  | "zoho_books"
  | "freshbooks"
  | "teams";

interface ConnectorLogoProps {
  brand: ConnectorBrandKey;
  className?: string;
}

export function ConnectorLogo({
  brand,
  className = "h-10 w-10",
}: ConnectorLogoProps) {
  switch (brand) {
    case "slack":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl border border-slate-200 bg-white p-2 shadow-xs dark:border-[#1E3352] dark:bg-slate-800`}
        >
          <svg viewBox="0 0 24 24" className="h-full w-full" aria-hidden="true">
            <path
              fill="#E01E5A"
              d="M5.042 15.165a2.528 2.528 0 0 1-2.52 2.523A2.528 2.528 0 0 1 0 15.165a2.527 2.527 0 0 1 2.522-2.52h2.52v2.52zm1.271 0a2.527 2.527 0 0 1 2.521-2.52 2.527 2.527 0 0 1 2.521 2.52v6.313A2.528 2.528 0 0 1 8.834 24a2.528 2.528 0 0 1-2.521-2.522v-6.313z"
            />
            <path
              fill="#36C5F0"
              d="M8.834 5.042a2.528 2.528 0 0 1-2.521-2.52A2.528 2.528 0 0 1 8.834 0a2.528 2.528 0 0 1 2.521 2.522v2.52H8.834zm0 1.271a2.528 2.528 0 0 1 2.521 2.521 2.528 2.528 0 0 1-2.521 2.521H2.522A2.528 2.528 0 0 1 0 8.834a2.528 2.528 0 0 1 2.522-2.521h6.312z"
            />
            <path
              fill="#2EB67D"
              d="M18.956 8.834a2.528 2.528 0 0 1 2.522-2.521A2.528 2.528 0 0 1 24 8.834a2.528 2.528 0 0 1-2.522 2.521h-2.522V8.834zm-1.268 0a2.528 2.528 0 0 1-2.523 2.521 2.527 2.527 0 0 1-2.52-2.521V2.522A2.527 2.527 0 0 1 15.165 0a2.528 2.528 0 0 1 2.523 2.522v6.312z"
            />
            <path
              fill="#ECB22E"
              d="M15.165 18.956a2.528 2.528 0 0 1 2.523 2.522A2.528 2.528 0 0 1 15.165 24a2.527 2.527 0 0 1-2.52-2.522v-2.522h2.52zm0-1.268a2.527 2.527 0 0 1-2.52-2.523 2.526 2.526 0 0 1 2.52-2.52h6.313A2.527 2.527 0 0 1 24 15.165a2.528 2.528 0 0 1-2.522 2.523h-6.313z"
            />
          </svg>
        </div>
      );

    case "sheets":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl border border-emerald-200 bg-emerald-50 p-2 dark:border-emerald-900/60 dark:bg-emerald-950/40`}
        >
          <svg viewBox="0 0 24 24" className="h-full w-full" aria-hidden="true">
            <path
              fill="#0F9D58"
              d="M6 2h8l6 6v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z"
            />
            <path fill="#87CEAC" d="M14 2v6h6z" />
            <path
              fill="#FFF"
              d="M7 11h10v8H7v-8zm1.5 1.5v2h2.8v-2H8.5zm4.2 0v2h2.8v-2h-2.8zm-4.2 3.2v1.8h2.8v-1.8H8.5zm4.2 0v1.8h2.8v-1.8h-2.8z"
            />
          </svg>
        </div>
      );

    case "excel":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl border border-emerald-200 bg-emerald-50 p-2 dark:border-emerald-900/60 dark:bg-emerald-950/40`}
        >
          <svg viewBox="0 0 24 24" className="h-full w-full" aria-hidden="true">
            <rect x="7" y="3" width="14" height="18" rx="2" fill="#21A366" />
            <path fill="#107C41" d="M7 12h14v7a2 2 0 0 1-2 2H7z" />
            <rect x="2" y="6" width="11" height="12" rx="2" fill="#185C37" />
            <path
              fill="#FFF"
              d="M5.2 9.2h1.6l1.3 2.2 1.3-2.2H11l-2.1 2.8L11.1 15H9.5l-1.4-2.3L6.7 15H5.1l2.2-3z"
            />
          </svg>
        </div>
      );

    case "word":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl border border-blue-200 bg-blue-50 p-2 dark:border-blue-900/60 dark:bg-blue-950/40`}
        >
          <svg viewBox="0 0 24 24" className="h-full w-full" aria-hidden="true">
            <rect x="7" y="3" width="14" height="18" rx="2" fill="#2B7CD3" />
            <path fill="#185ABD" d="M7 12h14v7a2 2 0 0 1-2 2H7z" />
            <rect x="2" y="6" width="11" height="12" rx="2" fill="#103F91" />
            <path
              fill="#FFF"
              d="M4.2 9.3h1.3l.9 3.7.9-3.7h1.2l.9 3.7.9-3.7h1.3l-1.5 5.6H8.8L8 11.4l-.8 3.5H5.9z"
            />
          </svg>
        </div>
      );

    case "xero":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl bg-[#13B5EA] p-1.5 shadow-xs`}
        >
          <svg viewBox="0 0 24 24" className="h-full w-full" aria-hidden="true">
            <path
              fill="#FFF"
              d="M7.6 8.3a1 1 0 0 1 1.4 0L12 11.3l3-3a1 1 0 1 1 1.4 1.4l-3 3 3 3a1 1 0 0 1-1.4 1.4l-3-3-3 3a1 1 0 1 1-1.4-1.4l3-3-3-3a1 1 0 0 1 0-1.4z"
            />
            <text
              x="12"
              y="21.5"
              textAnchor="middle"
              fill="#FFF"
              fontSize="4.8"
              fontWeight="700"
              fontFamily="system-ui, sans-serif"
            >
              xero
            </text>
          </svg>
        </div>
      );

    case "quickbooks":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl bg-[#2CA01C] p-1.5 shadow-xs`}
        >
          <svg viewBox="0 0 24 24" className="h-full w-full" aria-hidden="true">
            <circle cx="12" cy="12" r="10" fill="#2CA01C" />
            <path
              fill="#FFF"
              d="M10.4 7.5a3.7 3.7 0 1 0 0 7.4h.6v-1.7h-.6a2 2 0 1 1 0-4h.6v8.2h1.7V7.5h-2.3zm3.2 1.6v1.7h.6a2 2 0 1 1 0 4h-.6V6.6h-1.7v9.9h2.3a3.7 3.7 0 1 0 0-7.4h-.6z"
            />
          </svg>
        </div>
      );

    case "outlook":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl border border-sky-200 bg-sky-50 p-1.5 dark:border-sky-900/60 dark:bg-sky-950/40`}
        >
          <svg viewBox="0 0 24 24" className="h-full w-full" aria-hidden="true">
            <rect x="8" y="3" width="13" height="16" rx="2" fill="#28A8EA" />
            <path fill="#0078D4" d="M8 10h13v9a2 2 0 0 1-2 2H8z" />
            <path fill="#0364B8" d="M8 10l6.5 4.2L21 10v7a2 2 0 0 1-2 2H8z" />
            <rect x="2" y="6.5" width="10.5" height="10.5" rx="2" fill="#0078D4" />
            <path
              fill="#FFF"
              d="M7.25 9a2.75 2.75 0 1 0 0 5.5 2.75 2.75 0 0 0 0-5.5zm0 4.2a1.45 1.45 0 1 1 0-2.9 1.45 1.45 0 0 1 0 2.9z"
            />
          </svg>
        </div>
      );

    case "onedrive":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl border border-blue-200 bg-blue-50 p-1.5 dark:border-blue-900/60 dark:bg-blue-950/40`}
        >
          <svg viewBox="0 0 24 24" className="h-full w-full" aria-hidden="true">
            <path
              fill="#0364B8"
              d="M14.5 7.2a5.2 5.2 0 0 0-9.6 1.5A4.1 4.1 0 0 0 5.5 17h12.2a3.8 3.8 0 0 0 1-7.4 5.2 5.2 0 0 0-4.2-2.4z"
            />
            <path
              fill="#0078D4"
              d="M10.4 9.2a4.6 4.6 0 0 0-4.9 3.6A3.6 3.6 0 0 0 5.5 18h12.6a3.4 3.4 0 0 0 .5-6.7 4.7 4.7 0 0 0-8.2-2.1z"
            />
            <path
              fill="#28A8EA"
              d="M14.8 11.4a3.4 3.4 0 0 0-2.7 1.3 2.8 2.8 0 0 0-3.6 1.4A2.6 2.6 0 0 0 9 19h8.8a3.2 3.2 0 0 0-3-7.6z"
            />
          </svg>
        </div>
      );

    case "sharepoint":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl border border-blue-200 bg-blue-50 p-1.5 dark:border-blue-900/60 dark:bg-blue-950/40`}
        >
          <svg viewBox="0 0 24 24" className="h-full w-full" aria-hidden="true">
            <circle cx="14.5" cy="8.5" r="5.5" fill="#036C70" />
            <circle cx="17" cy="14.5" r="4.5" fill="#1A9BA1" />
            <circle cx="11.5" cy="17.5" r="3.5" fill="#37C6D0" />
            <rect x="2" y="6.5" width="11" height="11" rx="2" fill="#038387" />
            <path
              fill="#FFF"
              d="M7.6 14.8c-1.3 0-2.2-.5-2.6-1.3l1.1-.7c.3.5.8.8 1.5.8.7 0 1.1-.3 1.1-.7s-.3-.6-1.3-.9c-1.2-.3-2-.8-2-1.8 0-1.1.9-1.8 2.2-1.8 1.1 0 1.9.4 2.3 1.1l-1 .7c-.3-.4-.7-.6-1.3-.6s-.9.2-.9.6.3.5 1.3.8c1.2.4 2 .8 2 1.9 0 1.2-1 1.9-2.4 1.9z"
            />
          </svg>
        </div>
      );

    case "dropbox":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl border border-blue-200 bg-white p-2 shadow-xs dark:border-blue-900/60 dark:bg-slate-800`}
        >
          <svg viewBox="0 0 24 24" className="h-full w-full" aria-hidden="true">
            <path fill="#0061FF" d="M7 3L1.5 6.6 7 10.2l5.5-3.6L7 3z" />
            <path fill="#0061FF" d="M17 3l-5.5 3.6L17 10.2l5.5-3.6L17 3z" />
            <path fill="#0061FF" d="M1.5 13.8L7 17.4l5.5-3.6L7 10.2l-5.5 3.6z" />
            <path fill="#0061FF" d="M17 10.2l-5.5 3.6 5.5 3.6 5.5-3.6-5.5-3.6z" />
            <path fill="#0061FF" d="M7 18.6l5 3.2 5-3.2-5-3.2-5 3.2z" />
          </svg>
        </div>
      );

    case "gmail":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl border border-slate-200 bg-white p-2 shadow-xs dark:border-[#1E3352] dark:bg-slate-800`}
        >
          <svg viewBox="0 0 24 24" className="h-full w-full" aria-hidden="true">
            <path
              fill="#4285F4"
              d="M2.5 19.5h3.2v-7.8L1.5 8.5v9.5c0 .8.5 1.5 1 1.5z"
            />
            <path
              fill="#34A853"
              d="M18.3 19.5h3.2c.6 0 1-.7 1-1.5V8.5l-4.2 3.2v7.8z"
            />
            <path
              fill="#FBBC04"
              d="M18.3 5.2v6.5l4.2-3.2V6.4c0-1.4-1.6-2.2-2.7-1.4l-1.5 1.2z"
            />
            <path
              fill="#EA4335"
              d="M5.7 11.7V5.2L12 10l6.3-4.8v6.5L12 16.5l-6.3-4.8z"
            />
            <path
              fill="#C5221F"
              d="M1.5 6.4v2.1l4.2 3.2V5.2L4.2 4C3.1 3.2 1.5 4 1.5 6.4z"
            />
          </svg>
        </div>
      );

    case "yahoo":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl bg-[#6001D2] p-1.5 shadow-xs`}
        >
          <svg viewBox="0 0 24 24" className="h-full w-full" aria-hidden="true">
            <path
              fill="#FFF"
              d="M4.2 6.5h2.9l2.8 5.2 2.8-5.2h2.8l-4.3 7.5v3.7H8.6V14L4.2 6.5zm13.4 0h2.4l-1.9 7h-1.8l1.3-7zm-1.1 8.8a1.3 1.3 0 1 1 2.6 0 1.3 1.3 0 0 1-2.6 0z"
            />
          </svg>
        </div>
      );

    case "zoho":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl border border-slate-200 bg-white p-1.5 shadow-xs dark:border-[#1E3352] dark:bg-slate-800`}
        >
          <svg viewBox="0 0 24 24" className="h-full w-full" aria-hidden="true">
            <rect x="2" y="5" width="20" height="14" rx="2.5" fill="#226DB4" />
            <path
              fill="#E42527"
              d="M2 7.5L12 13.5 22 7.5V6.5A1.5 1.5 0 0 0 20.5 5h-17A1.5 1.5 0 0 0 2 6.5z"
            />
            <path
              fill="none"
              stroke="#FFF"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M3.5 7.5L12 13l8.5-5.5"
            />
          </svg>
        </div>
      );

    case "google_drive":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl border border-slate-200 bg-white p-2 shadow-xs dark:border-[#1E3352] dark:bg-slate-800`}
        >
          <svg viewBox="0 0 24 24" className="h-full w-full" aria-hidden="true">
            <path fill="#0066DA" d="M8.5 3L2 14.2l3.3 5.8L11.8 8.8z" />
            <path fill="#00AC47" d="M15.5 3H8.5l6.5 11.2h7z" />
            <path fill="#FFBA00" d="M5.3 20h13.4l3.3-5.8H8.6z" />
          </svg>
        </div>
      );

    case "box":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl bg-[#0061D5] p-1.5 shadow-xs`}
        >
          <span className="text-xs font-extrabold tracking-tight text-white">box</span>
        </div>
      );

    case "notion":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl border border-slate-200 bg-white p-1.5 shadow-xs dark:border-[#1E3352] dark:bg-[#0B192E]`}
        >
          <span className="font-serif text-base font-black text-slate-900 dark:text-white">N</span>
        </div>
      );

    case "airtable":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl border border-amber-200 bg-amber-50 p-2 shadow-xs dark:border-amber-900/60 dark:bg-amber-950/40`}
        >
          <svg viewBox="0 0 24 24" className="h-full w-full" aria-hidden="true">
            <path fill="#FCB400" d="M12 2L3 6.2 12 10.4 21 6.2z" />
            <path fill="#18BFFF" d="M3 8.2v8.8l8 3.8v-8.8z" />
            <path fill="#F82B60" d="M21 8.2l-8 3.8v8.8l8-3.8z" />
          </svg>
        </div>
      );

    case "zoho_books":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl bg-[#1D63DC] p-1.5 shadow-xs`}
        >
          <span className="text-[11px] font-extrabold text-white">ZB</span>
        </div>
      );

    case "freshbooks":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl bg-[#0075DD] p-1.5 shadow-xs`}
        >
          <span className="text-[11px] font-extrabold text-white">FB</span>
        </div>
      );

    case "teams":
      return (
        <div
          className={`${className} flex shrink-0 items-center justify-center rounded-xl bg-[#5059C9] p-1.5 shadow-xs`}
        >
          <span className="text-xs font-extrabold text-white">T</span>
        </div>
      );
  }
}