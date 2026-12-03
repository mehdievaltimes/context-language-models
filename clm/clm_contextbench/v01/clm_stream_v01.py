# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""ClmStreamV01: ``ClmStream``, recorded the way ContextBench v0.1 grades a run.

ContextBench v0.1 grades only the context snapshots a harness writes with the
benchmark's own recorder (``contextbench.tokens.SnapshotLog``, reached here through
``CBStreamMixin.cb_snapshot``) into ``<trial_dir>/contextbench_harness/``, a folder
next to the agent's logs dir that the container cannot see. ``ClmAgent`` writes its
snapshots into its logs dir, which v0.1 does not grade, so a ``ClmStream`` run under
v0.1 is invalid: "the harness recorded no snapshots".

``ClmStreamV01`` hands every snapshot ``ClmAgent`` takes to that recorder as well:

=========  ========  ==========================================================
ClmAgent   recorded  what it is
=========  ========  ==========================================================
``agent``  ``sent``  the context about to be sent, one per model call; the only
                     frames v0.1 checks against the token budget
``turn``   ``turn``  the context just before the harness moves turns to disk
``final``  ``final`` the context when the run ends (holds the last tool output)
=========  ========  ==========================================================

Nothing the model sees or does changes: the same messages are sent, the same files
are written to the logs dir, and the run ends for the same reasons. ``ClmStream``
already closes the recorder's manifest when the run ends (``cb_finish``).

This file is deliberately outside the ``clm_contextbench`` package. It imports
``ClmStream`` from whichever ``clm`` folder comes first on the path, so the same file
records the released harness (a checkout of ``main``) and this branch's. Put this
folder on the path after the arm's ``clm`` folder and name the agent
``clm_stream_v01:ClmStreamV01``; ``scripts/run_levels.sh`` does both when the
ContextBench checkout is v0.1.
"""

from __future__ import annotations

import logging
from typing import Any

from clm_contextbench import ClmStream

try:
    from contextbench.tokens import SnapshotLog, SnapshotWriteError  # noqa: F401
except ImportError as exc:  # the paper release has no host-side recorder
    raise ImportError(
        "ClmStreamV01 needs ContextBench v0.1 or later on the path (it has "
        "contextbench.tokens.SnapshotLog); use clm_contextbench:ClmStream with the "
        "paper release") from exc

__all__ = ["ClmStreamV01", "RECORDED_KIND"]

logger = logging.getLogger(__name__)

#: ``ClmAgent`` snapshot kind -> the kind recorded for ContextBench.
RECORDED_KIND = {"agent": "sent", "turn": "turn", "final": "final"}


class ClmStreamV01(ClmStream):
    """``ClmStream`` whose context snapshots also go to ContextBench's recorder."""

    @staticmethod
    def name() -> str:
        return "clm-contextbench-v01"

    def _snap(self, messages: list[dict[str, Any]], kind: str) -> None:
        super()._snap(messages, kind)
        if getattr(self, "cb_snapshots", None) is None:
            return  # before cb_setup: not a ContextBench run yet
        try:
            self.cb_snapshot(messages, RECORDED_KIND.get(kind, kind))
        except SnapshotWriteError:
            # The recorder has marked the run as failed, so it will be graded as
            # invalid. Stop it here rather than pay for calls that cannot count; at
            # the end of a run, let ClmAgent finish writing its own logs.
            if kind == "final":
                logger.error("ContextBench snapshot of the final context failed; the "
                             "run will be graded as invalid", exc_info=True)
                return
            raise
