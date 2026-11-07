# Collaboration

`MEMBER_A` and `MEMBER_B` are placeholders until the team assigns GitHub usernames.
The detailed workload is in `docs/team-task-distribution.md`.

## Work independently

1. Start from current main: `git switch main`, then `git pull --ff-only`.
2. Create one branch per task: `git switch -c feat/a2-postgres` or `feat/b2-submit-task`.
3. Edit your owned implementation and its focused tests. Use the async ports and
   deterministic fakes to avoid waiting for the other member's adapter.
4. Run `uv run ruff check .`, `uv run ruff format --check .`, and
   `uv run pytest -m "not integration"`. Run relevant service tests for adapter changes.
5. Commit related files and `git push -u origin <your-branch>`. Open a PR to `main`
   using the GitHub UI, and ask the other member to review it.
6. Before merging, fetch current main and merge it into your task branch:
   `git fetch origin`, then `git merge origin/main`. Resolve any overlap and rerun checks.
7. Merge only after CI and review. Both members pull main before beginning the next task.

Do not share a long-lived development branch or push daily work directly to main.
Commit only the files relevant to your task; avoid unrelated formatting.

## Files that require coordination

| Files | Primary editor | Review |
|---|---|---|
| `pyproject.toml`, `uv.lock`, Docker/Compose, `.env.example`, CI | A | B reviews configuration/dependency needs |
| `bootstrap/`, database adapters, broker adapters, migrations, outbox | A | B reviews transaction and lifecycle implications |
| `contracts/`, `application/ports/` | A drafts broker schema; B drafts ports | Both agree before callers or adapters change |
| `domain/`, features, Telegram/LLM adapters, task/notification use cases | B | A reviews persistence and recovery implications |
| Dispatcher entrypoint | A | B |
| Other runtime entrypoints, fakes, fake feature/e2e scenarios | B | A |
| Unit tests | Owner of the module being tested | Other member |
| Integration tests | A | B supplies representative application inputs |

Reserve a shared file in the PR description or team chat before editing it. Do not
add SQL directly to application, feature, or Telegram code to bypass an unfinished
repository. If a port is missing, agree on its signature and test expectations,
then implement each side independently. No-op production adapters are prohibited.

## Lockfile and migrations

Member A owns dependency updates. Never manually edit `uv.lock`. If it conflicts,
resolve `pyproject.toml`, run `uv lock`, then `uv sync --locked` and all relevant
checks. Both files belong in the same PR.

Member A creates Alembic revisions serially. Do not edit an applied migration.
Discuss schema fields needed by B before creating the next revision. There is no
initial migration yet; add it with the concrete SQL models and repository tests.

## GitHub setup after member names are known

The repository owner should grant the second member write access, replace the
commented username placeholders in `.github/CODEOWNERS`, and enable its patterns.
Use Settings > Rules > Rulesets (or branch protection) to target `main` and require:

- Pull requests with one peer approval.
- The `unit` and `integration` CI status checks after their first successful run.
- Resolution of review conversations and no force-push/deletion of main.

These remote settings and collaborator invitations are not configured by the
scaffold. CODEOWNERS is a review-routing aid; it does not prevent merge conflicts
or enforce approvals without the corresponding GitHub settings.

See [GitHub's CODEOWNERS documentation](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners)
and [uv's project workflow](https://docs.astral.sh/uv/guides/projects/).
