# Local delivery dashboard

Run `.\start-progress.ps1` in the original TradeForge checkout on Windows. Visit [the dashboard](http://127.0.0.1:18765/). For other hosts use the project Python environment and run these commands from the repository root.

```text
python -B -m scripts.delivery init
python -B -m scripts.delivery resume
python -B -m scripts.delivery serve
```

Use `serve --port 18877` or `.\start-progress.ps1 -Port 18877` for a different loopback port. Stop a foreground server with Ctrl+C. After a restart, run the launcher again. No scheduled job is required. The server is independent of the application, PostgreSQL, Ollama and broker connections.

The launcher imports [the backlog](../MULTI_MARKET_BACKLOG.csv) once. Keep the two matching implementation documents beside the CSV. Repeated initialization preserves the ledger. Keep `.tradeforge-local/orchestration/state.sqlite3` private and include it in offline backups when writers are stopped. The ledger uses SQLite transactions, one revision per checkpoint and a retained history of prior states. The dashboard reads the latest revision and the last 100 events every 30 seconds. A stale warning reports checkpoint age, even when delivery is idle.

## Resume and checkpoint

Run `.\.venv\Scripts\python.exe -B -m scripts.delivery resume` to see the current revision, baseline, local HEAD, outstanding owners and next actions. This is a read-only handoff. It does not launch an agent, resume a development session automatically or authorize implementation. Recheck GitHub, workflow runs, the worktree and outstanding review decisions separately before acting.

Only the integration owner should issue checkpoints. The following example **changes state** and is appropriate only when that task really starts. Use the current revision, actual branch and actual owner.

```powershell
.\.venv\Scripts\python.exe -B -m scripts.delivery checkpoint P0-01 active --revision 1 --owner lead --branch codex/p0-baseline --next "Verify isolated restore"
```

| Stage | Additional evidence to supply |
|---|---|
| active | Owner, branch, next action. Optional model, worktree and file ownership |
| implemented | Full head SHA and focused test results |
| review | The same tested head and next review action |
| merged | Review outcome, numeric PR number and full merge SHA |
| verified | CI result for that revision and acceptance evidence |
| failed or blocked | Reason in `--blocker`. Return to active to rework and replace stale evidence |

Supply each stage’s evidence when entering that stage. Record CI and acceptance evidence only at verification. If the tested head, merged PR or merge commit changes, return to active and record fresh evidence.

Use `checkpoint --help` for field names. A stale writer must read the latest revision and reconcile before retrying. Source digest changes hold new checkpoints. Review the changed plans against the saved scope before proceeding. Restore the matching plan revisions for the existing ledger or explicitly migrate the ledger in a separately reviewed change. Keep the previous copy. Gated broker tasks cannot be advanced by this command.

The dashboard counts the 31 initial paper and Journal tasks and shows the two gated broker tasks separately. Only verified dependencies unlock tasks. Implementation, merge and verification percentages reflect recorded stages. The ledger checks required fields and ordering. The integration owner verifies the accuracy of submitted evidence. The dashboard does not infer CI results from Git commits. Never enter keys, private notes, raw logs or account information in display fields. Keep the server on loopback. The interface is read-only and visible to local users.

## AI tools

- TradeForge uses the local Ollama chat API on 127.0.0.1 port 11434. Run `ollama list` to check installed models. The Windows launcher reads `TRADEFORGE_OLLAMA_MODEL` from the process or Windows user environment at startup. A running API keeps its previous settings. Use a safe restart after recording and paper sessions end. Confirm the model in the local connected-market preferences.
- For Google CLI assistance, check `agy --version` and `agy models`. On an individual account use [Antigravity](https://developers.google.com/gemini-code-assist/docs/deprecations/code-assist-individuals). The separately installed `gemini.cmd` supports [API-key authentication](https://geminicli.com/docs/get-started/authentication/). Keep credentials out of project files and chat. Neither CLI is invoked by the dashboard.
- To test delivery tooling without touching a real ledger, use `python -m pytest -q tests/test_delivery.py` from a project environment.
