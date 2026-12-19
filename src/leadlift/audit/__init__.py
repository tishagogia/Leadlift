"""Append-only, hash-chained audit log."""

from leadlift.audit.chain import ChainResult, append_audit, verify_chain

__all__ = ["ChainResult", "append_audit", "verify_chain"]
