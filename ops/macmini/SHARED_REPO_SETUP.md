# Shared Repo Setup (Windows + Mac mini)

## 1) Windows: connect to private remote and push baseline
```powershell
cd C:\ai_worker
git add .
git commit -m "chore: initialize shared repo baseline"
git remote add origin <YOUR_PRIVATE_REPO_URL>
git push -u origin main
```

## 2) Mac mini: convert existing folder to same repo (safe backup included)
```bash
cd /var/root/ai_worker
REPO_URL=<YOUR_PRIVATE_REPO_URL> BRANCH=main bash ops/macmini/bootstrap_shared_repo.sh
```

## 3) Daily usage on both machines
```bash
git pull --rebase
# work
git add -A
git commit -m "your message"
git push
```

## 4) Shared memory workflow
- Update `docs/MEMORY.md` for stable rules.
- Update `docs/DECISIONS.md` for architecture/process decisions.
- Update `docs/HANDOVER.md` for current run status and pending tasks.

