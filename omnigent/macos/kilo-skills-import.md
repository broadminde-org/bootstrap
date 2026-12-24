# Kilo Skills Import into Omnigent

> Dated disclaimer (2026-12-24): The content below is preserved historical Mac
> evidence from December 10/17, not current bootstrap compatibility guidance.
> The present bootstrap skill set includes `image-build`; the historical claim
> that it has no skill does not describe that set. Kilo-specific wording and
> referenced rules must be reviewed against the actual Omnigent harness and
> permissions, not assumed cosmetic or inapplicable. Current skill discovery,
> instruction loading, and Omnigent compatibility remain unqualified; see
> `../coding-agent-rollout.md` and
> `../../.kilo/plans/harness-friendly-decision-flow.md`.

## Scope and Status

Documented December 17, 2026. The import was performed December 10, 2026 on
the Mac host (`~/.omnigent`, Omnigent with Azure AI provider, default model
`gpt-6.1-sol`). All 11 skills from `~/.kilo/skills/` were symlinked into
Omnigent's Codex skills directory. Every symlink was verified to resolve, and
the two skills with companion directories had those directories verified
reachable through the links.

Whether Omnigent discovers skills mid-session or only at session start was not
verified. A running session that does not see the imported skills should be
restarted before concluding anything is wrong.

## Location and Mechanism

Omnigent's Codex harness scans a plain skills directory:

```text
~/.omnigent/codex-native/ac350e2d7460a34ec4ba573e18cc1e80/codex-home/skills/
```

The `ac350e2d7460a34ec4ba573e18cc1e80` component is an instance identifier
whose stability across upgrades or reinstalls was not verified. If the skills
directory appears empty after an Omnigent upgrade, check whether this path
changed and re-create the symlinks.

Skills are added by dropping a directory or symlink into that folder. The
pre-existing setup already used symlinks — 8 pointing to `~/.agents/skills/`
and 2 to the Omnigent package resources — so the Kilo import follows the same
pattern:

```sh
SKILLS_DIR=~/.omnigent/codex-native/ac350e2d7460a34ec4ba573e18cc1e80/codex-home/skills
for d in ~/.kilo/skills/*/; do
  ln -sfn "${d%/}" "$SKILLS_DIR/$(basename "$d")"
done
```

Symlinks (rather than copies) keep `~/.kilo/skills/` as the single source of
truth: edits propagate to both Kilo and Omnigent with nothing to sync. Two
skills ship companion directories — `webapp-testing/scripts` and
`gpt-6-sol-execution-plans/references` + `assets` — which a `SKILL.md`-only
copy would have broken; directory symlinks preserve them.

## Imported Skills

No name collisions with the 10 skills already present. Skills load only when
their frontmatter description matches the task, so host-specific entries are
inert until relevant.

| Skill | Category | Notes |
|---|---|---|
| `debug-with-logs` | Universal | Evidence-first debugging discipline |
| `package-version-lookup` | Universal | Registry ground truth; cross-referenced by `go` |
| `ponytail` | Universal | Minimal-solution mode |
| `python` | Universal | Python engineering standards |
| `webapp-testing` | Universal | Has `scripts/`; needs directory symlink |
| `gpt-6-sol-execution-plans` | Universal | Fits Omnigent's `gpt-6.1-sol` default; self-gates against false triggers; has `references/` + `assets/` |
| `go` | ee/host | Go standards; org shared-first policy dormant elsewhere |
| `air` | ee/host | Host dev-runner facts for Go live reload |
| `init-d` | ee/host | init.sh + init.d/ provisioning pattern |
| `go-shared-access` | ee/host | broadminde-org go-shared read-only route |
| `frontend-shared-access` | ee/host | broadminde-org frontend-shared read-only route |

## Caveats

- Some skills contain Kilo-flavored wording (for example, "the active Kilo
  model"). This is cosmetic and does not affect behavior under Codex.
- The Kilo ruleset in `~/.config/kilo/rules/` was not imported; Omnigent has
  no equivalent rules directory in this configuration. Rules referenced by
  those files (for example `image-build`, which has no skill under
  `~/.kilo/skills/`) were therefore not applicable to this import.
- Removal is `rm` of the individual symlinks in the skills directory; the
  source skills under `~/.kilo/skills/` are untouched by either import or
  removal.
