# AuditFlow Reviewer Guide

**Welcome to AuditFlow.** This tool reads your incoming invoices automatically, checks the math and details twice, and only asks you to check the few documents that look doubtful.

---

## 1. Signing In

If you are visiting to evaluate AuditFlow, click Launch Sandbox on the sign-in page to start an isolated workspace instantly with 3 free trial uploads. New companies can click Create workspace to register their business as an Admin.

Open the web app and sign in with your email and password. Your role decides what you can see and do:

* **Uploader:** Upload single files or batches and check the status of your own uploads.
* **Reviewer:** View all company invoices, edit fields, ask the assistant to double-check details, and click **Approve** or **Reject**.
* **Admin:** Everything a Reviewer can do, plus override duplicate-invoice blocks, view the full Audit log, and manage Settings.

*(Note: Demo data only — no real financial or personal records are stored in this showcase.)*

---

## 2. Understanding Status Badges

Every status shows both a **color** and a **word with an icon**:

| Color | Status Word | What It Means | What You Do |
|---|---|---|---|
| **Green** | `Approved automatically` / `Approved` | All checks passed and both AI readers agreed | Nothing — it is already saved |
| **Amber** | `Needs attention (Note)` | Math adds up, but there is a soft note (e.g., new supplier) | Check the note, type a short reason, and click **Approve** |
| **Red** | `Needs your review` / `Blocked` | A rule failed (e.g., wrong total) or the two readers disagreed | Open the invoice, fix the red highlighted fields, and approve or reject |
| **Blue** | `Running` | The system is still reading and checking the file | Wait a few seconds — it updates live |
| **Grey** | `Waiting` / `Rejected` | Queued to start, or refused by a reviewer | No action needed |

---

## 3. Uploading Invoices (Inbox)

Free workspaces can perform up to 3 upload actions total. Your remaining uses are shown in the sidebar meter (0 / 3). The platform Creator has unlimited unrestricted uploads.

1. Click **Inbox** in the left menu.
2. Drag and drop one invoice—or drop **several files at once** for a batch upload (PDF, PNG/JPG photo, DOCX, XLSX, CSV, or TXT).
3. Watch the status chip change from **Running** to either **Approved automatically** or **Needs your review**.
4. Click any file marked **Needs your review** to open it.


---

## 4. Reviewing a Flagged Invoice

The **Review** screen is split into two halves:

* **Left side (Document Viewer):** Shows the original PDF or photo. Use the **Zoom In**, **Zoom Out**, **Rotate**, and **Fit** buttons to read small print clearly.
* **Right side (The 7 Invoice Fields):**
  * Any field with a problem is **highlighted in red** with a plain-English reason underneath (for example: *"Subtotal (1000) + Tax (75) does not equal Total (1080)"*).
  * Next to each field, you can see what **Reader 1** read, what **Reader 2** read independently, and the **exact quote** from the page.
  * Below the form, read the **Investigator's Notes**. If the assistant found a likely fix (e.g., from vendor history), click **Apply** to fill it into the form.
* **Line Items:** If the invoice includes itemized lines, an editable table appears below the main fields showing the automatic sum check against the subtotal.

### Answering an Investigator Question
Sometimes the assistant cannot tell something for sure (for example: *"Is 03/04/2026 meant to be 3 April or 4 March?"*) and pauses with a question banner at the top. Type the answer in the box and click **Send Answer** — the system resumes from that exact spot.

---

## 5. Choosing Your Decision: Approve, Modify, or Reject

At the bottom of the Review screen are three buttons:

1. **Approve:**
   * If you fixed a red-highlighted field, click **Approve**. The system immediately re-runs all checks on your new numbers before saving.
   * If there is a soft note (amber), type a short **Reason** in the box first, then click **Approve**.
   * *Note:* Hard errors (red) cannot be approved until fixed. Duplicate invoices (`R7`) can only be overridden by an Admin with a written reason.
2. **Modify:**
   * Want to change a field or ask the Investigator to check something specific (for example: *"Check the supplier address on page 2"*) without restarting?
   * Type your note in the **Instruction box** (and/or edit fields) and click **Modify**. The system updates its checks and pauses right back here with fresh evidence.
3. **Reject:**
   * If the document is fake, for the wrong company, or a duplicate you do not want to pay, pick a **Rejection Reason** from the dropdown and click **Reject**. Nothing is delivered anywhere, and the rejection is permanently logged.

---

## 6. Watching Progress (Pipeline View)

Click **Pipeline** in the left menu to see the visual flow chart:
* **Per-Document Mode:** Watch one invoice travel live from *Intake → Read → Reader 1 → Rule book → Reader 2 → Compare → Route → Investigator → Human Review → Save*. Click any step box to see how long it took and which AI model ran.
* **Overview Mode:** See how many invoices are waiting or finished across the whole team.

---

## 7. Sending to Your Tools (Connectors) & Downloading Proof

* **Automatic & Manual Delivery (Connectors):** Once you approve an invoice, AuditFlow can send the verified details to your connected tools:
  * **Slack:** Posts notifications when an invoice needs review, is saved, or if a delivery fails.
  * **Excel & Google Sheets:** Appends one clean row per approved invoice to your spreadsheet.
  * **Word & PDF Reports:** Builds summary reports and downloadable evidence packs.
  * **Xero:** Creates a **Draft Bill** for your accountant to review in Xero (auto-push is off by default; an Admin clicks **Push to Xero** or enables it in Settings).
  * *Safety note:* If a connector (like Xero or Slack) has a temporary error, your approved record stays completely safe—nothing is lost, and an alert is shown so an Admin can retry.
* **Downloads:** Export clean Excel spreadsheets, CSV/JSON files, or a complete PDF evidence pack showing every check, quote, and approval signature.
* **Audit (Admin only):** Every upload, edit, rejection, approval, and delivery attempt is recorded permanently with who did it, what changed, and when.

## 7B. Dashboard Charts & Chat Assistant

* **Dashboard (Charts & KPIs):** Click **Dashboard** to see key numbers (accuracy, review rate, cost per invoice) and press **Generate plots** to draw spending and quality charts, or **Export report** for a Word summary.
* **Chat Assistant:** Click **Chat** (or **Ask about this document** inside a review) to ask questions in plain words like *"Why was this flagged?"* or *"What did we pay Acme last month?"*.
  * Answers about documents always show clickable page citations.
  * If you ask the assistant to act (such as *"Approve INV-1003"*), it displays a **Confirmation Card**—nothing happens until you click **Confirm**.

---

## 8. Fast Keyboard Shortcuts (On the Review Screen)

| Key | Action |
|---|---|
| `A` | Approve the current invoice |
| `R` | Open Reject confirmation |
| `M` | Submit Modify changes/instructions |
| `J` | Next invoice in queue |
| `K` | Previous invoice in queue |
| `/` | Jump to Search bar |

## 9. Screenshots

These screenshots were captured from the local UI (`localhost:5173`) in a fresh sandbox workspace. The Inbox, Dashboard, and Pipeline show their empty states because no invoice was uploaded for this documentation capture.

### Inbox & Upload

![AuditFlow Inbox and Upload screen](reviewer-guide-screenshots/inbox.png)

### Dashboard

![AuditFlow Dashboard and Analytics screen](reviewer-guide-screenshots/dashboard.png)

### Pipeline

![AuditFlow Pipeline overview screen](reviewer-guide-screenshots/pipeline.png)