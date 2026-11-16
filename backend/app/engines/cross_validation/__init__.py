"""Engine 06 - Cross-Validation: verify external reviewers' findings with WorkForge's own methods.

Pure module (no API, no storage). :func:`verify` maps a
:class:`~app.models.reviews.Finding` plus an optional method/parameter
override to a :class:`VerificationOutcome` whose fields are exactly the content
fields of :class:`~app.models.reviews.VerificationRecord`.

CONFIRMED / CONTRADICTED are returned only when a defined criterion (recorded
in ``criteria``) decides the tested proposition; otherwise computed facts are
reported with REQUIRES_HUMAN_REVIEW, or NOT_VERIFIABLE with
``additional_requirements``. Claim prose is never interpreted.
"""

from .catalogue import CATALOGUE, CATALOGUE_BY_ID, candidate_methods, get_method
from .dispatcher import verify
from .outcome import MethodResult, NotVerifiable, VerificationOutcome
from .providers import Ambiguous, FileRef, FileResolution, NotFound, VerificationContext

ENGINE_VERSION = "1.0"

__all__ = ["CATALOGUE", "CATALOGUE_BY_ID", "ENGINE_VERSION", "Ambiguous", "FileRef", "FileResolution",
           "MethodResult", "NotFound", "NotVerifiable", "VerificationContext", "VerificationOutcome",
           "candidate_methods", "get_method", "verify"]
