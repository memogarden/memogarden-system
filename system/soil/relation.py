"""SystemRelation dataclass for MemoGarden Soil."""

from dataclasses import dataclass


@dataclass
class SystemRelation:
    """System relation (immutable structural fact)."""
    uuid: str
    kind: str  # 'triggers' | 'cites' | 'derives_from' | 'contains' | 'contained_by' | 'replies_to' | 'continues' | 'supersedes' | 'result_of'  # noqa: E501 — free-form string; vocabulary is convention (contained_by used canonically since RFC-012 §4.9, formalized 2026-11-29)
    source: str  # UUID of source
    source_type: str  # 'item' | 'entity'
    target: str  # UUID of target
    target_type: str  # 'item' | 'entity'
    created_at: int  # Days since epoch
    evidence: object | dict | None = None
    metadata: dict | None = None
