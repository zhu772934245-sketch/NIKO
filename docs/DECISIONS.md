# Architecture Decisions

## 2026-04-13 - Cross-Machine Project Unification
- Status: accepted
- Decision: unify Windows host and Mac mini around one shared Git repository.
- Why:
  - Reduce drift between machines.
  - Make handover/audit easier.
  - Keep AI context durable through tracked docs.
- Consequences:
  - Both machines must follow `pull -> work -> commit -> push`.
  - Runtime outputs/logs remain untracked via `.gitignore`.
  - Shared memory moves to `docs/` files in repo.

## 2026-04-13 - Memory Strategy
- Status: accepted
- Decision: repository-backed memory (`docs/MEMORY.md`, `docs/DECISIONS.md`, `docs/HANDOVER.md`) is the primary long-term memory store.
- Why:
  - Local tool caches (`~/.claude`, `~/.codex`) are machine-specific and fragile.
  - Repo docs are diffable, reviewable, and portable.
- Consequences:
  - Important context must be written into docs, not only chat history.

