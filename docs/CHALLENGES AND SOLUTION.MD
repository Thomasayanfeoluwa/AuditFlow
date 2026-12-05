Engineering Challenges & Solutions (For Your README.md)
1. Keeping Human Edits & Safety Checks Synced (validate_after_approve)
Challenge: Reviewers can edit invoice fields inline while clicking Approve. Initially, the workflow only re-ran validation checks on Modify actions, creating a gap where an inline edit submitted directly on Approve could bypass rules R1–R15. However, unconditionally re-running all checks on unedited approvals triggered soft flags (such as new-vendor rule R9 when vendor history was empty) without a reason.
Solution: Added a dedicated validate_after_approve node and conditional edge in LangGraph. Any approval carrying field edits is routed through the full deterministic rule book before committing, blocking approval whenever a hard rule fails.
2. Preventing Split-Brain State Between the Database and Workflow Graph
Challenge: Recording the Decision row and AuditEvent to PostgreSQL before resuming LangGraph meant that if the workflow crashed mid-resume, the database falsely recorded the decision as finalized and bumped the record version while the graph remained paused.
Solution: Re-architected POST /records/{id}/decision into three atomic phases: (1) read-only pre-flight checks (duplicate key, version lock, active interrupt verification), (2) resuming the LangGraph pipeline, and (3) persisting the decision and immutable audit event only after the graph succeeds.
3. Proving Real Durability Across Process Restarts
Challenge: In-memory checkpointing (MemorySaver) passed unit tests but could not prove a paused invoice or mid-investigation human question (ask_reviewer) would survive an actual container restart. Also, the review packet needed record_version for optimistic concurrency control and a dedicated resume route for investigator questions.
Solution: Migrated all pause/resume integration tests to PostgreSQL-backed PostgresSaver checkpoints, exposed record_version inside the interrupt() payload, added POST /records/{id}/investigator-answer, and added a forced tool exception test (RuntimeError) verifying safe fallback to human review with original flags intact.







