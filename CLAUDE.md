# CLAUDE.md

Guidance for Claude Code working in this repository. Paragraphs here, like PR text, end without a trailing period

## This fork

This is `519lab/unlitelm`, published as UnLiteLM: a fork of BerriAI's LiteLLM with its own releases, not upstream. Fork work is the commits after upstream commit `38f2e023f1` (`git log 38f2e023f1..develop`). The fork's remote is `origin` in a plain clone and `fork` in a clone whose `origin` is upstream; `upstream` (BerriAI) is fetch-only. Never open anything against `BerriAI/litellm`, and never target upstream's `litellm_internal_staging` or `litellm_oss_daily_*` branches

`develop` is the default branch and the base for every PR. `main` is what the live deployment runs and changes only through the `develop` -> `main` promotion PR that `.github/workflows/promote.yml` opens once every CI gate passes on the `develop` tip. That PR is not approval: the maintainer merges it with a merge commit, never a squash, and `.github/workflows/release.yml` then tags the changelog's top version on `main` and publishes the GitHub release, so never tag by hand. Releases have their own semantic versions (`v2.0.0` onward); `pyproject.toml` keeps the upstream base version

What the fork adds over upstream is listed in `CHANGELOG.md`; `INNOVATIONS.md` ranks proposals and `DEMO.md` has per-feature verification steps. Enterprise license gates are stripped in `litellm/proxy/auth/litellm_license.py` and the dashboard's `src/app/(dashboard)/layout.tsx` and `src/contexts/AuthContext.tsx` (where `premiumUser` defaults to true), so don't assume upstream licensing behavior

Machine-specific deployment details (checkout layout, ports, deploy commands) stay in an untracked `CLAUDE.local.md`, which `.gitignore` excludes

## Branches, commits and PRs

A ruleset on `develop` and `main` rejects direct pushes, so every change goes through a short-lived branch off `develop` and a PR into `develop`. Commit fixes that belong to an open PR onto that PR's branch. A separate stacked branch is only for an unrelated change discovered along the way

Commits must use the account's GitHub noreply address; GitHub rejects pushes that expose a private email. A fresh clone does not carry it, so before the first commit set it with `git config --local user.email "$(gh api user --jq '"\(.id)+\(.login)@users.noreply.github.com"')"` and never override it afterwards

Every commit message and PR title follows Conventional Commits 1.0.0: `<type>(<scope>)!: <description>`, with the types `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore` and `revert` (the list `.github/workflows/conventional-commits.yml` and `.githooks/commit-msg` accept). Start the description lowercase with no trailing period; an optional body and git-trailer footers (`Refs: #123`) each follow a blank line; mark breaking changes with `!` or a `BREAKING CHANGE:` footer. CI checks only the PR title, but PRs merge with a merge commit, so every commit lands on `develop` as written

PR bodies fill in the 519lab organization template (Summary, Changes, Verification, Post-merge), served from `519lab/.github` along with the issue forms, code of conduct and contributing defaults. `SECURITY.md` is the fork's own. Close the tracking issue with `Closes #N`, and keep the PR description in sync as commits are added

When the work is done (tests pass, docs and changelog updated), commit, push and open the PR without asking. Never merge it

Every change with an externally observable effect gets an entry under `## [Unreleased]` in `CHANGELOG.md` (Added / Changed / Fixed / Docs), written for someone reading `develop` before a promotion and naming the issue number. Dependency updates (`build(deps): ...`, `chore(deps): ...`) need no entry; the `version` job writes a `### Dependencies` one for each, except those that only touch `.github/` or the paths in its `dependency-ignore` input. Never roll entries into a version heading by hand: after CI passes on `develop`, the `version` job in `promote.yml` opens a `chore(release): roll changelog into X.Y.Z` PR from `chore/roll-changelog` (the shared workflow owns it; never push to it), and the promotion PR opens only after it merges. The bump comes from the entries: a `- BREAKING: ...` entry is major, any `### Added` entry minor, anything else a patch. A hand-edited, unreleased version heading on `develop` is kept as long as it is higher than what the entries would produce

Public text (PRs, issues, comments, commit messages, docs) is written to read naturally: no emojis, no em dashes (use `;` or `.`), no "it's not X, it's Y" constructions, no `→` (use `->` if an arrow is needed), prose rather than bullet lists unless a list is clearly the right shape, and no trailing period at the end of a paragraph

The repo is public, so never put a person's name in code, commits, PRs or issues, the maintainer's included, and never name a customer or who asked for a change; say "a user" or "the customer". Identifiers the tooling needs, such as repository paths in `uses:` lines and the commit noreply address, are not names in this sense

## Verification

