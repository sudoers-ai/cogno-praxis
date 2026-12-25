"""The environment a server spawned by these suites is given: a closed list of names, never a copy.

A vertical's server reads where it persists from its environment, and with a database there it
connects, creates its tables and writes. A developer's shell can carry the address of a real one, so
a child that inherits that shell opens it. These suites drive the in-memory servers, so the child is
handed what a Python process needs to start and nothing else: a variable nobody thought of is absent
by construction, which no list of names to REMOVE can promise.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

#: What a child inherits when the parent has it. No address, no credential, no setting of a server.
CARRIED = ("HOME", "LANG", "LC_ALL", "LC_CTYPE", "PATH", "PYTHONDONTWRITEBYTECODE", "SYSTEMROOT",
           "TEMP", "TMP", "TMPDIR", "TZ", "USER", "VIRTUAL_ENV")


def child_env(root: Path, env: Mapping[str, str] | None = None) -> dict[str, str]:
    """The child's whole environment, with ``root`` first on its import path.

    ``root`` is THIS checkout: with an editable install of another one the child would import that
    one, and a green here would belong to somebody else's tree.
    """
    env = os.environ if env is None else env
    child = {name: env[name] for name in CARRIED if name in env}
    child["PYTHONPATH"] = os.pathsep.join([str(root), env.get("PYTHONPATH", "")]).rstrip(os.pathsep)
    return child
