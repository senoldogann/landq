# landq

A merge queue. Read `README.md` first: it states the design rules every change keeps.

## Commands

- Setup: `uv sync`
- Test: `uv run pytest`
- Lint and format check: `uv run ruff check .` and `uv run ruff format --check .`
- Type check: `uv run basedpyright` (strict; `Any` is an error)

## Rules

- `src/landq/core` is pure: no I/O, no clock, no globals, no mutation of inputs. It takes typed facts and returns
  typed values or actions. Anything that reads the network, git, the disk or the time is an adapter.
- Every queue decision that changes is covered by a scenario test named after the situation it handles, with a
  docstring saying what happened when the old rule was wrong.
- Nothing specific to one deployment goes in this repository: no hostnames, addresses, user names, local paths,
  repository names or keys. Those belong in the operator's host file.
- Files stay under 400 lines and functions under 60.
