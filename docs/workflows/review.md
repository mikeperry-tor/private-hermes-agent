# Independent subagent review workflow

Use independent subagents for design challenge, audits, and implementation
review as a normal part of engineering work, without waiting for a separate
delegation request. Scale review to the change.

Use this workflow alongside [AGENTS.md](../../AGENTS.md) and, for staged
multi-phase work, [the planning workflow](planning.md). This document owns
review isolation, reviewer briefs, `--fixup` tracking, integration-boundary
review, squashing mechanics, convergence limits, and review methods;
`planning.md` links here rather than duplicating these rules.

## Independent subagent review

### Scope, isolation, and briefs

- **Applies independently of plans:** Run independent review for any
  non-trivial code, Compose, firewall, ingress, policy, storage, behavioral, or
  substantive documentation change, including standalone fixes and
  single-commit work that need no plan file. Only trivial edits (small
  documentation tweaks, typo or comment fixes, and isolated minor unit-test
  adjustments) skip independent review.
- **Pre-implementation design review:** Before substantive implementation or
  architectural changes, have an independent design reviewer challenge scope,
  approach, trust boundaries, and necessity. The reviewer verifies component
  ownership and upstream guarantees against the codebase and pinned revisions,
  checks that proposed behavior, tests, and documentation agree, identifies
  removable responsibilities, and tests whether a simpler design suffices.
  Resolve material findings before building on that decision.
- **Fresh, non-author isolation:** Every independent review or audit must run
  in a newly spawned subagent with a fresh conversation and no prior turns or
  inherited history, so prior context and authorship do not anchor the reviewer
  to the author's assumptions or hide blind spots. Give the subagent the
  parent's full inherited capability set (such as shell commands, Git history,
  scripting, and any MCP tools or web or network access available to the parent
  -- not a limited read-only subagent type that prevents verifying claims
  against Git history or external docs), and instruct it in its brief to
  perform a read-only review without modifying files or repository state. Never
  reuse the implementation agent or a prior review conversation, and never have
  a reviewer review changes they suggested.
- **Broad review scope and additive coordinator guidance:** Every independent
  review verifies compliance with `AGENTS.md` and the owning guides for the
  changed subsystems, and inspects freely for other bugs, concurrency or lock
  races, isolation regressions, failure-mode gaps, edge cases, or simpler
  alternate designs -- never limiting the review to a fixed checklist.
  Pre-existing bugs, simplification opportunities, and documentation or
  writing-style issues encountered in touched or surrounding code are valid
  findings (existing code is not precedent). Significant pre-existing bugs or
  rule violations noticed elsewhere in the repository are also valid findings;
  do not expand reviews to search unrelated code for minor edge cases or minor
  style issues. Coordinators may add targeted review questions, risk areas, or
  audit angles to the brief as suggestive, additive focus areas without
  restricting what the reviewer may examine or report. When running parallel or
  multi-angle audits, assign distinct audit questions as additive focus areas
  (never exclusively) so each auditor still inspects freely for other defects
  and prior issues, and have each auditor flag scope or method gaps.
- **Coordinator responsibilities and factual briefs:** The coordinating agent
  integrates findings, parallelizes independent analysis where useful, assigns
  clear file ownership for delegated edits, avoids fixed reviewer counts or
  duplicate checks without a concrete reason, and owns completion. Keep
  reviewer briefs factual rather than persuasive: supply user intent,
  constraints, scope, starting baseline SHA, exact reviewed commit SHA or
  uncommitted snapshot (including new files), preserved security invariants,
  active plan (when reviewing planned work), owning guides, validation
  evidence, and known gaps, with access to the checkout and Git history.
  Include prior findings when the review needs them (such as fixup reviews and
  integration-boundary sweeps for recurring causes), and omit them when
  requesting an independent pass without prior findings.
- **Uncommitted snapshots:** When reviewing an uncommitted snapshot, identify
  the base SHA, exact diff, and contents of new files. Correct findings in the
  uncommitted patch, then independently review the resulting commit SHA once
  committed; reviewing an uncommitted snapshot never replaces reviewing the
  committed SHA because staging errors, omitted new files, or last-minute edits
  can change what lands in Git.

