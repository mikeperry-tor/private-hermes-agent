# Planning workflow

This document defines the lifecycle of implementation plans under
`docs/plans/`. Use it alongside [AGENTS.md](../../AGENTS.md),
[the independent review workflow](review.md), and
[writing style](../writing-style.md). Review isolation, reviewer briefs,
`--fixup` tracking, integration-boundary review, and squashing mechanics live
in [review.md](review.md); durable operating contracts live in the top-level
guides under `docs/`.

Write a committed plan under `docs/plans/` when the user requests one, when
continuing an open plan, or when staged work genuinely spans multiple dependent
phases with distinct design decisions, commit boundaries, and review
checkpoints. Standalone non-trivial changes and substantive documentation
updates use [review.md](review.md) directly without a plan file; trivial edits
(such as small documentation tweaks, typo fixes, or isolated minor unit-test
adjustments) need neither a plan nor an independent review.

## Create and commit the active plan

Before starting substantial planned work, record the working branch, starting
baseline SHA, and plan path, then create or update the plan and commit it
locally before implementing it (preserving unrelated workspace changes). If an
up-to-date plan is already committed, do not duplicate it.

A complete plan states:

- **Intent and scope:** User goals, plan status, starting baseline SHA, current
  behavior, intended behavior, and named deferrals. Keep observed facts
  separate from proposals and open assumptions.
- **Preserved boundaries:** Accepted trust boundaries and operator workflows to
  keep intact. For integrated components, cite the pinned image or source
  commit and verify its contract rather than assuming a reference checkout
  matches.
- **Simplest design:** Justify any new service, state transition, persistent
  record, configuration option, or abstraction against a concrete requirement.
  Do not build a framework for hypothetical future integrations.
- **Implementation phases:** Ordered phase commit boundaries with stable
  identifiers, coherent behavior, consumers to update, focused acceptance
  checks, and owning documentation updates. Keep each phase a self-contained,
  testable, reviewable unit rather than splitting phases merely to inflate
  commit or review counts.
- **Review checkpoints:** Pre-implementation design review, intermediate
  integration boundaries at major architecture or trust-boundary shifts (for
  large multi-phase plans), and the final integration and combined review.
  State each boundary's phase scope, required evidence, and exit criteria.
- **Owning documentation:** Identify the maintained guides (`README.md`,
  `docs/*.md`, `AGENTS.md`, or `docs/workflows/*.md`) that will hold enduring
  rules and contracts, and include completed-plan cleanup in the final
  acceptance criteria. For cross-component work, place each shared contract
  once in its owning guide and link from elsewhere rather than duplicating it.
