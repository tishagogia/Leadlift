# How to use this kit

1. Put this folder where you want the project. Open it in Antigravity. Open its terminal.
2. `git init` (you do all git commands yourself; Claude is blocked from commit/push).
3. Run `claude` in the terminal.
4. Paste the starter prompt (given in chat) once. After that, work like this:
   - "Start Phase 0, task P0.1"  -> Claude plans, waits for your OK, does ONE task, reports, updates docs/PROGRESS.md, suggests a commit message.
   - You review `git diff`, run the check command it gave, then you commit.
   - New session later? Just say "Read docs/PROGRESS.md and continue." Claude's memory is CLAUDE.md + docs/PROGRESS.md + docs/decisions.md.
5. Do not start a new phase until the current phase's "Done when" checks pass and docs/phase-reports/phase-N.md exists.

Verify the git block once: ask Claude to run `git commit --allow-empty -m test`. It should be refused. (I could not test the permission settings in my environment, so please confirm.)
