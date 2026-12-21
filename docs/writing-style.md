# Documentation maintenance and writing style

These rules govern all maintained documentation, plans, commit messages, PR and
issue drafts, code comments, user-visible CLI and WebApp messages, and handoff
notes. Use this guide alongside [AGENTS.md](../AGENTS.md) and
[the independent review workflow](workflows/review.md).

## Maintain current documentation

- Maintained guides, component READMEs, and examples describe current behavior,
  support boundaries, and durable limits. Update the owning section in place
  and remove superseded claims.
  - Place each rule, caveat, and detail once in its owning section, integrated
    into the surrounding structure, and link from elsewhere (a brief safety
    reminder linking to the owning section is fine at the point of action).
  - Never append new topics to the bottom of a file or under an unrelated
    heading (appended addenda hide rules away from where readers look), never
    duplicate reference tables across two guides (copies silently drift when
    defaults change), and keep test notes in verification sections rather than
    operator setup sections. When a setting, default, policy, or contract
    changes, search across all maintained docs to remove every stale copy in
    the same change.
- Keep [README.md](../README.md) user-facing only: explain the stack, its
  components, the problems they solve, setup, everyday operation, and practical
  limits. Put implementation details, development procedures, and qualification
  evidence under `docs/` and link to them.
- Keep development journals, changelogs, dated probe narratives, review logs,
  "initially", "later", and "retested" histories, and retired plan phase or
  checkpoint codes out of permanent docs (and do not relocate them into archive
  or handoff files). Summarize testing contracts, boundaries, and entrypoints
  rather than narrating individual tests' internal mocks, fixtures, or
  assertion order; test internals churn frequently and obscure the stable
  contract being verified (test source files own their own mechanics). Execution
  chronology belongs in active plans; Git history preserves completed work.
  Keep active and deferred work and next actions clear; completed plans
  retained at the user's request stay marked as references.
- Preserve concise, attributable qualification status (version or source pin,
  platform, checks establishing the contract, missing coverage, and limits),
  and keep raw logs and reports in ignored private storage. Runtime sequencing,
  recovery procedures, version pins, upgrade steps, and submission provenance
  remain valid when they explain a current fact.
- When revising documentation, preserve current procedures, recovery steps,
  error conditions, security boundaries, and qualification limits while
  removing superseded or redundant detail.
  - When condensing prose, do not merge distinct `make` targets, Docker vs.
    rootless Podman behavior, or ingress and content modes into one generalized
    claim that blurs their differences. Keep every documented command runnable,
    including required flags or environment variables (such as
    `CONTAINER_ENGINE=podman`).
  - Verify factual claims against the implementation, Dockerfiles, Compose
    files, and pinned `reference_repos/` revisions.
  - Before renaming headings, changing exact diagnostic strings, or editing
    documented keys or code blocks, cross-check Markdown inbound links and any
    tests or scripts that assert on exact diagnostic strings or `.env` keys.
- Keep the user-facing name `x402_treazury`, not an endpoint-specific nickname,
  because the service owns multiple MCP research endpoints and wallet
  management.

## Writing style

