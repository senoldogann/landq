"""Whether a pull request title can be the subject of the commit it lands as."""

import re
from dataclasses import dataclass

from landq.core.model import PolicyError

SCOPE = re.compile(r"^[a-z]+\((?P<scope>[a-z0-9-]+)\)!?: ")


@dataclass(frozen=True)
class TitleRule:
    """The subject a landing commit must have: `<title> (#N)` matching `pattern`, a listed scope when `scopes` is
    not empty, and at most `max_subject` characters including the ` (#N)` suffix."""

    pattern: re.Pattern[str]
    scopes: frozenset[str]
    max_subject: int

    def __post_init__(self) -> None:
        if self.max_subject < 20:
            raise PolicyError(f"max_subject must leave room for a title, got {self.max_subject}")


def title_problem(number: int, title: str, rule: TitleRule) -> str | None:
    """Why the title cannot be the squash subject, or None when it can. The length counts the ` (#N)` suffix the
    forge adds, so a title that fits alone can still be too long."""
    if rule.pattern.fullmatch(title) is None:
        return f"title does not match {rule.pattern.pattern!r}: {title!r}"
    scope = SCOPE.match(title)
    if rule.scopes and (scope is None or scope.group("scope") not in rule.scopes):
        return f"title scope must be one of {', '.join(sorted(rule.scopes))}: {title!r}"
    limit = rule.max_subject - len(f" (#{number})")
    if len(title) > limit:
        return f"title is {len(title)} characters; with ' (#{number})' the subject must stay within {rule.max_subject}"
    return None