Proof of fix is what an end user would see, never `pytest` output. Run a proxy from the `develop` checkout on port 4000 with its own config and Postgres, separate from the live service (never start a second proxy against the live deployment's database, because startup can run migrations): `python litellm/proxy/proxy_cli.py --config litellm/proxy/dev_config.yaml --detailed_debug --reload --use_v2_migration_resolver 2>&1 | tee litellm.log`. Then show plain `curl` commands (or a short bash loop) and their output, not a Python script. Hit a real model, not a mock: a hosted provider when the behavior is provider-specific, or a local llama.cpp server through a dev config model entry when it isn't. For UI changes, list the URLs (e.g. `http://localhost:4000/ui/?page=logs`), clicks and inputs as ordered steps for the maintainer to screenshot after the PR opens. After a deploy to `main`, re-run the same curl against the live deployment as the final confirmation. Without a PR, the commands and their output in the final message are the proof

Values in `.env` may be used for API keys, but never echo them into the conversation, commit them, or put them in issues or PRs

## Code

Don't assume existing code is correct or idiomatic; much of it isn't. Speak up when something looks wrong, and don't copy a bad pattern into new code. Priorities, in order: correct, secure, performant, readable, easy to change, modern

Conventions for new or changed code (a three-line fix in a legacy file doesn't call for a drive-by refactor):

- Composition over inheritance, dependency injection over monkeypatching
- Early returns over nesting
- Model failures as values; one function (e.g. `raise_public`) maps the error union to the existing public exception contracts with an exhaustive `match` and `assert_never`
- No mutation or reassignment; prefer tuples, `frozenset`s and `@dataclass(frozen=True, slots=True)`
- Fully typed: no `Any`, bare `dict`, or `dict[str, Any]`. Validate untyped input in the caller with Pydantic (a model or `TypeAdapter`) and pass the typed value in, rather than spreading `Any`
- Tagged unions with `match`
- No god files or objects, and no file sprawl
- Use the official SDK or a library where one exists; otherwise follow industry standards rather than inventing local ones
- When logic branches on API surface (chat completions vs Anthropic Messages vs Responses), reuse or extend the shared helpers in `litellm_core_utils/prompt_templates/factory.py` instead of re-detecting the format in each module

Keep code comments few and on topic: explain why, not what, and never narrate the change. Python's max line length is 120

Write the minimum code that solves the problem: no speculative features, configurability or single-use abstractions, and no handling for impossible cases. State assumptions, and when a request is ambiguous or a simpler approach exists, say so before building

Lint gates: `LIT001`..`LIT009` come from `scripts/check_type_discipline.py` and `scripts/ruff_strict_gate.py`, budgeted by `ruff-strict-budget.json`, `type-discipline-budget.json` and `basedpyright-code-budget.json`; `ruff.toml` is the baseline and `ruff-strict.toml` the budgeted strict set. On a LIT001/LIT002 failure, rewrite immutably (comprehensions or generators wrapped in `tuple()` / `frozenset()`) rather than reaching for `# mutable-ok`, which needs a real reason if it is ever used. Every suppression names the exact rule and a reason, e.g. `# pyright: ignore[reportArgumentType]  # stubs lack async overload`; `# type: ignore` is banned (LIT009) and does nothing, since `pyrightconfig.json` sets `enableTypeIgnoreComments` to false. After fixing budgeted violations, run `make lint-budget-update` on a working tree holding exactly those fixes and commit the lowered limits

CI supply chain: never pipe a remote script into a shell; download to a file, verify its SHA-256 (the provider's `.sha256` sidecar when there is one), then install. Pin every external tool and action to an exact version or commit

When choosing or referencing a model, use the latest in its family unless told otherwise; treat training knowledge and existing configs as stale and check `model_prices_and_context_window.json` or the web

## Tests

Tests must fail when the feature is broken or the bug returns, and pass only when it works; a test that can't fail is worse than none. One focused regression test beats many shallow ones. Inject dependencies rather than monkeypatching class attributes

`tests/test_litellm/` mirrors `litellm/` (see `tests/test_litellm/readme.md`). Match the existing test file name in the directory you touch; for a bug fix, extend the mapped file, and only create a new file for a new module that has none. CI does not discover tests: each `.github/workflows/test-unit-*.yml` job passes an explicit `test-path` list, and `tests/test_litellm/test_ci_test_paths.py` fails until a new test directory is added to one. End-to-end tests live in `tests/e2e/` and follow `tests/e2e/CLAUDE.md`

Never run the full suite locally (`make test-unit`, `pytest tests/test_litellm`, or any whole-directory run): its xdist workers each import all of litellm and get OOM-killed. Run the test files mapped to what you changed and leave the rest to CI's sharded jobs

Before each commit, run the mapped tests, then `make pre-commit`, and fix everything it reports. It checks only what is staged (backend lint for `litellm/`, frontend for `ui/`), so stage what you mean to commit. If it regenerates the dashboard's `src/lib/http/schema.d.ts`, stage that and re-run it. It diffs against `$(LINT_BASE_REMOTE)/$(LINT_BASE_BRANCH)` (`origin/develop` by default); in a clone where the fork remote is `fork`, export `LINT_BASE_REMOTE=fork` first. If basedpyright runs out of Node heap, re-run it alone with `NODE_OPTIONS=--max-old-space-size=8192 make LINT_DEP_INSTALL= LINT_DEP_BASE= lint-basedpyright`

## Commands

On a fresh clone or worktree, run `make bootstrap` first (uv sync, Prisma client, dashboard `npm ci`, git hooks, and `.env` from the main worktree when one exists). Deployments are different: `scripts/install.sh --ref vX.Y.Z --dir <checkout> --venv <venv>` syncs a venv exactly to the release's `uv.lock`; never hand-assemble one with pip

```bash
uv run pytest tests/test_litellm/llms/anthropic/chat/test_anthropic_chat_transformation.py -v   # one file
uv run pytest tests/test_litellm/test_utils.py -k "name_substring" -vv                           # one test
make test-llm-translation-single FILE=test_x.py   # tests/llm_translation, VCR-cached real-provider tests
make lint                      # what CI runs: diff-scoped ruff format check, ruff, budget gates, basedpyright, e2e basedpyright, circular-import and import-safety checks
make format                    # ruff format over litellm/ (enterprise/ excluded)
make pre-commit                # the CI checks matching what is staged
make lint-budget-update        # ratchet the lint budgets after fixing violations
make help                      # everything else; test-unit* targets are CI-only
```

Proxy: see Verification for the command. It needs Postgres (the root `docker-compose.yml` has one) and reads `.env`

Dashboard (`ui/litellm-dashboard/`): `npm run dev` (port 3000, proxying to 4000), `npm run test` (vitest), `npm run lint`, `npm run format`, `npm run e2e` (Playwright). `ui/litellm-dashboard/build_ui.sh` runs `next build` and copies `out/` into the committed `litellm/proxy/_experimental/out`, which is why UI changes churn hundreds of `_next/static/chunks` files

E2E: `uv run pytest tests/e2e/<suite>/ -v` against a live proxy on 4000 plus Redis; tests marked `e2e` fail hard when nothing answers `/health/liveliness`. Setup is in `tests/e2e/CONTRIBUTING.md`

## Architecture

`ARCHITECTURE.md` is the long form (request flow, translation layer, adding a provider or cross-provider feature). In short:

**SDK.** `litellm.completion()` in `litellm/main.py` normalizes params, resolves the provider with `get_llm_provider()` (`litellm/litellm_core_utils/get_llm_provider_logic.py`), and dispatches to `BaseLLMHTTPHandler` (`litellm/llms/custom_httpx/llm_http_handler.py`), which owns HTTP, streaming and retries. Provider behavior lives in `litellm/llms/<provider>/<endpoint>/transformation.py` as a `BaseConfig` subclass (`litellm/llms/base_llm/`), looked up through `ProviderConfigManager` in `litellm/utils.py`. A new provider or feature is a config class plus a registration there, never a new branch in `main.py`

**Router.** `litellm/router.py` sits above the SDK: deployments, load balancing, fallbacks, cooldowns, retries. Strategies are in `litellm/router_strategy/`, helpers in `litellm/router_utils/`

**Proxy.** `litellm/proxy/proxy_server.py` is the FastAPI app; `ProxyConfig.load_config()` turns the yaml into router deployments, callbacks and settings, and `proxy_cli.py` launches it (DB URL, Prisma migrations, uvicorn). Requests pass `user_api_key_auth()` in `litellm/proxy/auth/`, then the hooks in `litellm/proxy/hooks/`. Logging integrations are `CustomLogger` subclasses in `litellm/integrations/`, fanned out by `litellm_core_utils/litellm_logging.py`. Persistence is Prisma over `schema.prisma`; `litellm-proxy-extras/` is the separately versioned package carrying the schema and `migrations/`. `enterprise/` holds `litellm_enterprise` and `enterprise_hooks`. The Admin UI is mounted by `litellm/proxy/admin_ui_mount.py` and skipped when `DISABLE_ADMIN_UI=true`

**Split planes.** `gateway/main.py` (data plane, 4000) and `backend/main.py` (management plane, 4001) both import `litellm.proxy.proxy_server:app` and filter its routes through their own `routes/allowlist.py`. They bypass `proxy_cli.py`, so they apply `DatabaseURLSettings.from_env()` themselves before importing the app

**Types.** `litellm/types/` mirrors the code layout; extend it rather than passing dicts. Changes under `litellm/proxy` and `litellm/types` regenerate the dashboard's `src/lib/http/schema.d.ts`

**Rust.** `pyproject.toml` builds with maturin against `litellm-rust/crates/python-bridge`, with `litellm/rust_bridge/` as the Python side (optional at runtime). `litellm-rust/crates/ai-gateway` is a separate Rust gateway binary, built with `--features server,python-config`; it embeds Python only to read the proxy config, and its default port, 4001, is the same as the management plane's

**Model cost map.** `model_prices_and_context_window.json` drives cost, context limits and "latest model in a family". It is fetched at import (`litellm_core_utils/get_model_cost_map.py`) with `litellm/model_prices_and_context_window_backup.json` as fallback; `LITELLM_LOCAL_MODEL_COST_MAP=True` forces local
