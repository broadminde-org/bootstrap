# Merge upstream `origin/main` into local bootstrap working tree, keeping all local changes

Executor: implementation-capable agent ("gpt 6 sol"). All git mutations here are
explicitly authorized by the user for this task: `git stash push`, `git pull --ff-only`,
`git stash pop`. **Do NOT `git commit`, `git push`, or `git stash drop`.**

## Current state (verified 2026-10-27)

- Branch `main`, HEAD is an ancestor of `origin/main`; 2 commits behind, fast-forward possible.
- Incoming commits (already fetched):
  - `4887f04` fix: remove TMPDIR guidance from agent rule
  - `3f6b91a` fix: harden Kilo context set after review pass
- Local uncommitted tracked changes: 21 files (Playwright split into new step 39,
  docs updates, `caddy-route list` hardening, deletions of `RAG.md`/`certbot.md`/
  `fails.txt`/5 `_plans/*` docs moved to `_plans/done/`).
- Untracked local work (must survive untouched): `user/init.d/39-playwright/`,
  `user/init.d/60-caddy/tests/`, `docs/cluster.md`, `docs/caddy-conversions.md`,
  `docs/feedback-trace-host-context.md`, `_plans/done/*` moved copies, `.kilo/plans/*`.
- Files modified on BOTH sides (the only FF blockers): `README.md`, `docs/codemap.md`.
- The 5 locally deleted `_plans/*` files are also deleted upstream — compatible, no action.

## What the incoming commits do (context for merge decisions)

- `user/init.d/37-kilo-settings/`: add `default-skills.txt`, `managed-deny-patterns.txt`
  (53 deny patterns), `_config/kilo/rules/config-hygiene.md`; remove
  `_config/kilo/commands/standards.md`; expand `kilo.jsonc` with bare-form denials;
  `run.sh` gains default-skill manifest handling + tmpfiles 14-day prune of `~/.tmpdir`
  + deletion of retired `privilege-escalation.md` rule and `standards.md` command;
  migrator consumes the new pattern list; `kilo.json` pins `@playwright/mcp@0.0.83`.
- Policy model change: the `privilege-escalation` **semantic rule is retired**.
  Command denials are now described as the privilege policy ("elevated work is
  handed to the operator as manual commands").
- Reverts local HEAD wording in `_kilo/skills/webapp-testing/SKILL.md` back to the
  old "step 35-node installs Playwright" model (conflicts with local direction — see step 6).
- `user/sync-kilo-context.sh`: drops `go-shared-access` route and the
  `privilege-escalation.md` existence guard.
- Deletes ~3,900 lines of stale `_plans/` docs (incl. all previously committed `_plans/done/*`).

## Resolution policy (agreed with user)

1. **Keep every local uncommitted change.** Where both sides edited the same lines,
   combine both intents.
2. **Exception:** local doc sentences that describe the retired `privilege-escalation`
   semantic-rule model yield to upstream's denial-based wording (upstream is
   authoritative post-pull; the rule file is deleted by `run.sh` on re-run).
3. **Exception:** local codemap clause "including the short Playwright per-user
   provisioning rule" is dropped — no such file exists in
   `user/init.d/37-kilo-settings/_config/kilo/rules/` (only `image-build.md`,
   `session-economy.md`, `workspace-temp.md`). Report this to the user at the end.
4. Result stays **uncommitted** — same dirty state as now, plus merged content.

## Execution

### Step 1 — Safety backup

```bash
mkdir -p "$HOME/.tmpdir/bootstrap-merge-1793134981382"
cp README.md docs/codemap.md "$HOME/.tmpdir/bootstrap-merge-1793134981382/"
git status --short   # record expected post-merge file set
```

### Step 2 — Stash, pull, pop

```bash
git stash push -m "bootstrap local changes before upstream merge"
git pull --ff-only            # HEAD must become 3f6b91a; abort if not FF
git stash pop                 # expect conflicts in EXACTLY: README.md, docs/codemap.md
```

- Untracked files are not stashed and do not block the FF (incoming adds no
  colliding untracked paths).
- `stash pop` with conflicts keeps the stash entry — that is fine, leave it as a
  restore point and report `stash@{0}` at the end.
- If any OTHER file conflicts: stop, restore via `git checkout --theirs .` is NOT
  allowed; instead `git stash drop` is NOT allowed either — report and ask.

### Step 3 — Resolve `README.md`

One conflict hunk, at the `37-kilo-settings` idempotency bullet (~line 504).
Final text (combines local tmpdir sentence + 39-playwright bullet; drops the
retired "global privilege rule" sentence per policy item 2):

```markdown
- `37-kilo-settings` — updates managed agents, commands, rules, and skills with `sync_dir_preserve`; destination-only additions survive. It provisions private, user-owned `~/.tmpdir/` for agent scratch files across workspaces without changing the session-wide `TMPDIR`. `kilo.json` remains create-once with manual diff guidance. Existing `kilo.jsonc` files are automatically migrated only when their instructions and `permission.bash` structure is recognized: the helper preserves unrelated permissions, comments, indexing, formatting, and local customization, validates the effective configuration with `kilo config check`, and rolls back on failure. Unfamiliar or conflicting JSONC is rejected with manual-review guidance.
- `39-playwright` — requires `dev`; installs `@playwright/test` into the deploy user's default nvm Node version if absent and restores missing browser binaries in `~/.cache/ms-playwright` without privilege escalation. Disabling `dev` does not remove prior installs.
```

