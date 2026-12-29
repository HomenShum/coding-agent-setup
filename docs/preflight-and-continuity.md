# Preflight and continuity

The preflight answers one practical question: can the next person trust this
change enough to review it? It is separate from the publication validator,
which answers whether this repository is safe to make public.

## Seven layers

| Layer | Deterministic check |
|---|---|
| Shape/version | Recorded contract hash and version still match. |
| Silent failures | Configured source files contain no empty exception handlers. |
| Convention sync | Required canonical markers remain in their owning files. |
| Runtime | The running interpreter and required imports are observed. |
| Selftests | A bounded command proves every layer rejects a synthetic violation. |
| Visual proof | A required render command and artifacts pass, or a reasoned `not_applicable` decision exists. |
| Self-review | Seven answers exist and bind to the reviewed file digest. |

Run the example gate:

```bash
python scripts/agent_preflight.py --config templates/harness/preflight.json
```

The kit checkout uses `configured: true` and binds its own files and receipt.
The materialization sequence replaces that file with
`preflight.target.json`, whose empty target gate returns `NO_GATE` without
reading the kit receipt. A project owner must supply target-owned paths,
commands, visual disposition, and a newly generated self-review receipt; a
copied green result would be false evidence.

Exit `0` means every configured layer passed. Exit `1` means an observed
violation. Exit `2` means `NO_GATE`: configuration, runtime, or proof was
missing or unknown. Exit `2` is never promotable.

## Hooks remain disabled examples

`scripts/self_review_hook.py` handles checkpoint, resume, and stop events with
bounded JSON input and hashed repository state. It never stores prompts,
transcripts, credentials, or absolute workstation paths. Vendor examples live
under `templates/{codex,claude,cursor}` and remain inert until copied into an
active config after `templates/harness/hook-admission.json` is completed.

At pre-compaction the hook writes a small checkpoint. At session start it
returns that checkpoint as additional context. At stop it emits the seven
self-review questions once per bounded repository-content digest, capped at
five nudges for each retained session record. The local store retains at most
64 sessions and always preserves the record currently being updated; an old
evicted session is a new continuity window if it later returns. Cursor windows
use the stable `conversation_id`, not a per-generation identifier. Failed or
aborted Cursor stops and Claude stops with active background tasks or scheduled
jobs do not request another turn.

The digest reads complete content for at most 2,048 public files, 2,048 total
entries, 128 KiB per file, and 8 MiB overall. Crossing a limit or encountering
an unreadable public file is an error rather than a sampled digest. It includes
`.env.example`, so public configuration changes trigger review, while local
`.env.*` values, private instructions, and generated directories remain
redacted or excluded. A generated Claude worktree uses the event's nested
`cwd` only after Git proves the named worktree has the same common metadata as
the configured project; ordinary directories keep the configured root. Atomic
replacement prevents concurrent events from leaving partial state.

Hooks guide behavior but do not prove completion. The preflight and an
independent judge still inspect the actual diff and replay the named proof.

## Disposable exact-SHA landing proof (not production authorization)

For a multi-lane routine, the coordinator assigns separate feature and
performance candidates, records the base and exact candidate commit, and asks
a different reviewer to inspect that same revision. A failed, missing, stale,
or changed review is not permission to land. Preserve existing project
permissions, independent proof gates, and protected-branch/CI policy.

The offline scenario in [test_landing_queue_fixture.py](../tests/test_landing_queue_fixture.py)
complements the read-only branch-stack check and outcome ledger. It creates its
own temporary bare Git repository, with no remote or live project refs. Feature,
performance, and core lanes get independent fixture refs and distinct synthetic
builder/reviewer roles. The coordinator binds the review to both the exact base
and candidate SHA and keeps the receipt digest apart from the work; it replays
the observed direct-parent, changed-path, regular-file mode (100644), and
content checks before landing.
One fixture candidate at a time (never a mixed core change) lands through:

```text
git update-ref --no-deref refs/heads/landing-fixture <candidate> <expected-old-base>
```

The fixture forces two valid competing attempts to reach the actual Git
compare-and-swap. Exactly one succeeds; the loser cannot reuse its stale head
or review and must rebuild from the winning head and obtain a fresh review.
This tests atomic ref mutation, not force-pushing or bypassing a protected main
branch. While a larger coordination policy may allow up to three independent
small changes, this fixture admits **one** commit per operation and does not
prove batch bisection, hosted queue behavior, or cross-lane performance gains.

Run the real-Git disposable scenario from the kit root:

```bash
python -m unittest discover -s tests -p test_landing_queue_fixture.py -v
```

The roles and locally pinned digests are synthetic assertions, not
cryptographically authenticated reviewers or authorization to review, merge,
publish, or deploy a real project. A production queue still needs trusted
review identity, independently collected CI evidence, server-side protected
ref policy, durable recovery/observability, and separately authorized release
scope. The fixture does not install, activate, or schedule anything.

### Request recovery in the disposable fixture

The follow-up path records an immutable request envelope (request ID, exact
base/candidate and independent review digest) in a custom local receipt ref
pointing to a Git blob. A single `git update-ref --stdin --no-deref` transaction
prepares the expected-old target update and creates the previously absent
receipt ref together, then commits. The fixture checks rejection of a competing
transaction without leaving a loser receipt. The direct CAS example above
remains the earlier narrow proof.

If the caller is interrupted **after the transaction returns success**, replay
of the same request envelope reads the marker; it does not infer success from
head equality, require the now-lost in-memory review pin, or reset a later
landing. A mismatched request ID envelope is refused. The recorded commit and
current head are reported separately.

This exercises ordinary Git ref transaction admission and post-return
interruption, not process-kill/power-loss durability during Git's commit,
untrusted receipt writers, pending intent recovery, authenticated reviewers,
a production ledger, or network reconciliation. A trusted receipt writer
and retained exact caller envelope are fixture assumptions; missing or
inconsistent evidence stays unverified. No real project refs are accepted.