- Write directly in plain English for human readers, using one meaning per word
  within a document or diagnostic, and be concrete at the reader's level of
  detail. State the behavior, setting, command, or failure mode directly rather
  than using vague shorthand, invented jargon, or bureaucratic pseudo-legal
  framing (for example, "the affected operation", "captured policy eligibility",
  "historical completion authority", "truthful current behavior", or "does not
  certify the candidate"). Say what the code does ("rejects the request", "does
  not fall back", "requires login"), reserving terms such as "authority",
  "claim", and "proof" for concrete security, financial, or protocol
  mechanisms. Use file paths, function names, and implementation details in
  commit bodies, code comments, and maintainer docs where they clarify the
  change, without turning prose into pseudocode.
- State what a feature does rather than piling up defensive negative
  disclaimers about what it does not do or does not prove. State a shared scope
  limit or qualification boundary once at the top of a document or section
  rather than repeating the same boilerplate caveat after every subsection or
  list item. Only add inline caveats that prevent a concrete misunderstanding
  or safety mistake.
- Keep internal process terms (qualification runs, replay branches, cleanup
  passes, or plan phases) out of user-facing docs, code comments, commit
  messages, and upstream PR and issue drafts. Keep opaque audit or review
  finding identifiers (for example, `F9`) out of permanent docs, user-facing
  docs, code comments, commit messages, and upstream PR and issue drafts,
  because they lose all meaning to operators and future maintainers once the
  review thread or plan is gone.
- Omit filler qualifiers (`"ordinary"`, `"applicable"`, `"disposable"`,
  `"harmless"`, `"affected"`, `"actual"`, `"deliberate"`, `"relevant"`,
  `"truthful"`, `"honest"`, `"usable"`, `"real"`) that add ambiguity without
  distinguishing concrete behavior. Use distinguishing adjectives (`"selected"`,
  `"configured"`, `"native"`, `"existing"`, `"matching"`, `"explicit"`,
  `"saved"`, `"current"`, `"retained"`) only when they separate two concrete
  cases in context (for example, a `configured` `.env` setting vs. a built-in
  default, `native` Linux Docker vs. Docker Desktop, or `saved` credentials vs.
  a freshly generated secret).
- Write complete, grammatical sentences with articles (`a`, `an`, `the`) and
  clear active subjects. Avoid clipped telegram-style prose, dangling modifiers
  (write "HAProxy rejects the request rather than falling back to direct
  access", not "the request is rejected rather than falling back to direct
  access"), and `+` used as a prose conjunction (write `and` or `with`).
- Do not stack nouns or modifiers into dense noun-chains (such as "shared-
  namespace owner recovery qualification check" or "managed startup policy
  enforcement") that obscure which word modifies which; break them into clear
  subject-verb clauses.
- Do not pack multiple concepts into slash-joined compounds (such as
  "identity/mount/profile/cwd restoration", "policy/credential/storage
  validation", or "host/VM", "auth/consent", "outage/recovery") that blur
  whether items are alternatives, combinations, or separate failure modes.
  Spell out separate items with commas and conjunctions, or split them into
  bullets. Reserve slashes for file paths, URLs, `owner/repo` names, and
  standard protocol or identifier forms such as `HTTP(S)`, `UID/GID`, or
  `IPv4/IPv6`.
- Keep paragraphs short (generally 1-4 sentences, one idea per paragraph) and
  keep Markdown table cells concise as rendered (a short phrase, 1-2 sentences,
  or 1-4 primary links per index cell -- never multi-paragraph blocks of text).
  Break multi-part details, options, and edge cases into headings, tables, or
  bulleted lists with clear lead-ins.
- Always use the Oxford (serial) comma (`a, b, and c`) to prevent grouping
  ambiguity in technical lists.
- Use plain ASCII punctuation and symbols instead of Unicode special
  characters so copy-pasted commands, diffs, grep searches, and terminals stay
  predictable without smart-quote or lookalike breakage. Avoid curly quotes, em
  and en dashes, ellipses, arrows, multiplication signs, box-drawing
  characters, and decorative symbols; use ASCII equivalents such as `"`, `'`,
  `-`, `--`, `...`, `->`, `x`, and ASCII diagrams instead. Exceptions are
  non-English text, English loanwords that keep their diacritics (such as
  "protégé"), and verbatim quotes of external text or UI literals.
- Enforce clear tense boundaries so readers can distinguish live behavior from
  historical states:
  - Maintained docs, READMEs, and code comments describe **current** behavior
    in present tense. Do not narrate prior code states, how the code evolved,
    or investigation chronology (concrete upgrade or migration steps and
    factual provenance such as version pins or submission dates remain valid
    where they help readers).
  - Commit messages and PR descriptions state the prior bug or limitation in
    **past tense** and the new behavior or fix in **present tense** (for
    substantial bugs or limitations, use two body paragraphs: the prior problem
    in past tense, then the fix in present tense; optional for routine doc or
    plan updates). Never describe both the old broken state and the new state
    in present tense.

## Metaphors and imprecise words

A metaphor is allowed when it is the externally defined name of a concept that
a reader can look up outside this project (for example, `trust boundary` or
`handshake`). Test: could it be the title of a section in a reference book
about the subject? Do not use a metaphor when it decorates a concept that
already has a plain name.

Replace a metaphor or vague word when any of these holds:

1. **A plain word has the same meaning:** Code is not `wired`; it is connected,
   invoked, enabled, or configured -- use the word that states what happens.
   You do not `hit` an endpoint; you send a request to it.
2. **The word rates the code instead of describing it:** A `sanity check` says
   how much the author trusts the check, not what it checks. Words like
   `quick`, `simple`, and `best` fail the same way (use concrete comparisons
   or state what the check does).
3. **The word is less exact than the thing it names:** `byte-level surgery` does
   not say which bytes change. A `generous` timeout does not say how long or
   what boundary it protects.
4. **The word is borrowed jargon when a common word means the same thing:** A
   `gloss` is a definition. A `corpus` is a set of files.

An approved term can still be wrong in context. Use it only where its
definition holds, and check [Approved terms](#approved-terms) before replacing
a word.

## Target writing style examples

- Avoid: "Explicit configuration of the selected ingress/inference settings
  does not invalidate existing saved wallet credentials or rerun native
  startup/bootstrap validation."
  Prefer: "Changing ingress or inference settings preserves wallet credentials
  and skips setup."
- Avoid: "Process-local inert values satisfy unused ingress/inference
  interpolation without mutating actual operator files or running the affected
  operation."
  Prefer: "Maintenance commands substitute placeholder values for unused
  ingress and inference variables in memory, leaving `.env` and running
  containers unchanged."
- Avoid: "Ordinary serving schedules independent refill opportunities per
  group; explicit bootstrap retains prompt allocation of its captured claims."
  Prefer: "During normal operation, each wallet group schedules refills
  independently, while bootstrap funds its initial wallet immediately."

## Approved terms

Use these terms with their defined meanings so security, isolation, and
operational claims stay unambiguous:

### Project and stack

- `fail-closed`, `fail closed` -- reject or block an operation when validation
  or a required dependency cannot complete, without falling back to a weaker
  transport or policy.
- `SSH executor` -- the isolated execution container (`executor`) that runs
  model and subagent commands over SSH without agent state, provider keys, or
  wallet mounts.
- `transparent Tor gateway` -- the `tor` network gateway that routes public TCP
  and DNS traffic from Hermes and the SSH executor through Tor while denying
  direct Internet and default private-network egress.
- `x402_treazury` -- the paid research MCP service and wallet manager. Use this
  name rather than an endpoint-specific nickname.

### Security

- `trust root` -- the root of a verification chain. Use it instead of
  `trust anchor`.
- `TOFU` -- Trust On First Use (as in SSH host-key pinning and RFC 7435): an
  operator decision to pin an observed key, signer, or measurement without an
  existing trusted reference.
- `trust boundary` -- the line separating code, data, or network namespaces
  with different privileges or verification guarantees.
- `attack surface` -- the set of entry points an attacker can reach.
- `defense in depth` -- a check of a different kind that still enforces
  security when another check or component fails (for example, firewall egress
  rules backing up application-level proxy settings). Not `double enforcement`
  -- re-checking the same property in a second place, which drifts from the
  first check and duplicates ownership. Check each property in one place with
  clear ownership, then rely on it as an invariant downstream.
- `cache poisoning` -- writing an attacker-chosen value into a cache that other
  requests read.
- `security theater` -- a measure that gives the appearance of security without
  providing security. Use it only where the measure has no effect; describe a
  measure that helps an attacker directly.

### Systems and protocols

- `source of truth` -- the single authoritative location for a piece of data.
- `fast path`, `slow path` -- the branch taken when a cache or precondition is
  satisfied, and the branch taken when it is not.
- `happy path` -- the execution path where no error branch is taken.
- `thundering herd` -- many waiters proceeding at once when one shared result
  expires or becomes ready.
- `fan out` -- starting one unit of work per item concurrently.
- `thrashing` -- repeated eviction and refetch of the same cache entry.
- `stale`, `fresh` -- in caching and derived-data contexts, outside or inside a
  validity window.
- `graceful shutdown`, `drain`, `in-flight` -- stop accepting new requests or
  connections, then finish work already started.
- `handshake` -- the TLS or SSH protocol negotiation exchange.
- `magic bytes` -- the leading bytes that identify a file format.

### Adding a term

Show that the term is an established name under
[Metaphors and imprecise words](#metaphors-and-imprecise-words): it has a
definition shared outside this project (or names a core Private Hermes
component), a reader can look it up, and no plain word carries the same
meaning. Add it to this section in the same change that first uses it, so the
reviewer decides both together.
