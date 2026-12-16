# landq

A merge queue that keeps the default branch green while it lands many pull requests an hour.

landq runs every queued pull request's checks against main, batches the ones that pass by how likely they are to
break, checks several batches at once, and lands a batch only if main still has exactly the tree it tested. When
a batch goes red, landq uses the failure report to find the pull request that broke it.

Status: early. The decision core in `src/landq/core` comes from a queue bot that landed 269 pull requests in its
first 26 hours on a busy monorepo. The forge, git, runner and agent adapters are being generalized from that bot;
the roadmap below lists what is in place.

## How it works

- **Pre-checks.** Each queued pull request is checked alone on main as soon as it is queued. A pull request that
  was red before, or that someone else is fixing, waits for its own green pre-check before it joins a batch.
- **Risk-sized batches.** Each lane (a test suite, a build) has a prior chance of breaking a batch. A batch grows
  while its estimated chance to pass stays above a target, so low-risk changes go in batches of ten or more and
  risky ones go one or two at a time.
- **Pipelined batches.** Up to three batches are checked at once, each built on the one before (A on main, B on A,
  C on B). Each lands as soon as it and every batch below it are green.
- **Blame-aware bisection.** A red batch is split so that the pull requests touching a file the failure names (a
  compile error's file, a failing test file) are checked apart from the rest. A single culprit is found in two rounds
  instead of log2(n). Both halves are checked at the same time.
- **Main health.** When one test fails alone for two unrelated pull requests, landq checks main itself before it
  blames anyone. While main is red, only priority pull requests are batched.
- **Flakes.** A red check that fails only a few timing-dependent tests runs once more. The second run is the
  verdict, and a rerun never counts as a pass by default.
- **Stacked pull requests.** A stacked child rides in the same batch right behind its parent, but only with a green
  pre-check of its own.
- **Tree-equal landing.** A batch lands only if main's tree after the merge equals the tree that was tested.
- **Optional AI fixers.** A red or conflicting pull request can get an agent that pushes a fix to its branch. This is
  off by default; see Security.

## Design rules

- Every decision is a pure function of typed facts (`landq.core`); adapters gather the facts and carry out the
  actions. Every decision can be replayed from a log.
- The rules that judge a pull request come from the base branch, never from the pull request itself.
- Lanes are declared in configuration. Every lane runs by default; skipping one is an explicit opt-in.
- Status shown to people (queue state, verdicts, security review) lives in check runs on the exact head commit, so
  losing the bot's local state loses nothing a person relies on.

## Security

AI fixers and the AI security review are off by default. When they are on, they run an agent on the pull request's
code. Until the sandboxed agent runner lands, run them only on repositories whose contributors you trust, and never
on pull requests from forks. The AI review never counts as a human review for branch protection.

## Roadmap

1. Replay harness: recorded queue events in, the same decisions out.
2. Pure decision core with scenario tests. *(in progress)*
3. State in check runs plus a local SQLite cache; a crash at any step loses nothing.
4. Declared lanes, executors and the agent interface, configured by `.landq.toml` and a host file.
5. End-to-end tests on a sandbox repository: Actions lanes, required reviews, forks, a monorepo, and green, red,
   flaky, stacked and sensitive pull requests.
6. A GitHub App with webhooks and several repositories at once.
7. A sandboxed agent runner and learned risk priors.

## Development

```sh
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run basedpyright
```

## License

Apache License 2.0. See [LICENSE](LICENSE).
