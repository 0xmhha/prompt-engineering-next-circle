from __future__ import annotations

from enum import Enum


class ColumnClass(str, Enum):
    """Canonical data-handling classification for workbook columns."""

    HARD_DROP = "hard_drop"
    IDENTIFIER = "identifier"
    AUDIT_ONLY = "audit_only"
    AGGREGATE_ONLY = "aggregate_only"
    FEATURE = "feature"
    LABEL = "label"
