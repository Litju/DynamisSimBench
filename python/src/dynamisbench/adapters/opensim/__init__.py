"""OpenSim 4.6 scaling and inverse-kinematics adapter (RES-1006).

The package is engine-independent at import time: only :mod:`engine` imports ``opensim``,
and it is imported only inside the isolated worker environment.
"""

from dynamisbench.adapters.opensim.contract import (
    ENGINE,
    ENGINE_VERSION,
    EXECUTION_CLAIM,
    LICENSE,
    MODEL_SHA256,
    OpenSimAuthorityError,
    OpenSimEngineError,
    OpenSimError,
    OpenSimModelError,
)

__all__ = [
    "ENGINE",
    "ENGINE_VERSION",
    "EXECUTION_CLAIM",
    "LICENSE",
    "MODEL_SHA256",
    "OpenSimAuthorityError",
    "OpenSimEngineError",
    "OpenSimError",
    "OpenSimModelError",
]