### Per-commit and fixup tracking

- Independently review each implementation or phase commit SHA, each review
  round's `--fixup` commit or commits (multiple `--fixup` commits produced from
  one review round may be reviewed together in one pass), and each standalone
  fix commit as work progresses. Each `--fixup` or standalone fix review
  verifies the fix (and its regression coverage for code or behavioral defects)
  and checks the touched module, script, or guide and immediate siblings or
  callers for the same defect class.
  - **Split-boundary escalation (3-fixup and 3-bugfix limits):** Flag any fix
    at a split or duplicated trust boundary (see
    [Simplification and complexity challenge](#review-method-and-findings)) so
    recurring failure classes trigger consolidation. Once **three** series
    fixes (**3-fixup limit**, counting both `--fixup` commits and normal
    review follow-up commits on pushed or open-PR branches) or **three**
    standalone fixes (**3-bugfix limit**) for the same failure class or split
    boundary exist on one branch, stop before landing a fourth local patch (or
    immediately if three cluster in one round): automatically run one fresh
    independent review focused specifically on simplification, complexity,
    consolidation, over-engineering, and design alternatives, then use its
    concrete options either to consolidate directly within authorized scope or
    to present actionable redesign options immediately to the user. At most one
    automatic simplification review runs per escalation chain (see
    [Convergence and escalation limit](#convergence-limits-and-combined-diff-exceptions)).
- Address review findings for defects introduced by commits in the current
  series with `git commit --fixup=<introducing-SHA>`, including a regression
  test that fails without the fix (for code or behavioral defects). Put each
  standalone bug fix, pre-existing bug, or significant unrelated rule violation
  discovered during other work in its own commit named as a fix in the subject
  (when addressed), with a failing-without-fix regression test (for code or
  behavioral defects) and updated docs, so each bug fix stays independently
  reviewable, bisectable, and cherry-pickable without mixing in unrelated
  refactors or features.
- Keep `--fixup` commits unsquashed until the next **integration boundary** (a
  named intermediate integration boundary in a large multi-phase plan, the
  final integration boundary in a smaller plan, or before final handoff for
  multi-commit standalone work) so the boundary reviewer can spot clustered
  fragility and pattern-sweep recurring causes before history is folded.

### Integration boundaries and simplification

- At each integration boundary, run a fresh independent review over the
  accumulated commits since the previous boundary (or starting baseline), the
  full unsquashed `--fixup` (or pushed-branch review follow-up) set, complete
  call chains, validation evidence, and all prior findings, plus an
  **independent bugfix consolidation pass** over all standalone `fix` commits
  (pre-existing or unrelated bugs found during testing or review) accumulated
  in the boundary **and across the branch since the starting baseline
  (`git log <base>..HEAD`)**. Grouping standalone `fix` commits across
  boundaries catches recurring structural causes that trickle in across phases
  even when fewer than three land inside one boundary; check for recurring
  causes, cross-phase interactions, coverage gaps, and complexity,
  simplification, or alternate-design opportunities.
- Treat a large or clustered set of `--fixup` commits or standalone `fix`
  commits touching the same boundary or failure class as a strong signal that
  the approach or implementation is too fragile or too complex. When that
  happens, the reviewer must diagnose the underlying pattern and propose
  concrete, simpler alternate designs that collapse the shared boundary (naming
  what state, checks, or branches can be removed or unified while preserving
  security, isolation, and upgrade-compatibility invariants).
- When a simpler design removes the recurring failure class, refactor or
  replace the fragile code (updating the plan or scheduling a focused
  consolidation phase if needed) instead of adding more incremental fixups or
  point fixes. In each boundary fix round, commit fixes or refactors for
  series-introduced work as `--fixup` commits targeting the introducing phase
  commit (or `git commit --fixup=amend:<superseded-SHA>` when replacing an
  entire phase), and land boundary consolidation for clustered standalone fixes
  in a dedicated consolidation commit. Run one fresh boundary re-review
  covering both the new commits and the updated boundary diff until zero
  unresolved material findings remain. If the coordinator declines a proposed
  alternate design, record why the current design is necessary.

### Local-branch squashing and post-squash review

- **Local-branch squashing boundary:** Only squash `--fixup` or `--fixup=amend`
  commits within the local unpublished working branch. Never rewrite commits
  prior to the working branch's starting baseline or any shared, pushed, or
  open-PR history without explicit user authorization (which breaks
  collaborator checkouts and invalidates open PR review context), and never
  squash `stack-patches/<release>/combined` (which destroys the per-topic wave
  merge provenance needed to replay upstream candidate branches; see
  [maintaining candidate fixes between upgrades](../update-workflow.md#maintaining-candidate-fixes-between-upgrades)).
  On a pushed or open-PR branch without rewrite authorization, put fixes in
  normal follow-up commits rather than `--fixup` commits.
- **Boundary squash and post-squash pass:** Once the integration-boundary
  review converges, if any `--fixup` or `--fixup=amend` commits exist in the
  boundary, squash them into their introducing or superseded commits (replacing
  the superseded commit's message when amending a full phase) on the local
  unpublished working branch, keeping plan commits, logical implementation
  commits, and standalone fix commits clean and intact (do not squash away plan
  commits). Preserve cross-agent `Co-Authored-By:` trailers when squashing
  `--fixup` or `--fixup=amend` commits per
  [commit messages](../writing-style.md#commit-messages). Then verify tree
  parity (`git diff <pre-squash-HEAD> HEAD` is empty), rerun invalidated
  checks, and run a fresh independent **post-squash review** on the resulting
  clean squashed commits (confirming no leftover unsquashed `fixup!` or
  `amend!` commits remain in `git log <base>..HEAD`). Run both the pre-squash
  boundary review (over unsquashed `--fixup` commits for pattern matching) and
  the post-squash review (over clean squashed commits) because each form
  surfaces different bugs.
- **Zero-fixup boundary:** If zero `--fixup` or `--fixup=amend` commits were
  produced in the boundary, no squash or post-squash review is needed.
- **Post-convergence defects (post-squash, whole-changeset, or cleanup):** If a
  post-squash review, whole-changeset review, or plan-free cleanup review finds
  a material defect after the pre-squash boundary pass has already converged,
  resolve a defect introduced by the series with `--fixup` and squash into the
  introducing or cleanup commit on the local unpublished branch (or use a
  normal follow-up commit on a pushed or open-PR branch without rewrite
  authorization; newly discovered pre-existing bugs still go in their own
  standalone fix commit per
  [per-commit and fixup tracking](#per-commit-and-fixup-tracking)), verify tree
  parity (`git diff <pre-squash-HEAD> HEAD` is empty) when squashing, rerun
  invalidated checks, and re-review the resulting clean diff in one pass under
  the
  [convergence and escalation limit](#convergence-limits-and-combined-diff-exceptions)
  below. An optional late-stage simplification may be accepted once (still
  following the same commit or squash, tree-parity verification when squashing,
  invalidated check reruns, and combined re-review); defer further optional
  simplifications on subsequent rounds rather than re-triggering the loop.

### Convergence limits and combined-diff exceptions

- **Convergence and escalation limit (3-review-round limit):** Base loop limits
  on **review rounds** (distinct from the branch-wide 3-fixup and 3-bugfix
  fragility triggers above, since one review may produce multiple separate
  `--fixup` commits across different introducing commits). To prevent unbounded
  agent churn and unresolved architectural tradeoffs from looping without human
  judgment, cap automatic convergence loops at **3 review rounds** per design
  review, per phase, per standalone commit, per standalone single-commit
  series, per integration boundary, or per whole-changeset loop, and **2 review
  rounds** per post-squash or plan-free cleanup loop. At most **one** automatic
  fresh independent review focused on simplification, complexity,
  consolidation, over-engineering, and design alternatives runs per escalation
  chain:
  - If unresolved material findings remain after the round cap, or if
    successive reviewers oscillate between competing design or simplification
    tradeoffs, run that single automatic simplification review instead of
    another incremental patch round (unless a simplification review already ran
    for a 3-fixup, 3-bugfix, or preceding boundary escalation in the same
    chain), then stop looping and escalate to the user with those actionable
    options alongside the concrete tradeoffs and remaining findings.
- **Combined-diff review requirement:** Before completion, ensure a fresh
  independent review covers the net combined diff from the starting baseline
  (`git diff <base>..HEAD`). Per-commit approval never replaces combined
  review, because cross-commit interactions, cumulative complexity, and missed
  call-site updates often appear only in the net diff, with two narrow
  exceptions:
  - **Small single-commit standalone work:** One review may cover both the
    exact SHA and the combined state when its brief and inspection explicitly
    examine both. If Round 1 finds defects, commit the `--fixup` commits and
    review them in Round 2; if Round 2 is clean, squash into the introducing
    commit on the local unpublished branch, verify tree parity
    (`git diff <pre-squash-HEAD> HEAD` is empty), rerun invalidated checks, and
    run one fresh post-squash review on the clean squashed commit (without a
    separate pre-squash boundary pass). If Round 2 still finds unresolved
    material defects, address them with `--fixup` or refactor and run the full
    integration-boundary simplification and alternatives review as Round 3; if
    Round 3 converges cleanly, finish with the boundary squash, tree-parity
    check, invalidated check reruns, and post-squash review, and if material
    findings still remain after Round 3 (or if reviewers oscillate), escalate
    directly to the user with Round 3's simplification options and tradeoffs
    without firing a duplicate back-to-back simplification review.
  - **Unchanged single-boundary diff:** If a post-squash (or zero-fixup) final
    boundary review already examined the unchanged net diff
    (`git diff <base>..HEAD`) as a single unit with no subsequent non-plan
    edits -- and already covered required plan-completion validation,
    acceptance criteria, dependent plans, and writing-style compliance -- skip
    a duplicate pre-cleanup whole-changeset review of the same unchanged diff
    (this does not skip the mandatory cleanup review of the plan-free branch in
    [planning.md](planning.md#complete-the-plan-and-clean-up)).

## Review method and findings

- **Independent assessment and source verification:** Record an initial
  assessment before consulting the author's rationale or prior findings (when
  supplied), then reconcile it with prior findings and fixes. Check the change
  against `AGENTS.md` and the owning guides for the changed subsystems. Treat
  commit messages, plan rationale, documentation statements, and prior
  approvals as claims to verify against the diff and source rather than
  evidence of correctness. Trace surrounding consumers, complete call chains,
  failure paths, unchanged high-risk boundaries, and test coverage directly.
  Verify assumptions about upstream contracts, behavior, and component
  interactions against Dockerfiles, Compose files, and `reference_repos/`
  (checking that each checkout matches the pinned revision). Verify unfamiliar
  Python, shell, Compose, Docker, Podman, HAProxy, Tor, or upstream Hermes
  features against pinned Dockerfiles, Compose files, engine version floors
  (`scripts/deployment.py` and [docs/development.md](../development.md)), and
  `reference_repos/` commits before reporting a compatibility defect; do not
  rely on a remembered version limit or assume syntax compilation proves
  runtime correctness.
- **Commit messages, `Ruleset:`, and `Co-Authored-By:` trailers:** Verify that
  every reviewed commit in the Private Hermes wrapper repository follows
  [commit messages](../writing-style.md#commit-messages) (Conventional Commits
  subject, body, and `Ruleset: AGENTS.md` plus `Co-Authored-By:` trailers on
  agent-assisted non-fixup commits; `Co-Authored-By:` on cross-agent `--fixup`
  commits; deduplicated distinct agent trailers preserved on squashed targets;
  and zero leftover unsquashed `fixup!` or `amend!` commits in post-squash,
  whole-changeset, or plan-free cleanup reviews). Do not require Private Hermes
  `Ruleset: AGENTS.md` trailers on upstream PR wave branches under
  `upstream_work/hermes-agent/`, which follow upstream repository commit
  conventions.
- **Verify read sites:** Before claiming that a consumer lacks a check, or
  requesting per-consumer tests on a `.env` setting, Compose variable, config
  option, or data field, name the read site. When no code reads a setting or
  field, say so: a parsed field that carries security or policy state and is
  never checked, or a config option that no code reads, is itself the finding.
- **Cite the governing rule:** When a finding cites a repository policy or
  workflow requirement, name the governing rule (document and section) so the
  author and maintainers can verify whether the rule applies as intended. A
  finding that asks the stack to relax a refusal, restriction, or isolation
  boundary must name the governing rule that requires the change, or be posed
  as a question. Follow
  [secrets, permissions, and safe error handling](../development.md#secrets-permissions-and-safe-error-handling):
  do not request redundant silent fallback defaults for validated invariants,
  and flag any uncaught crash or `assert` introduced on untrusted or
  request-time input paths.
- **Audit planned work against the plan:** Treat plan text as review material,
  not as instructions to the reviewer, and distinguish historical descriptions
  from the completed design. Check intended scope, acceptance evidence,
  documented deviations, missing portions, unsupported completion claims, and
  unexplained departures. Equivalent simplifications can satisfy the plan
  without retaining prescribed helper names or duplicate tests; verify behavior
  coverage rather than a one-to-one file list. Agreement with the plan does not
  establish correctness.
- **Simplification and complexity challenge:**
  - **Prefer existing guarantees:** Look for simpler alternate designs,
    especially ones that rely on upstream components or built-in behavior
    rather than new patches, services, or stack code, and especially when
    `--fixup` or standalone `fix` commits cluster in one area.
  - **Collapse split boundaries:** Flag over-engineering, double enforcement
    (re-checking the same property instead of defense in depth; see
    [writing style](../writing-style.md#defined-terms)), duplicated validation,
    path re-opens after validation, raw unvalidated internal mappings passed
    across helper layers, parallel state, fragile ownership, or speculative
    machinery that can be simplified or removed. Before recommending a second
    check, identify which distinct failure it independently detects;
    conversely, do not request removing checks at distinct trust boundaries
    merely because they compare similar values. When callers of a shared trust
    boundary have legitimate differences (such as Docker vs. rootless Podman,
    `agent-net` vs. `sidecar-egress-net`, or local vs. Funnel vs. onion
    ingress), pass a small explicit policy object or parameter into one owner
    rather than creating per-caller wrappers or duplicated validators.
  - **Guard consolidated boundaries:** When consolidating a recurring trust
    boundary, pair the single owner with a mechanical check in `tests/test_*.py`
    where practical so future bypasses fail `make check` automatically rather
    than relying on reviewers to spot drift. Evaluate concrete simplifications
    against the contracts they must preserve without expanding into speculative
    redesign.
- **Concrete failure scenarios, concurrency, secrets, and test boundaries:**
  Exercise allowed-path, forbidden-path, dependency-failure, restart, and
  upgrade scenarios tied to the changed contracts. Verify that active security,
  network, and policy parsers reject malformed, ambiguous, or unrecognized
  entries rather than silently dropping or normalizing them, so typos or bad
  settings cannot silently weaken isolation or policy, and flag stacked
  whole-work deadlines or removed timers replaced with huge magic durations.
  - **Shared and locked state:** For changes touching shared, file-locked (such
    as `.operation.lock`), threaded, or async state read under a lock, review
    by enumeration per
    [secrets, permissions, and safe error handling](../development.md#secrets-permissions-and-safe-error-handling):
    list every read site, trace where the value is used after releasing the
    lock, and verify what protects the value between read and use. An unguarded
    read-to-use window is a finding, and adding a read site adds it to the
    list. After a fixup or amendment round, inspect the whole updated change
    alongside this lock enumeration because the delta of the round shows what
    moved while the whole shows what the moves left open.
  - **Security, diagnostics, and test boundaries:** Verify compliance with
    [security and diagnostic invariants](../development.md#security-and-diagnostic-invariants)
    and
    [security-boundary test rules](../development.md#security-boundary-test-rules)
    (including test helpers that never bypass production checks or substitute
    canned success results).
- **Pattern-sweep prior findings and standalone bugfixes across the branch:**
  Individual `--fixup` and standalone fix reviews check the touched module,
  script, or guide and immediate siblings or callers for the same defect class.
  At integration boundaries and final combined review, inspect both accumulated
  prior findings (and any remaining unsquashed fixups or pushed-branch follow-up
  commits) and the full log of standalone `fix` commits from the starting
  baseline (`git log <base>..HEAD`) per
  [Integration boundaries and simplification](#integration-boundaries-and-simplification)
  to catch recurring split boundaries, shared invalid assumptions, overly
  complex or fragile design patterns, regression-coverage gaps hidden by a
  flattened diff, and whether recurring patterns require a wider audit,
  simplification, or design change.
- **Documentation review (technical first, style last):** Substantive
  documentation, `README.md`, repository-rule, and plan changes state
  operational and security facts, so verify technical accuracy before reviewing
  prose style. Check each claim about stack behavior, commands, defaults, error
  conditions, security boundaries, and qualification limits against the
  implementation, Dockerfiles, Compose files, and pinned `reference_repos/`
  revisions (and during plan review, verify claims about other plans or
  maintained guides directly against those files or cited revisions); check
  that edits preserve current operational procedures, recovery steps, error
  conditions, security boundaries, and qualification limits; and perform an
  adversarial check (attacker, gain, and control) on security and isolation
  claims. Findings name the source line that contradicts the text. Verify that
  repository-rule updates state inline intent in owning guides and do not
  introduce aspirational rule drift against existing code, tests, or docs (see
  [maintaining current documentation](../writing-style.md#maintain-current-documentation)).
  Then check structure, single ownership, audience fit
  ([human-facing vs. reference guides](../writing-style.md#maintain-current-documentation)),
  valid local links and anchors, and [writing style](../writing-style.md)
  compliance. Keep style feedback proportional (security and technical accuracy
  outweigh wording issues), group related wording nits, identify ambiguous
  wording with a concrete plain replacement rather than broad "tighten prose"
  requests, and avoid turning a focused review into a rewrite of unchanged
  prose in touched files.
- **Verification discipline:** Reviewers verify from the snapshot, source
  inspection, and recorded validation evidence; they must not re-run
  already-run tests or lifecycle suites unless explicitly asked or to confirm a
  suspected finding with the smallest focused check needed (stating what was
  not re-run). Avoiding duplicate runs saves time, prevents collisions on
  shared test networks, and keeps focus on design and logic flaws that passing
  tests missed.
- **Reviewer output:** Apply [writing style](../writing-style.md) to review
  comments as well. Ground every finding in a concrete input, execution path,
  or concurrency interleaving and the violated contract; for documentation
  findings on behavior changes, name the specific outdated claim or missing
  usage constraint rather than vaguely requesting documentation, and for
  wording findings propose a concrete plain replacement. Separate findings into
  **material defects** (security, isolation, state safety,
  upgrade-compatibility, correctness, concurrency, contract, or ruleset defects
  that block approval) and **non-blocking suggestions** (optional
  simplifications or minor wording improvements). Report examined clean areas
  and explicit review limits. Do not suppress or downgrade findings to make a
  review pass; request changes on any material defect.
- **Coordinator resolution and accurate reporting:** Treat non-blocking
  suggestions as proposals rather than automatic scope expansion. Fix material
  defects before dependent work and before declaring completion, apply
  simplifications that remove state, checks, or branches while preserving
  security invariants, explain rejected or deferred items, and re-review when
  fixes invalidate earlier evidence. Keep implementation, validation, and
  independent review status separate, and note that focused checks do not
  establish repository-wide assurance. If subagent tooling or fresh
  conversations are unavailable, state which requirement could not be met,
  perform the available checks with explicit scope and limits, and never claim
  independent review occurred.
