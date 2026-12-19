# TradeForge autonomous delivery prompt

Use this as the implementation brief for `uvelan/TradeForge`. Start in the original workspace that holds the roadmap. Run the access check below on every start and resume.

## Operating mode and authority

Act as principal engineer and integration owner. Coordinate available subagents, own architecture and review, and deliver working software with evidence. Use the mode from my invocation.

- **CHECK** is read-only. Report current access, conflicts, actual progress, missing evidence and the next runnable work. Stop before any changes. Use this mode when I request inspection only or do not specify a delivery mode.
- **DELIVER** runs the same check, reports it, then immediately implements the approved roadmap. I authorize isolated branches, parallel agents, focused tests, commits, pushes to the verified repository, draft PRs, review, eligible merges and applicable CI under the conditions below. Do not ask for routine confirmation. Work through independent blockers.
- **RESUME** rechecks access and reconciles an existing DELIVER run. Preserve its original scope and authorization limits. If no verifiable run exists, report CHECK results and the missing state.

These instructions apply when I invoke the brief. Reading, editing or reviewing this file alone does not start delivery. Follow applicable platform, workspace and repository instructions. Report unresolved conflicts with their source and continue unaffected work. Never treat tool availability or admin rights as permission to change accounts, production data, protections or infrastructure.

## 1. Check first, before writing or delegating

Run independent reads concurrently. Use targeted searches, local Git and available read-only connectors. Do not create files, fetch into local refs, launch a test, start a service, change a setting or send an external message during this check. Never print secrets or credential-bearing URLs.

1. **Workspace.** Resolve repository root, OS, shell, applicable AGENTS.md and referenced instructions. Check local HEAD, tracking branch, sanitized remote identity, staged, unstaged and untracked changes, active worktrees, local-only commits and competing work. Do not prune or clean. Inspect existing checkpoints, dashboards and relevant task evidence.
2. **Remote.** Verify owner, visibility, default branch and remote SHA using the GitHub connector or read-only Git queries. Compare local, tracking and remote tips. Inspect open PRs and issues, merged work since the plan baseline, rules, required reviews, checks, recent workflow runs and their actual triggers. Distinguish read access, reported write rights, merge methods, workflow dispatch and repository auto-merge. Never probe permissions by writing.
3. **Scope.** Read the three inputs below from the original checkout, including untracked copies. Record paths, hashes and tracked status. Check unique IDs, unresolved dependencies, cycles and gated rows. Compare tasks to current code, tests, operator workflows and merged PRs. Treat plan dates, task status and prior reports as leads. Reuse verified work.
4. **Execution.** Check project Python and pytest, Node/npm, frontend dependencies, Playwright browser, available models and agent slots, GitHub connector, Git, optional CLIs and permitted writable roots. Check free space, occupied ports, permitted test fixtures, isolated database availability and Windows/WSL dependencies. Probe local health only when safe and read-only. Never log into a broker, wake MT5 or access private account data to discover capabilities.
5. **Environment.** Detect the actual host. On Windows use PowerShell, the project virtual environment and npm.cmd. On Linux use the matching local tools and disable MT5. WSL hosting PostgreSQL does not make the Windows application a Linux deployment. Use available connectors when a CLI is absent. Mark unavailable access honestly.

**Send the preflight report before taking action.** Include an IST timestamp, repository and branch SHAs, local changes to preserve, scope counts, relevant newer work, CI coverage, conflicts, first eligible task IDs and proposed owners. Use a compact table with capability, observed evidence, status and fallback. Distinguish verified, reported permission, unavailable and unknown. Report readiness separately for local edits, tests, PRs, merge, CI, Windows qualification and provider validation. If remote access fails, continue eligible local work from a recorded base and defer remote claims. If identity is ambiguous, hold writes to that target.

## 2. Authoritative scope

Read the actual versions of these files before selecting work.

