"""Builders and the policies the scenario tests share. The numbers are the ones the queue ran with in production."""

from landq.core.model import BatchPolicy, Change, Lane, PreCheck, Queued, SettlePolicy, WindowPolicy

SERVICE = Lane("service", ("service/**", "pyproject.toml"), 0.025, 240)
APP = Lane("app", ("app/**",), 0.15, 600)
LANES = (SERVICE, APP)
POLICY = BatchPolicy(base_risk=0.025, red_penalty=0.05, target_pass=0.68, max_size=12, stale_commits=20)
WINDOW = WindowPolicy(minimum=2, maximum=16, grow=2)
SETTLE = SettlePolicy(max_infra_retries=3)


def change(number: int, files: tuple[str, ...], base: str, first: bool) -> Change:
    return Change(number, f"{number:04d}aaaa", f"branch-{number}", base, False, first, frozenset(files))


def service_change(number: int) -> Change:
    return change(number, (f"service/module_{number}.py",), "main", False)


def app_change(number: int) -> Change:
    return change(number, (f"app/Screen{number}.swift",), "main", False)


def checked(entry: Change, green: bool, behind: int) -> Queued:
    return Queued(entry, PreCheck(entry.head, green, behind), red_before=False, owned=False)


def green(entry: Change, behind: int) -> Queued:
    return checked(entry, True, behind)


def unchecked(entry: Change) -> Queued:
    return Queued(entry, None, red_before=False, owned=False)
