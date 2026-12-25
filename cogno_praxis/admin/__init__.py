"""``admin`` — the platform administrator's vertical: what it READS, and the machinery by which an
administrative change WAITS FOR A DECISION.

Two halves that do not touch each other:

* **the read-only server** the administrator persona (NEO) uses. NEO talks only to the platform
  administrator, analyses the business verticals of this package and proposes improvements to their
  skills (prompts, tool texts, tools). Two read-only tools (``server.py``) over a static reading of
  the package (``service.py``), plus two pure rule modules: the size of a proposed change
  (``impact.py``) and the three-layer summary of it (``summary.py``);
* **the decision machinery** a host calls in process, never a tool: the record of a change and its
  one lifecycle (``changes.py``), the keyword a large decision needs (``decision_keyword.py``),
  the hash chain that seals every move (``chain.py``) and the one door from a decision to the
  record (``decision.py``). It keeps no secret and opens no connection: the keyword, the list of
  fields a change may touch and the database adapter are the host's.

Running a change, merging it and applying it are not here; wiring either half into a host is the
host's (``docs/ADMIN.md``).
"""

from cogno_praxis.admin.chain import (
    ChainReport,
    ChainStore,
    HashChainedChangeLog,
    InMemoryChainStore,
    verify_chain,
)
from cogno_praxis.admin.changes import (
    ChangeClassification,
    ChangeLog,
    ChangeRecord,
    ChangeRequest,
    ConfigChange,
    InMemoryChangeLog,
)
from cogno_praxis.admin.decision import DecisionOutcome, decide
from cogno_praxis.admin.decision_keyword import (
    carries_decision_keyword,
    check_decision_keyword,
    keyword_strength,
    mask_decision_keyword,
    requires_keyword,
)
from cogno_praxis.admin.impact import (
    MAX_SMALL_DIFF_LINES,
    RULES,
    Change,
    Classification,
    PathChange,
    classify,
    escalate,
)
from cogno_praxis.admin.server import build_server
from cogno_praxis.admin.service import (
    AdminError,
    AdminService,
    ToolInfo,
    UnknownVerticalError,
    VerticalInfo,
    discover_verticals,
    read_tool_surface,
)
from cogno_praxis.admin.summary import ChangeReport, Summary, render

__all__ = [
    "build_server",
    "AdminService",
    "AdminError",
    "UnknownVerticalError",
    "ToolInfo",
    "VerticalInfo",
    "discover_verticals",
    "read_tool_surface",
    "MAX_SMALL_DIFF_LINES",
    "RULES",
    "Change",
    "Classification",
    "PathChange",
    "classify",
    "escalate",
    "ChangeReport",
    "Summary",
    "render",
    "ChangeClassification",
    "ChangeLog",
    "ChangeRecord",
    "ChangeRequest",
    "ConfigChange",
    "InMemoryChangeLog",
    "carries_decision_keyword",
    "check_decision_keyword",
    "keyword_strength",
    "mask_decision_keyword",
    "requires_keyword",
    "ChainReport",
    "ChainStore",
    "HashChainedChangeLog",
    "InMemoryChainStore",
    "verify_chain",
    "DecisionOutcome",
    "decide",
]