- **Engine coverage:** Both Docker and rootless Podman impacts, shared choices,
  concrete engine exceptions, and required engine runtime tests (see
  [rootless Podman](../architecture.md#rootless-podman) and
  [qualification and maintenance](../development.md#qualification-and-maintenance)).
  Identical Compose models do not prove identical runtime behavior.
- **Gaps and authority limits:** Missing coverage, unresolved decisions, and
  any live network exposure, financial action, or destructive step outside
  current task authorization.
- **Resumable agent handoff:** Every plan must be resumable by a fresh
  independent agent without prior conversation history. Include an
  `## Agent handoff protocol` section with a `### Execution checkpoints`
  subsection near the top of the plan (see
  [Agent handoff and progress updates](#agent-handoff-and-progress-updates)).

Check active and deferred plans under `docs/plans/` for shared-interface
conflicts and reconcile them so superseded names, topologies, or tools are not
reintroduced. Follow
[deployed stack compatibility and upgrades](../../AGENTS.md#deployed-stack-compatibility-and-upgrades):
preserve supported deployments and retry-safe initialization using focused
compatibility reads or migrations when needed, without building speculative
compatibility frameworks.

Run an independent design review before substantive implementation per
[review.md](review.md). Resolve material findings before building on the
changed decisions; when findings cause substantive plan changes, commit the
revised plan and run a fresh design review on the revision before starting
implementation (subject to the 3-review-round escalation limit in
[review.md](review.md)).

## Agent handoff and progress updates

Assume any execution turn can stop mid-plan (for example, due to usage limits
or switching agents). Structure every active plan so an incoming agent can
determine the exact state from Git and the plan file alone, without reading
prior transcripts or redoing finished work.

### Required handoff structure

Place `## Agent handoff protocol` directly after the opening objective and
status block, using two standard parts:

1. **Resume steps (under `## Agent handoff protocol`):**
   - List the exact read-only commands an incoming agent runs first to reconcile
     the checkout with the plan (for example, `git status`, `git log`, or
     branch ref listings for multi-repo work).
   - State the rule for skipping items already marked `Done` whose recorded
     commits and evidence match the checkout.
   - Reference or inline the self-contained build, test, and container commands
     so the incoming agent does not rediscover flags, images, or paths.
2. **Checkpoint table (under `### Execution checkpoints`):**
   - Maintain one canonical Markdown table covering every phase, integration
     boundary, planned pause, and cleanup step in execution order. Include
     columns for `Phase or item`, `Target`, `Commit or ref`, `Validation`,
     `Review`, and `Status` (plans that track extra per-item artifacts, such as
     submission drafts or target bases, may add concise columns while keeping
     these core fields).
   - Restrict `Status` to four values: `Pending`, `In progress`, `Blocked`, or
     `Done`. Never mark an item `Done` until its required validation and review
     checkpoints have passed. When an item is `Blocked`, keep `Status` set to
     `Blocked` and record the one-line blocker under
     `#### Open findings and next action`.
   - Include a short `#### Open findings and next action` bullet list directly
     below the table whenever a mid-phase next step, active blocker, or
     unresolved review finding exists.

### Updating progress in place

Keep plan updates uniform across agents so plans do not accumulate ad-hoc
diaries, create noisy commit churn, or conflict during boundary squashes:

- **Edit checkpoints in place:** Update the matching row in
  `### Execution checkpoints` with the new commit SHA, validation outcome,
  review status, and `Status` value instead of appending dated status
  paragraphs, chronological prose logs, or per-command narratives to the plan.
- **Prune resolved items:** Remove fixed blockers, resolved review findings,
  and superseded next actions from `#### Open findings and next action` once
  verified, rather than crossing them out or keeping a running diary. Keep
  concise review dispositions, root causes, and commit references in the
  matching checkpoint row (or a short review summary subsection) so
  integration-boundary and whole-changeset reviewers can sweep for recurring
  causes.
- **Keep raw evidence and secrets out of Git:** Store verbose test logs, probe
  transcripts, diagnostic outputs, and private reports in ignored local
  directories (raw logs bloat history, go stale quickly, and risk exposing
  private host or runtime details), and record only a brief outcome summary and
  local path in the checkpoint row. Unavailable checks and missing engine
  coverage count as missing coverage, never passes.
- **Keep plan history accurate until cleanup:**
  - Later edits to reviewed work invalidate prior review evidence; reopen
    matching checkpoint rows and revalidate changed checks.
  - Retain implemented steps, identifiers, intended behavior, and acceptance
    criteria instead of deleting completed steps during execution, and mark
    superseded decisions with their rationale rather than silently rewriting
    original intent, so incoming agents and final combined reviewers can audit
    completed work against original scope.
  - Update maintained guides alongside the implementation they describe; plan
    notes never replace maintained documentation.
- **Batch checkpoint commits around integration boundaries:** Never include
  checkpoint updates in `--fixup` commits, and avoid recording provisional
  phase SHAs in later phase commits before a boundary squash (autosquash
  rewrites those SHAs and can conflict on `docs/plans/*.md`). Record the final
  squashed phase SHAs and boundary review outcome **after** the boundary squash
  completes -- either in the first phase commit of the next group, or in a
  standalone checkpoint commit after the final boundary, when pausing
  mid-phase, after a completed external-repo milestone, or when handing off so
  the next agent inherits committed progress.

### Planned pauses and multi-stage transitions

When a plan pauses for separate intervening work (such as a release upgrade or
deployment before a later phase), keep the handoff bounded in three steps:

- **Before pausing:** Update the opening status block, completed checkpoint
  rows, and `#### Open findings and next action` in place. Keep verification
  recipes, test lists, conflict rules, and later-phase instructions intact so
  the resuming agent does not have to rediscover them.
- **During intervening work:** Restrict edits in the paused plan to updating
  the opening status block, marking any pause row `Done`, recording follow-up
  fixes and the next action for resuming under
  `#### Open findings and next action`, and updating owned provenance
  references.
- **On resume:** When a resumed phase re-runs per-item rows against a new
  target base, update the opening status block and mark that phase row
  `In progress` with the target ref. Update each per-item row's `Target` or
  `Target base`, keep the prior ref in `Commit or ref` until replaced, and
  reset `Validation`, `Review`, and `Status` to `Pending` while leaving earlier
  phase, boundary, and pause rows `Done`.

## Implement phases and pass integration boundaries

Execute phases in order using the per-commit review, `--fixup`, integration
boundary, and local-branch squashing procedure in [review.md](review.md).
`AGENTS.md` grants standing authorization for local development commits; stage
only named intended files, keep incomplete checkpoints marked `Pending`,
`In progress`, or `Blocked`, and never report them as completed phases.

Include consumer updates, focused checks, and maintained guide edits alongside
code changes rather than deferring them. Keep helpers small and explicit; do
not turn plan execution, test execution, or evidence collection into a separate
orchestration or recovery framework.

1. **Validate and commit each phase:** Validate behavior with focused tests and
   controlled fixtures before committing each phase:
   - Cover both Docker and rootless Podman for runtime changes and record
     engine, Compose provider, platform, and filesystem limits. Unavailable
     checks and missing engine coverage are missing coverage, never passes.
   - Reuse still-valid evidence across unchanged components; documentation-only
     changes do not need runtime suites.
   - Security changes require both allowed-path and forbidden-path tests, plus
     dependency-failure and restart behavior.
   - Keep test fixtures isolated from operator state and secrets, serialize
     tests that share fixed networks or runtime state, and avoid arbitrary
     resource limits or work deadlines.
   - Commit each phase with its tests and owning guide updates, then run an
     independent per-commit review on the exact phase SHA.
2. **Track fixes cleanly:** Put defects introduced in the current series in
   `git commit --fixup=<introducing-SHA>` commits (with a regression test that
   fails without the fix for code or behavioral defects) and put pre-existing
   bugs in standalone fix commits; independently review each commit and keep
   `--fixup` commits unsquashed until the next integration boundary.
3. **Pass each integration boundary:** At each named intermediate integration
   boundary (or the final integration boundary for smaller plans), run the
   fresh integration-boundary review over the accumulated commits and full
   unsquashed `--fixup` set per [review.md](review.md), checking for recurring
   causes, complexity, and simpler alternate designs.
4. **Squash locally and re-verify:** Once the boundary review converges, if any
   `--fixup` or replacement commits exist in the boundary, squash `--fixup`
   commits into their introducing phase commits (and drop superseded phase
   commits) per the local-branch squashing boundary in [review.md](review.md),
   verify tree parity (`git diff <pre-squash-HEAD> HEAD` is empty), rerun
   invalidated checks, and run the fresh post-squash review. (If zero `--fixup`
   or replacement commits exist in the boundary, no squash or post-squash review
   is needed.) Record the final phase SHAs and boundary outcome in
   `### Execution checkpoints`. Do not start dependent phases on unresolved
   material findings. Apply the 3-review-round convergence and oscillation
   escalation limit in [review.md](review.md).

Keep plan-review boundaries clear: new hardening must address a concrete threat
within the agreed trust model, reviewer suggestions are proposals rather than
automatic scope expansion or authorization for extra services, migrations,
frameworks, spending, or publication, and delegating work never grants extra
access, spending, or publication authority.

## Whole-changeset review before plan removal

Keep the committed plan intact through the final integration boundary and any
user review rounds. After the final integration boundary converges (and
squashes any fixups) and required plan-completion checks pass, run a
whole-changeset review loop before deleting the plan (if the post-squash or
zero-fixup final boundary review already examined the unchanged net diff
`git diff <base>..HEAD` as one unit with no subsequent non-plan edits, skip
this loop):

1. Have a fresh independent reviewer inspect the **net combined diff from the
   starting baseline (`git diff <base>..HEAD`) as a single unit**, along with
   the summary of prior findings across phases, verifying the plan's acceptance
   criteria, unchanged boundaries, prior findings for pattern sweeping across
   the branch, and maintained guides for factual accuracy, consistency with
   dependent plans, and [writing style](../writing-style.md) compliance.
2. Evaluate findings and documentation issues against authorized scope and
   preserved security invariants.
3. Fix material defects (security, isolation, state-safety, correctness, or
   inaccurate documentation) in `git commit --fixup=<introducing-SHA>` commits
   with regression tests (for code or behavioral defects) and documentation
   updates, squash them into their introducing phase commits per the
   local-branch squashing boundary in [review.md](review.md), verify tree
   parity (`git diff <pre-squash-HEAD> HEAD` is empty), refresh any rewritten
   `Commit or ref` SHAs in `### Execution checkpoints`, and rerun invalidated
   checks. Optional late-stage simplifications may be accepted once or deferred
   rather than re-triggering the loop.
4. Repeat step 1 with a fresh reviewer over the updated net diff (covering the
   fixes and full combined diff in one review pass) until a clean pass finds
   zero remaining material defects (subject to the 3-review-round convergence
   and oscillation escalation limit in [review.md](review.md)).

Do not remove a plan while required validation, review, or user review rounds
remain pending.

## Complete the plan and clean up

Once the whole-changeset review loop and user review rounds pass cleanly,
remove the completed plan on the same working branch (unless the user asks to
retain it as a reference, in which case keep it marked as a reference):

1. **Ensure owning documentation is complete:** Verify that maintained guides
   hold all lasting operating contracts, qualification status, and limitations
   (matching [writing style](../writing-style.md)) without execution chronology
   or retired phase or checkpoint codes.
2. **Separate unfinished work:** Move any genuinely deferred work into a
   focused active or deferred plan with a concrete next action and acceptance
   criteria. Deferring a finding never waives a security requirement or
   acceptance check. Do not create extra plans or guides for incidental ideas.
3. **Delete the completed plan:** Remove the completed plan file from
   `docs/plans/` (Git history preserves it; do not create an archive copy),
   update inbound links and dependent plans to point to the owning guides,
   verify local links and `git diff --check`, and commit the cleanup on the
   same working branch.
4. **Review the final plan-free branch:** Run a fresh independent review over
   the cleanup commit and the final plan-free combined diff
   (`git diff <base>..HEAD`). If material defects emerge, resolve them (using
   `--fixup` and local-branch squashing with empty
   `git diff <pre-squash-HEAD> HEAD` tree parity for code changes, or a cleanup
   commit for documentation-only changes), rerun invalidated checks, and repeat
   until clean (subject to the 3-review-round escalation limit in
   [review.md](review.md)).

Never rewrite commits prior to the working branch's starting baseline or any
shared, pushed, or open-PR history without explicit user authorization, and
never squash `stack-patches/<release>/combined`. Never push, merge, publish,
enroll Funnel, perform funded wallet operations, or destroy private state
without task authorization. Existing task authorization remains valid; do not
repeatedly ask for approval on already authorized work.

## Report state at handoff

Before handing off to the user, verify that the opening status block,
`### Execution checkpoints`, and `#### Open findings and next action` (for
in-progress plans) match the checkout per
[Updating progress in place](#updating-progress-in-place). Keep the summary
proportional to the task and report:

- Working branch, starting baseline SHA, and reviewed HEAD SHA (or uncommitted
  state).
- Plan status and whether completed-plan cleanup is finished.
- Validation commands run, their results, and any omitted checks or limits.
- Independent reviews performed (including any targeted focus areas provided)
  and any unavailable reviews.
- Outstanding findings, blockers, material limitations, or next steps.

Distinguish implementation completion, validation completion, independent
review completion, and permission to push, merge, publish, or perform funded
operations.
