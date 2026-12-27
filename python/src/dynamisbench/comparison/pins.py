"""Pinned identity of the RES-571 comparison protocol and its frozen fixtures.

Regenerate with ``python/tools/res571_comparison_authority.py --write-pins`` after a
reviewed protocol or fixture change. The pinned digest makes any meaning change in the
protocol visible to the test suite and the contract check.
"""

from __future__ import annotations

from typing import Final

from dynamisbench.identity import SemanticDigest

__all__ = [
    "MISMATCH_CASES_SHA256",
    "PROTOCOL_SEMANTIC_DIGEST",
    "REFERENCE_PROPOSAL_SHA256",
    "REFERENCE_SERIES_SHA256",
]

PROTOCOL_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="b4c4cc0e72547a72fa977bc03b11cc688ff180354aa35fbe6f6ef0afa94f98ee"
)
"""Semantic SHA-256 of :func:`dynamisbench.comparison.comparison_protocol`."""

REFERENCE_PROPOSAL_SHA256: Final = (
    "0fd863d696a6d706d62391a4ff693c88f8c69c6511b9709fb1b2cab494089631"
)
"""Raw-byte SHA-256 of the reference comparison proposal fixture."""

REFERENCE_SERIES_SHA256: Final = "2b1f3f937ac7064cfa2d9ef5794b27387f3ca52e317ef10ec109e5643c7b8d6f"
"""Raw-byte SHA-256 of the reference canonical series fixture."""

MISMATCH_CASES_SHA256: Final = "f7041ea5eb024d6a28a657c4cd6a03b1fdc0cca033704152eea22869345c7fbb"
"""Raw-byte SHA-256 of the negative mismatch fixtures."""
