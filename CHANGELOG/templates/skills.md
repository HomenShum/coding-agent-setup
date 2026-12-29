# Skill template changelog

## 2026-09-04 — Establish one portable canonical skill tree

- Commit: uncommitted local change; publication is blocked by the current
  reachable-history privacy gate until a clean fresh history or separately
  authorized rewrite is reviewed.
- User outcome: Codex and Cursor can consume the canonical project skills
  directly while Claude Code receives a digest-checked copy with visible drift
  and removal behavior.
- Source: Agent Skills plus current host-specific skill documentation.
- Files: `templates/project/.agents/skills/`, `sources/skills.json`, and
  `scripts/sync_skills.py`.
- Verification: manifest parity, fresh copy, idempotent copy, divergence
  refusal, explicit replacement, safe removal, extra-target detection,
  nested-symlink rejection, bounded skill/file/directory discovery, sixteen
  parsed execution contracts, and valid/invalid receipt scenarios.
- Repair: make every advertised receipt-validator invocation complete and
  parameterized with explicit contract and receipt arguments, then execute the
  advertised argv in a scenario.
- Caveats: project-specific skills still require their own source and license
  review.

## 2026-12-29 — Validate the entire skill mirror batch before copying

- Candidate only: the canonical/local installed skill trees are unchanged.
- User outcome: a 77-file skill can enter the portable mirror without silently
  leaving an earlier valid skill copied when a later entry exceeds a cap or
  has a detectable divergent target.
- Source: observed skill file-count ceiling and late-conflict partial sync.
- Files: `scripts/sync_skills.py`, skill synchronization scenarios in
  `tests/test_agent_stack_scenarios.py`, and `docs/skills-plugins-hooks.md`.
- Verification: disposable exact-byte 77-file copy/check and no-target-write
  controls for late conflicts, links, source/target caps and mutation during
  preflight; existing idempotence, preservation and rollback scenarios retained.
- Limits: one bounded read-only plan preflight and recheck, not transactional
  batch rollback or concurrent-writer isolation. No forces or real host
  operations are required for the new successful path.

## 2026-12-29 — Keep an admitted mirror inside the next check budget

- Reject a projected mirror larger than the shared source/target budget before
  any writes, even when all destinations are initially missing.
- Regression: 11 source bytes at a 20-byte combined cap fails without mkdir;
  exactly 10 bytes copies, checks and repeats unchanged.
