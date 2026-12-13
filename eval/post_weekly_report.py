"""Build and post the Phase 15 weekly evaluation + drift report to Slack."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def latest_run_file(prefix: str = "run_r1_r2_all_") -> Path | None:
    files = sorted(RESULTS_DIR.glob(f"{prefix}*.json"))
    return files[-1] if files else None


def format_slack_message(
    run_data: dict[str, Any],
    *,
    gate_passed: bool,
    run_url: str = "",
) -> str:
    summary = run_data.get("summary") or {}
    docs = summary.get("docs", "0")
    silent = str(summary.get("silent_errors", "unknown"))
    safety = str(summary.get("safety_catch", "n/a"))
    routing = str(summary.get("routing", "n/a"))
    field_acc = str(summary.get("field_acc", "n/a"))
    false_alarms = str(summary.get("false_alarm", "n/a"))
    fallbacks = run_data.get("fallback_reasons") or {}

    no_silent = silent.startswith("0.0% (0/")
    ok = gate_passed and no_silent
    status_icon = ":white_check_mark:" if ok else ":rotating_light:"
    status_label = "PASSED" if ok else "REGRESSION / ALERT"

    drift_note = (
        "None detected (primary models healthy)"
        if not fallbacks
        else f"Fallback triggers detected: {json.dumps(fallbacks)}"
    )

    lines = [
        f"{status_icon} *Ledgewise Weekly MLOps Eval — {status_label}*",
        f"• *Docs:* {docs} | *Silent Errors:* {silent} | *Safety Catch:* {safety}",
        (
            f"• *Routing:* {routing} | "
            f"*Field Acc:* {field_acc} | *False Alarms:* {false_alarms}"
        ),
        f"• *Drift / Fallbacks:* {drift_note}",
    ]
    if run_url:
        lines.append(f"• *Run:* {run_url}")
    return "\n".join(lines)


def post_to_slack(webhook_url: str, text: str) -> None:
    resp = httpx.post(webhook_url, json={"text": text}, timeout=15.0)
    resp.raise_for_status()


def main() -> None:
    parser = argparse.ArgumentParser(description="Post weekly eval report to Slack")
    parser.add_argument("--gate-exit-code", type=int, default=0)
    parser.add_argument("--run-url", default=os.environ.get("GITHUB_RUN_URL", ""))
    args = parser.parse_args()

    run_path = latest_run_file()
    if run_path is None:
        print("No run_r1_r2_all_*.json found in eval/results/", file=sys.stderr)
        sys.exit(1)

    run_data = json.loads(run_path.read_text(encoding="utf-8"))
    msg = format_slack_message(
        run_data,
        gate_passed=(args.gate_exit_code == 0),
        run_url=args.run_url,
    )
    print(msg)

    webhook = (os.environ.get("SLACK_WEBHOOK_URL") or "").strip()
    if webhook:
        post_to_slack(webhook, msg)
        print("Weekly report posted to Slack.")
    else:
        print("SLACK_WEBHOOK_URL not set; skipped Slack POST.")


if __name__ == "__main__":
    main()
