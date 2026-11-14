"""ctxvc: harness-side version control for models that edit their own context.

One commit per context-changing event. Each commit records what changed (the
diff), what caused it (the command / tool / harness action), the thought the
model emitted on that turn, and where in the trajectory it happened. A run
can also record, in the same commits, the files its commands left in the sandbox.
"""

from .store import Event, Store, StoreError, Tree
from .disk import DiskWatch, states as disk_states
from .provenance import Span, blame, carried_observations, composition, rewritten_observations
from .bisect import by_file, contains, first, kept, lost, mentions, on_disk, transitions

__all__ = [
    "Event",
    "Store",
    "StoreError",
    "Tree",
    "DiskWatch",
    "disk_states",
    "Span",
    "blame",
    "carried_observations",
    "composition",
    "rewritten_observations",
    "contains",
    "first",
    "lost",
    "kept",
    "by_file",
    "mentions",
    "on_disk",
    "transitions",
]