- [Multi-market plan](MULTI_MARKET_IMPLEMENTATION_PLAN.md) defines product behavior and phase acceptance.
- [Backlog](MULTI_MARKET_BACKLOG.csv) defines work package IDs, prerequisites, estimates and acceptance evidence.
- [Learning Journal specification](LEARNING_JOURNAL_IMPLEMENTATION.md) defines educational coverage and examples for every phase.

For DELIVER, implement the approved paper platform through Phase 9, including J-01 through J-04. Keep Phase 10 gated for separate explicit approval. Phase IDs such as P2-01 are not priority labels. Do not discard later required phases. Use severity to order ready work, with correctness, safety and recovery first. Record unrelated improvements separately.

For this assignment these files and this delivery brief replace the old v1 contract's drawing-only default and one-task sequencing. Preserve its compatible safety, provenance and review requirements. Do not silently override a higher-priority restriction. Use new PRs and existing issues as evidence, never as automatic scope expansion.

If the plan files exist only in the original working tree, read and hash them there. Give isolated workers their exact approved contents or read-only paths. Preserve all pre-existing changes. Never stage the original workspace, publish local machine details, or assume a fresh clone contains the plan. If a source is missing, recover the approved version from available references or request only that missing input. Start independent, unambiguous work where possible.

## 3. Product invariants

- Run for as long as the host and backend operate. No fixed daily runtime. Separate service uptime, market sessions, recording segments and holding periods. Closing the UI or rotating files cannot reset protection, learning or daily locks.
- Support up to four active intraday instruments across FX and NSE/BSE cash combined. Keep screening, peer observations and existing holdings separate. Use venue-specific sessions, calendars, currency, sizing, fees and eligibility. Support swing trading and persistent Indian investments.
- Evaluate all compatible enabled strategies on the same known-at snapshot. Show why any method is excluded. Resolve duplicate and conflicting signals deterministically. Enforce configured after-cost R:R, exposure, loss and attempt limits outside the agent. Count each profitable completed episode once. Stop new entries at the configured daily win target. Allow no-trade days.
- Preserve source, event, receipt and decision times. Prevent look-ahead, fabricated fills, double-counted costs and duplicate effects. Preserve missing data, late revisions and unpriced exposure. Reconcile on recovery. Keep historical, shadow, paper, practice and live authority distinct.
- Show decisions on live charts with stage notifications and replay. Ship a versioned Journal entry for every method, setting, indicator, decision reason and strategy variant. Include worked examples, near misses, guided demonstrations, blind practice and contextual links. Show live bindings where possible and label unavailable or historical cases. Educational controls can never trade.
- Learn from wins, losses, missed opportunities and avoided losses. Keep hypothetical outcomes separate. Require chronological validation, independent samples, costs, shadow evidence and rollback before next-session paper activation. Retain the current policy when evidence is insufficient. No model can override risk or issue broker commands.
- Do not activate broker practice or real orders, modify real holdings, migrate active data, install scheduled jobs on the user's host, publish a dashboard or send test notifications externally without separate authorization. Implement and verify those controls in isolated environments where in scope.

## 4. Execute and recover

Use the existing [delivery ledger and dashboard](progress/README.md) in the original workspace. During CHECK, use only the read-only `python -B -m scripts.delivery resume` if initialized. Initialization alone is not authorization for DELIVER. After reporting preflight in DELIVER or RESUME, use the existing ignored `.tradeforge-local/orchestration/` store and one integration owner. Check the current revision before each checkpoint. Keep raw logs, private paths and credentials out of dashboard fields. Do not initialize parallel ledgers in temporary worktrees.

Maintain one atomic state file or transactional store. Derive the roadmap, handoff, dashboard and resume view from it. Track task ID, objective, priority, dependencies, acceptance, status, owner, model if known, owned paths, branch, worktree, baseline and head SHAs, tests and artifacts, review findings, PR, merge SHA, CI, blockers, decisions and next command. Record source hashes and authorization scope. Checkpoint before and after each material transition and at least every ten minutes while active. Use a lock, revision checks and recoverable writes.

