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
    hex="c21691f14aa0728392f1cb7c0312d2059eb434d2f2a15ebdbeb1c06d758f6148"
)
"""Semantic SHA-256 of :func:`dynamisbench.comparison.comparison_protocol`."""

REFERENCE_PROPOSAL_SHA256: Final = (
    "7b065ede590e0d5e7719e78011ac6b1e77e3329d13d66068efe4b8e188ac3c06"
)
"""Raw-byte SHA-256 of the reference comparison proposal fixture."""

REFERENCE_SERIES_SHA256: Final = "729f59b8f921c9090ef0108efa4a314e487a18196962f80f817a9daba6b34f4a"
"""Raw-byte SHA-256 of the reference canonical series fixture."""

MISMATCH_CASES_SHA256: Final = "5643944b0c35ec1ac1e5a05ff858ab8953e5263b1c21f0bfde5cd5f592ff61b0"
"""Raw-byte SHA-256 of the negative mismatch fixtures."""
