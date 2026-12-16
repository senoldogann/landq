# Contributing

Thank you for helping. The rules every change keeps are in `AGENTS.md`; the short version:

1. Queue decisions live in `src/landq/core` as pure functions over typed values. Side effects go in adapters.
2. A changed decision comes with a scenario test that fails before the change and names the situation it handles.
3. Run before you open a pull request:

   ```sh
   uv run pytest
   uv run ruff check . && uv run ruff format --check .
   uv run basedpyright
   ```

4. Commit messages follow Conventional Commits (`feat: …`, `fix: …`).

Report security problems privately through GitHub's security advisories, not in a public issue.
