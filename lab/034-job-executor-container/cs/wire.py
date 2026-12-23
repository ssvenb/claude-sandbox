# The two names jobs.py (copied verbatim from src/services/interface/server/jobs.py at 1805d052)
# takes from src/services/interface/wire.py, copied from there; nothing else of the product.
TOKEN_VARIABLE = "SANDBOX_SERVICE_TOKEN"
KINDS = ("bad_request", "unknown_op", "refused", "not_found", "conflict", "too_large", "timeout", "failed")


class Error(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind if kind in KINDS else "failed"
        self.message = message
