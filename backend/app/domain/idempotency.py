import hashlib


def compute_idempotency_key(request_id: str, cycle_period: str) -> str:
    """Deterministic: recomputing this for the same (request_id, cycle_period)
    always yields the same key, regardless of how many times a cycle is
    (re-)advanced or a handler is retried."""
    raw = f"{request_id}:{cycle_period}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()
