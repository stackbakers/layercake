"""Explicit control-failure classes; retry eligibility never follows arbitrary text."""
from .config import DeliveryError

RETRYABLE={'invalid-decision','output-cutoff','transient-provider'}


class ControlFailure(DeliveryError):
    def __init__(self, kind, message, code=7):
        super().__init__(message,code)
        self.kind=kind


def provider_failure(event):
    """Normalize documented-style structured error codes, unknown errors stay permanent."""
    error=event.get('error',{})
    if not isinstance(error,dict): return 'permanent-provider'
    code=error.get('code') or error.get('type')
    if code in ('rate_limit_exceeded','server_error','overloaded_error','connection_error','timeout'):
        return 'transient-provider'
    if code in ('max_output_tokens','max_tokens','output_limit_exceeded'):
        return 'output-cutoff'
    return 'permanent-provider'
