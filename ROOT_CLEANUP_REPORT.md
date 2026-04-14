# Root Cleanup Report (2026-04-13)

## Scope
- Mode: safe cleanup (`copy to quarantine`, no delete)
- Workspace: `C:\ai_worker`
- Quarantine target: `C:\ai_worker\quarantine\root_cleanup_20260413`

## Result Summary
- Attempted: 6 files
- Moved: 0
- Copied to quarantine: 6
- Kept original in root: 6

Reason: root-level files currently reject `Move-Item` with `Access to the path is denied`, so this run used a non-destructive fallback (copy only).

## File Actions
| File | Status | Reason | Quarantine Copy |
|---|---|---|---|
| `iwod_merged_service.py` | copied_kept_original | unused candidate | `quarantine/root_cleanup_20260413/scripts/iwod_merged_service.py` |
| `server_app_improved.py` | copied_kept_original | unused candidate | `quarantine/root_cleanup_20260413/scripts/server_app_improved.py` |
| `backfill_revenue_apr8_9.py` | copied_kept_original | one-off backfill | `quarantine/root_cleanup_20260413/scripts/backfill_revenue_apr8_9.py` |
| `backfill_task_business_dates.py` | copied_kept_original | one-off backfill | `quarantine/root_cleanup_20260413/scripts/backfill_task_business_dates.py` |
| `backfill_wjx_april.py` | copied_kept_original | one-off backfill | `quarantine/root_cleanup_20260413/scripts/backfill_wjx_april.py` |
| `logsimage_task_runner.log` | copied_kept_original | misplaced root log | `quarantine/root_cleanup_20260413/logs/logsimage_task_runner.log` |

## Notes
- Active scripts remain unchanged.
- Current production references still point to:
  - `iwod_service.py`
  - `task_to_excel_safe.py`
- `task_to_excel.py` remains as compatibility shim and was not touched.

## Next Step (Optional)
- If you want root to become clean immediately, we can do a second pass with elevated permissions to actually move these 6 originals out of root.
