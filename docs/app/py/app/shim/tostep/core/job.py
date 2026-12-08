# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""The job Unslice runs: what to read, where to write, the settings, and where to send log lines and progress."""
from dataclasses import dataclass, field
from typing import Callable


class UserError(Exception):
    """A plain sentence for the person: no traceback."""


@dataclass
class Job:
    plugin: str
    src: str
    out: str
    params: dict = field(default_factory=dict)
    kind: str = ""
    scale: float = 1.0
    log: Callable = print
    progress: Callable = lambda f: None
