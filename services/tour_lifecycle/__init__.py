"""AA-986 L2: the tour lifecycle service, the one CIS writer of a tour's served state (ADR 0015 decision 2).

See service.py for the actions and the cascade, derivatives.py for "which tenants depend on this tour", effects.py
for the post-commit work. tests/unit/test_aa986_l2_lifecycle_guard.py keeps every other module from writing the
status columns or inserting into raw_tours / published_tours.
"""
from .batch import open_batch
from .effects import recompute_after_status_change, run_after_commit
from .hand_made import SOURCE_HAND_MADE, hand_made_versions, key_is_hand_made
from .service import (
    LifecycleError,
    Outcome,
    PREVIEW_ACTIONS,
    activate_master,
    deleted_key_info,
    insert_new_sources,
    key_of,
    key_was_published,
    pause_master,
    policy_hold,
    preview,
    publish,
    restore_master,
    restore_source,
    retire_source,
    served_state,
    set_active,
    supersede,
    trash_master,
)
from .withdraw import UNDO_MARK, withdraw_new_sources

__all__ = [
    "LifecycleError", "Outcome", "PREVIEW_ACTIONS", "SOURCE_HAND_MADE", "UNDO_MARK", "activate_master",
    "deleted_key_info", "hand_made_versions", "insert_new_sources", "key_is_hand_made",
    "key_of", "key_was_published", "open_batch", "pause_master", "policy_hold", "preview", "publish",
    "recompute_after_status_change",
    "restore_master", "restore_source", "retire_source", "run_after_commit", "served_state", "set_active",
    "supersede", "trash_master", "withdraw_new_sources",
]
