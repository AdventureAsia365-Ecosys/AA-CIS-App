"""The WORKFORCE pool's password rules, read from Amazon Cognito at run time (AA-1366 follow-up, S304).

The Security page (``frontend/app/security``) shows the password rules before the person types and ticks each one
live. The rules are the pool's own (AA-CIS-Infra ``identity.tf`` ``password_policy``), so they are read from Cognito,
never copied into the UI or into a setting that could drift from the pool:

- one ``DescribeUserPool`` on the WORKFORCE pool (:func:`api.core.identity_config.workforce_pool_id`), the first time
  :func:`get_policy` is asked; the answer is kept for the life of the process (a pool rule change is a Terraform
  apply, and the next deploy reads it again);
- a failure (no ``cognito-idp:DescribeUserPool`` grant on the CIS task role yet, Cognito did not answer, an answer
  without a password policy) is **not** kept: :func:`get_policy` answers None and the next call tries again. The page
  then shows a fallback text instead of the checklist, and Cognito still refuses a weak password at the change itself;
- only the five rule fields leave this module (:class:`PasswordPolicy`); nothing else of the pool description (Lambda
  triggers, e-mail and SMS configuration) is kept or returned.

Grant: the customer managed policy ``aa-cis-<env>-ecs-workforce-pool-read`` (AA-CIS-Infra ``identity_iam.tf``),
``DescribeUserPool`` on the WORKFORCE pool ARN only. DescribeUserPool is a pool read: no user, no MAU.
"""
from __future__ import annotations

import asyncio
import threading
from dataclasses import asdict, dataclass
from typing import Any, Optional

import structlog
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError

from api.core import identity_config

logger = structlog.get_logger()

# One attempt, short timeouts: the Security page's status read waits for this answer, and the fallback text is fine.
_BOTO_CONFIG = BotoConfig(connect_timeout=2, read_timeout=3, retries={"max_attempts": 1, "mode": "standard"})


@dataclass(frozen=True)
class PasswordPolicy:
    """The rules a new password must meet (Cognito ``Policies.PasswordPolicy``)."""

    min_length: int
    require_uppercase: bool
    require_lowercase: bool
    require_numbers: bool
    require_symbols: bool

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse_policy(description: Any) -> Optional[PasswordPolicy]:
    """The password rules of a ``DescribeUserPool`` answer, or None when it has none we can read (pure)."""
    pool = description.get("UserPool") if isinstance(description, dict) else None
    policies = pool.get("Policies") if isinstance(pool, dict) else None
    raw = policies.get("PasswordPolicy") if isinstance(policies, dict) else None
    if not isinstance(raw, dict):
        return None
    length = raw.get("MinimumLength")
    if isinstance(length, bool) or not isinstance(length, int) or length < 1:
        return None
    return PasswordPolicy(
        min_length=length,
        require_uppercase=raw.get("RequireUppercase") is True,
        require_lowercase=raw.get("RequireLowercase") is True,
        require_numbers=raw.get("RequireNumbers") is True,
        require_symbols=raw.get("RequireSymbols") is True,
    )


def _error_name(exc: Exception) -> str:
    """The AWS error code of a botocore ClientError (AccessDeniedException, ...), else the exception class name."""
    if isinstance(exc, ClientError):
        return str(exc.response.get("Error", {}).get("Code") or "ClientError")
    return type(exc).__name__


class PolicyReader:
    """Reads the WORKFORCE pool's password rules once and keeps a successful answer (module docstring)."""

    def __init__(self, client: Any = None, pool_id: Optional[str] = None) -> None:
        self._client = client
        self._pool_id = pool_id
        self._lock = threading.Lock()
        self._policy: Optional[PasswordPolicy] = None

    def _cognito(self) -> Any:
        if self._client is None:
            import boto3

            # Its own Session: the default Session is not thread-safe (AA-859), and this runs in a worker thread.
            self._client = boto3.session.Session().client(
                "cognito-idp", region_name=identity_config.workforce_region(), config=_BOTO_CONFIG)
        return self._client

    def read(self) -> Optional[PasswordPolicy]:
        """The rules (sync; callers in async code use :func:`get_policy`)."""
        with self._lock:
            if self._policy is not None:
                return self._policy
            pool_id = self._pool_id or identity_config.workforce_pool_id()
            try:
                answer = self._cognito().describe_user_pool(UserPoolId=pool_id)
            except Exception as exc:  # noqa: BLE001 — any failure means "rules unknown", the page has a fallback
                logger.warning("password_policy_unavailable", error=_error_name(exc))
                return None
            policy = parse_policy(answer)
            if policy is None:
                logger.warning("password_policy_unavailable", error="no_password_policy")
                return None
            self._policy = policy
            return policy

    def clear(self) -> None:
        with self._lock:
            self._policy = None


_reader = PolicyReader()


def set_reader(reader: PolicyReader) -> None:
    """Swap the process reader (tests)."""
    global _reader
    _reader = reader


async def get_policy() -> Optional[PasswordPolicy]:
    """The WORKFORCE pool's password rules, or None when they could not be read (never raises)."""
    try:
        return await asyncio.to_thread(_reader.read)
    except Exception as exc:  # noqa: BLE001 — the rules are a hint for the page; never fail the caller over them
        logger.warning("password_policy_unavailable", error=type(exc).__name__)
        return None