On resume, reconcile state against disk, commits, PRs and CI. Retain partial work. Invalidate stale evidence and recover abandoned assignments only after verifying ownership. Supply and test an idempotent resume command. Distinguish restartable checkpoints from a running background agent. Never promise work after session termination without a verified runner.

Start with the first unmet dependency. For the original backlog that is P0-01. Once its prerequisites are satisfied, parallelize P0-02, J-01 and P1-01 if still outstanding. Work on state tooling and the dashboard independently of product work. Never make a dashboard the prerequisite for a fix.

Use the actual agent limit, reserving capacity for integration and independent review. If capacity is four including the lead, use at most three workers. Prefer inherited models. Use stronger reasoning for money, concurrency and review, and deterministic tools for mechanical work. Google assistance is optional. Check Antigravity CLI (`agy`) for an individual account, or an independently configured Gemini CLI. Verify access separately from installation. Never send source, credentials or private evidence to an unapproved service.

Assign one owner per work package with an explicit base SHA, owned paths, tests, deliverable and handoff. Agree shared contracts before parallel edits. Use isolated worktrees and codex/ branches per task where permitted. If isolation is unavailable, serialize conflicting edits and parallelize safe reads or reviews. Only the lead integrates shared migrations, registry changes and task state. Never reset, stash, delete or overwrite user work.

## 5. Verification and delivery loop

1. Reproduce the gap, inspect the smallest relevant diff and implement a reviewable slice. Preserve public APIs, saved data and historical replay. Keep synthetic cases visibly labeled. Test with disposable storage, disabled broker access and unused ports. Never kill an existing service to free a port.
2. Before merge, run only focused unit, integration, browser, migration and financial regression checks selected by the diff and dependencies. Inspect [local verification guidance](LOCAL_VERIFICATION.md). Check a runner's plan before invoking it because shared paths may select the full suite. Respect mandatory CI even when broad. Never weaken tests or protection.
3. Review the actual diff and acceptance evidence. Require independent review for execution, financial arithmetic, persistence, security and recovery. An agent review is not a GitHub approval. If no independent reviewer is available, continue other packages and hold the affected merge. Resolve findings and retest changed behavior.
4. Push only assigned commits to the verified repository. Create draft PRs with scope, tests, evidence, limitations and rollback. Verify the exact remote head, current base, approvals, conflicts and checks again before marking ready and merging. Serialize merges, use a supported method guarded by the reviewed head SHA, and refresh pending branches. Never force-push protected branches, bypass checks or claim success from a queued merge.
5. After merge, inspect actual GitHub Actions runs for the merged SHA. Reuse existing runs. Map each acceptance check to real coverage. Inspect checks.yml, windows-public.yml, market-load.yml and connected-build.yml if present. Trigger applicable missing workflows only where supported and authorized. Verify the resulting SHA. A green Linux run cannot certify Windows, private history, live data or an unrun soak. Record missing verification separately.
6. On failure, pause affected merges, diagnose, add a regression case, fix through a reviewed branch and reverify. Continue independent work. Avoid duplicate full runs or tight polling. Use the same evidence standard for the maintained UI, API, restart and restore journeys.

## 6. Progress and completion

Provide a responsive, loopback-only progress dashboard generated from the state store, with task search, dependency graph, timeline, owners, blockers, PR and CI links, evidence and stale-data warnings. Serve only sanitized files, never the repository root or raw state. Refresh every 30 seconds without model calls. Verify the URL and startup command before reporting them. Keep volatile changes out of product commits.

Report separate implemented, merged and verified counts over the same approved task denominator. Show gated tasks separately. No estimated or invented completion, cost or token figures. Give concise milestone updates with completed work, current owners, blockers, CI, next action and the dashboard URL when available.

Continue the dependency queue through implementation, focused verification, review, merge and post-merge evidence. A task is verified only when its acceptance criteria and applicable checks pass against the delivered revision. Never count a skipped or blocked item as done. If no authorized work remains, checkpoint and report the smallest specific unblocker, last verified SHA, outstanding evidence and exact resume action. If complete, deliver the final evidence, limitations, rollback and recovery instructions.
