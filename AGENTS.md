# AGENTS.md

This is the low-token entry point for agent development in this repository.

## yugan-agent fork

This repository now has two independent Python entry points. The new project requested
by the user is `src/yugan_agent/`, installed from the root `pyproject.toml`. Start with
`README.md` and `PLAN.md`, then read the relevant new source file and its test. Run
`pytest -q tests`, `ruff check src/yugan_agent tests examples`, and `uv build --wheel`
for new-package changes. The original upstream app remains under `yugan-agent/`.

The CAI-specific backlog and completion instructions below apply when modifying the
original `yugan-agent/` app or its upstream docs. Do not treat its backlog as the next
task for `yugan-agent`. For new-package status, follow the root README and PLAN.

## Read Order

1. For upstream CAI tasks, read `docs/NEXT_ACTIONS.zh-CN.md` first. For yugan-agent
   tasks, read the root `README.md` and `PLAN.md` first.
2. Read only the source file, test file, or doc section named by that task.
3. Use `docs/README.zh-CN.md` only as an index when the task is unclear.
4. `README.md` / `README.zh-CN.md` are long user manuals (TOC first). Do not read full `README*`, `CHANGELOG*`, or large roadmap docs cover-to-cover unless the task is docs, release, or planning.

## Current Source Of Truth

- Current next work: `docs/NEXT_ACTIONS.zh-CN.md`
- Developer TODO baseline: `docs/DEVELOPER_TODOS.zh-CN.md`
- Test TODO baseline: `docs/TEST_TODOS.zh-CN.md`
- Completed features changelog: `CHANGELOG.md` / `CHANGELOG.zh-CN.md`
- Full product roadmap: `docs/PRODUCT_ROADMAP_FULL.zh-CN.md`
- Current product roadmap: `docs/PRODUCT_ROADMAP_CURRENT.zh-CN.md`
- Full development plan: `docs/DEVELOPMENT_PLAN_FULL.zh-CN.md`
- Full test plan: `docs/TEST_PLAN_FULL.zh-CN.md`
- Product gap rationale: `docs/PRODUCT_GAP_ANALYSIS.zh-CN.md`
- Current capability snapshot: `docs/PRODUCT_PLAN.zh-CN.md`
- Historical completion evidence: `docs/COMPLETED_TASKS_ARCHIVE.zh-CN.md`
- Release history only: `CHANGELOG.md` / `CHANGELOG.zh-CN.md`

## Project Map

- `yugan-agent/src/cai_agent/__main__.py`: CLI command wiring and subcommands.
- `yugan-agent/src/cai_agent/tui.py`: Textual TUI, slash commands, model/status UI.
- `yugan-agent/src/cai_agent/config.py`: TOML/env settings and runtime configuration.
- `yugan-agent/src/cai_agent/context.py`: project context and git summary injection.
- `yugan-agent/src/cai_agent/doctor.py`: diagnostics and repair recommendations.
- `yugan-agent/src/cai_agent/feedback.py`: feedback reports, bundles, sanitization.
- `yugan-agent/src/cai_agent/command_registry.py`: command/template discovery.
- `yugan-agent/tests/`: pytest coverage; prefer narrow tests for narrow changes.
- `scripts/smoke_new_features.py`: main smoke check for user-visible features.

## Token Discipline

- Prefer `rg` and targeted reads over broad file scans.
- Read headings or tables first, then the relevant section.
- Summarize large docs into the working plan instead of copying them into prompts.
- Keep generated plans short and grounded in file paths plus verification commands.
- If context grows, compact after a milestone, a failed tool loop, or before switching tasks.

## NEXT_ACTIONS Freshness Rule

`docs/NEXT_ACTIONS.zh-CN.md` must be updated in the same change whenever:

- a task moves between `Now`, `Next`, `Blocked`, `Done`, `OOS`, or `Conditional`;
- a new priority is added to `DEVELOPER_TODOS.zh-CN.md` or `TEST_TODOS.zh-CN.md`, or a completed feature is written into `CHANGELOG.md` / `CHANGELOG.zh-CN.md`;
- a change updates product status, release notes, roadmap state, or acceptance evidence;
- a developer finishes work and leaves a different best next step for the next session.

Keep `NEXT_ACTIONS` short. Move detail to the full backlog docs and link it.

## Completion Protocol

When a task is actually finished, run verification, then run:

```powershell
uv run --project yugan-agent python scripts/finalize_task.py --task-id <ID> --summary "<what changed>" --verification "<command: PASS>"
```

This removes the task from `NEXT_ACTIONS` current work, appends completion evidence
to `COMPLETED_TASKS_ARCHIVE.zh-CN.md`, and writes a QA run note. Use `--push`
only after the working tree contains the intended files and tests passed.