All other local README hunks (quick start `/opt/bootstrap`, `dev` capability row,
tree listing, `60-caddy` bullet) apply cleanly — do not touch them.

### Step 4 — Resolve `docs/codemap.md`

Two conflict regions. Everything else applies cleanly (mermaid diagrams, step
counts 17/16, capability table, bootstrap-access paragraph, Woodpecker
retirement, audit table — keep all local versions).

**Region A — user-tier step table (~lines 135-140).** Conflict spans the
`35-node` → `40-npx-skills` rows. Resolve to:

- `35-node` row: **local** version — `Installs nvm and pinned Node.js plus non-Playwright global npm packages.`
- `37-kilo-settings` row: local tmpdir clause + upstream policy sentence. Final:
  `Syncs global Kilo agents, commands, rules, skills, MCP configuration, permissions, and bootstrap \`.kilocodeignore\`; provisions private \`~/.tmpdir/\` for cross-workspace agent scratch files. It automatically migrates the recognized security-policy subset in existing JSONC, validates the effective configuration, and rolls back on failure. The managed bash command denials are the privilege policy for chat LLM sessions; elevated work is handed to the operator as manual commands.`
- `39-playwright` row: **keep local addition** verbatim.
- `40-npx-skills` row: **upstream** version — `Installs the configured general and UI engineering skills through \`npx skills\` for explicit agents.`

**Region B — "Step 37 loads …" prose paragraph (~lines 146-165).** Take the
**upstream version verbatim** (starts `Step 37 loads \`~/.config/kilo/rules/*.md\`
as always-on instructions. Managed`, ends `…not as a complete security sandbox.`).
This drops local's "including the short Playwright per-user provisioning rule"
clause (policy item 3 — the rule file does not exist) and the retired
"privilege-escalation policy / semantic rule is the primary policy" phrasing
(policy item 2).

### Step 5 — Consistency fix: `user/init.d/37-kilo-settings/_kilo/skills/webapp-testing/SKILL.md`

The incoming commits revert this skill to the old "35-node installs Playwright"
model, contradicting the local `39-playwright` step (untracked, kept) and every
local doc. Re-apply the 39-playwright wording as a **new uncommitted change**
(two replacements):

1. Replace:
   ```
   - User step `35-node` installs `@playwright/test` into the deploy user's
     default nvm Node tree (`~/.nvm/versions/node/v*/`) and Chromium, Firefox,
     and WebKit into that user's `~/.cache/ms-playwright`.
     Dev-gated root step `06-playwright-deps` installs the required system
     libraries.
   - On non-`dev` hosts the system-library step is skipped, but disabling a
     capability does not uninstall browsers or libraries from an earlier run.
   ```
   with:
   ```
   - On `dev` hosts, user step `39-playwright` installs `@playwright/test` into
     the deploy user's default nvm Node tree (`~/.nvm/versions/node/v*/`) and
     Chromium, Firefox, and WebKit into that user's `~/.cache/ms-playwright`.
     Root step `06-playwright-deps` installs the required system libraries.
   - On non-`dev` hosts these steps are skipped, but disabling a capability
     does not uninstall browsers or libraries from an earlier run.
   ```
2. Replace:
   ```
   - **Not provisioned for this user:** step `35-node` has not completed, and
     the executable/cache are absent.
   ```
   with:
   ```
   - **Not provisioned for this user:** `dev` is disabled or step `39-playwright`
     has not completed, and the executable/cache are absent.
   ```

### Step 6 — Validation (all must pass before reporting done)

```bash
git log --oneline -3                    # top commit is 3f6b91a
git diff --name-only --diff-filter=U    # empty: no unmerged paths remain
git status --short                      # same file set as recorded in step 1, plus SKILL.md
ls user/init.d/37-kilo-settings/default-skills.txt \
   user/init.d/37-kilo-settings/managed-deny-patterns.txt \
   user/init.d/37-kilo-settings/_config/kilo/rules/config-hygiene.md
test ! -e user/init.d/37-kilo-settings/_config/kilo/commands/standards.md
test -d user/init.d/39-playwright       # untracked step survived
grep -n "39-playwright" README.md docs/codemap.md    # hits in both
grep -n "semantic rule\|privilege-escalation" README.md docs/codemap.md   # no hits
grep -n "Playwright per-user provisioning rule" docs/codemap.md           # no hits
grep -n "35-node.*Playwright\|Playwright browsers" docs/codemap.md        # 35-node row clean
bash user/init.d/37-kilo-settings/tests/test-policy.sh                  # upstream policy test passes
```

Then `git diff --stat` and eyeball the full `git diff` once: confirm it contains
only the original local changes plus the step-5 skill edit, on top of `3f6b91a`.

## Explicitly out of scope

- No `git commit`, `git push`, `git stash drop`, branch surgery, or rebase.
- No provisioning runs (`init.sh`); no host changes.
- Not adding the (nonexistent) Playwright rule file — report the dropped clause
  so the user can decide whether to author `rules/playwright.md` later.
- Other incoming skill/command reverts (svelte-code-writer, audit.md, commit.md,
  ponytail, frontend-design removal) stand as upstream committed them.

## Final report must include

- Confirmation HEAD = `3f6b91a`, zero unmerged paths.
- The pre/post `git status --short` file sets (should differ only by SKILL.md).
- Note that `stash@{0}` was retained as a restore point.
- The dropped "Playwright per-user provisioning rule" clause (policy item 3).
- Backup location `$HOME/.tmpdir/bootstrap-merge-1793134981382/`.
