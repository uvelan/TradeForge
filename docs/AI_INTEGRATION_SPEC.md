# Manual AI review

With submission history installed, every accepted upload receives a submission ID. Exact duplicates and equivalent JSON retain the original review ID and the existing duplicate response. List receipts with `GET /api/ai/reviews/{review_id}/submissions` and download the exact bytes with `GET /api/ai/reviews/{review_id}/submissions/{submission_id}/original`. The original review download continues to return the first accepted body. Prior submissions are not reconstructed. Until an existing PostgreSQL store is upgraded, upload responses include `submission_history_available=false` and the new history endpoints return HTTP 503.

Planned exports pin the plan version, context cutoff, dataset and cost-model versions, evidence and metric references, and artifact checksums. Pre-trade and in-trade snapshots filter unavailable data in application code. Quick exports are Markdown, with JSON, CSV, chart artifacts and ZIP for deeper review.

An importer validates a versioned response schema, exact package and plan identity, and independent evidence and metric references before persisting the original response. Human disposition remains distinct from the imported assessment.

The draft [version 1 response schema](schemas/ai-review-v1.schema.json) defines the transport contract. The future importer must resolve every reference against the exact export manifest and check unsupported numeric claims in review prose.

Review uploads must use unique JSON member names within each object, including objects nested in arrays. HTTP 422 identifies a duplicate before reference validation. To correct a classified ambiguous historical original, submit a clean review in the same package with its optional `corrects_review_id` set to the affected review ID. See the [historical correction and original-byte evidence](implementation/plan-integration-evidence/REVIEW-ORIGINAL-INTEGRITY.md).
