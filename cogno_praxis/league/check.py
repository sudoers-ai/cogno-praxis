"""Says whether the package of a league can be used, without starting anything::

    python -m cogno_praxis.league.check <folder>

It writes one line for each problem, ``file: key: reason``, and never the value. It ends with 0 when the
package was accepted, 1 when it was refused and 2 when it could not be read. An accepted one may still
have lines that begin with ``gap:``, the texts another language leaves to the first.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Optional

from cogno_praxis.league.pack import load_pack
from cogno_praxis.league.texts import PackRefused

__all__ = ["ACCEPTED", "REFUSED", "NOT_READ", "main"]

ACCEPTED = 0
REFUSED = 1
NOT_READ = 2


def main(argv: "Optional[Sequence[str]]" = None) -> int:
    """Check the one folder in ``argv`` (the arguments of the process when it is ``None``) and answer the exit
    code."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(__doc__, file=sys.stderr)
        return NOT_READ
    folder = Path(args[0])
    try:
        if not folder.is_dir():
            print("not_a_folder", file=sys.stderr)
            return NOT_READ
        pack = load_pack(folder)
    except PackRefused as refused:
        print(refused)
        return REFUSED
    except OSError as error:
        print(type(error).__name__, file=sys.stderr)
        return NOT_READ
    for gap in pack.gaps:
        print(f"gap: {gap}")
    return ACCEPTED


if __name__ == "__main__":
    raise SystemExit(main())
