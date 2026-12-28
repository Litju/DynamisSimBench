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
    hex="66854290eee5e362e5cdd50cf2a49603e319bf78344efe18a3e27b0b4986dedc"
)
"""Semantic SHA-256 of :func:`dynamisbench.comparison.comparison_protocol`."""

REFERENCE_PROPOSAL_SHA256: Final = (
    "7406ecf9619e6ba1a41e6d9799db4a810ce3cbad14e3448c4ccd71e4b2635a0e"
)
"""Raw-byte SHA-256 of the reference comparison proposal fixture."""

REFERENCE_SERIES_SHA256: Final = "f555e112798c97fd3f7afdf1bab45cbfa701f396dca4b8ec5ac4dda08daa0a05"
"""Raw-byte SHA-256 of the reference canonical series fixture."""

MISMATCH_CASES_SHA256: Final = "1a25f1c8a343d87a57a2e0645f8495231bc86808cea24b7faa48ec5e89fba741"
"""Raw-byte SHA-256 of the negative mismatch fixtures."""
