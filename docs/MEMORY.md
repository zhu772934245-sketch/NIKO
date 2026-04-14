# Project Memory

## Long-Term Rules
- Windows host (`C:\ai_worker`) is the production source of truth for scheduled business workflows.
- Mac mini is an auxiliary collector/sync node unless explicitly switched to active production duty.
- Prefer non-destructive cleanup: quarantine first, delete after explicit confirmation.
- Keep generated artifacts out of Git; keep source code, scripts, docs, and deployment config in Git.

## Operational Defaults
- Main workflow entry: `daily_workflow.py`.
- Main deployment entry: `deploy_to_server.bat` (Windows) / `deploy_to_server.sh` (Unix).
- Core service modules currently in use: `iwod_service.py`, `task_to_excel_safe.py`.

## Environment Notes
- Windows and Mac mini should use the same Git remote and branch policy.
- AI memory should be backed by repository docs (`docs/*.md`) rather than only local app caches.

## Update Rule
- Add only stable facts here.
- Put one-time incidents in `docs/HANDOVER.md` instead.

