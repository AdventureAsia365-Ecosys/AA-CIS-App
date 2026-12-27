"""
/v1/integrations — AA-457 [T11 PR1], tenant-facing third-party integration credentials.

WordPress only for now (T11's blog channel). Tenant-JWT-gated (`get_tenant()`, same shared
dependency v1_publish.py/v1_content_writing.py/v1_angle_gate.py already use — no new auth
mechanism). Every query is scoped by the caller's own `tenant_id`, never trusts a body/query
param for it — same anti-IDOR shape v1_publish.py/v1_competitors.py already established.

Secrets Manager: reuses `acp/cms/{tenant_id}` — the exact naming convention `v1_s4_blog.py`
already invented (confirmed live before this task: 0 secrets ever existed under it). Reuses the
same "arbitrary secret_key string, fetch directly, no caching" pattern
`services/acp_s4_blog/cms/publisher.py::_get_cms_creds()` established — NOT `shared/secrets.py`'s
fixed-ARN-per-env-var pattern, which is the wrong shape for a per-tenant secret space (AA-456
STEP0 §4 covers why explicitly).

The application password itself NEVER touches Postgres — only Secrets Manager. `config` JSONB on
`shared.tenant_integrations` holds only the non-secret `site_url`.

Scope for THIS PR (AA-457): save/update credentials + test-connection + read current status.
NOT in scope: the actual publish endpoint, the content_piece list endpoint, the WordPressAdapter
draft->publish change — all AA-458.
"""
from __future__ import annotations

import asyncio
import json
import os
from contextlib import nullcontext
from typing import Optional
from urllib.parse import quote

import aiohttp
import boto3
import structlog
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from api.core.aa544_tenant_pool import (
    INTEGRATION_CONNECT_FLAG, INTEGRATION_DISCONNECT_FLAG, acquire_scoped_conn,
)
from api.routers.v1_tours import get_tenant
from services.acp_shared.audit_log import TenantAuditAction, write_audit_log
from shared import safe_http

logger = structlog.get_logger()
router = APIRouter(prefix="/v1/integrations", tags=["integrations"])

_SM_REGION = "us-west-1"
# AA-875: remote calls go through shared.safe_http (SSRF guard: public addresses only, checked at
# connect and on every redirect). Seconds, total per call.
_TEST_TIMEOUT_S = 8.0


class SaveWordPressRequest(BaseModel):
    wp_url: str
    username: str
    app_password: str


def _normalize_wp_url(url: str) -> str:
    """Trimmed, no trailing slash; static SSRF checks (https only, no user-info, no local name, no
    private/reserved IP literal) via safe_http.validate_url. Raises safe_http.UnsafeURLError
    (a ValueError) with a message safe to show the tenant. No DNS here."""
    url = url.strip().rstrip("/")
    safe_http.validate_url(url)
    return url


def _sm_client(config: Optional[BotoConfig] = None):
    """A fresh Session per client: every caller runs in an asyncio.to_thread worker (AA-859), and
    boto3.client() builds on the shared default Session, which is not thread-safe (concurrent client
    creation can raise KeyError 'credential_provider', a 500). Calls here are rare tenant clicks, so the
    per-call Session cost does not matter."""
    return boto3.session.Session().client("secretsmanager", region_name=_SM_REGION, config=config)


# AA-1463 (OC-113): the eight mandatory tags of the root tagging standard (FIN-03,
# AA-CIS-Infra tools/terraform/tag_policy.json), set when a channel secret is created. Fixed
# values of the standard, not settings: a tenant's channel credential is CIS api data, created by a
# person's click (ManagedBy manual, not Terraform) and a credential (DataClassification restricted).
_TAG_ENVIRONMENTS = frozenset({"dev", "staging", "prod"})


def channel_secret_tags() -> list[dict[str, str]]:
    """Tags for a new acp/cms/* or acp/social/* secret. Environment follows ENVIRONMENT when it
    names a real environment; anything else (unset, "test") says dev, the only account today."""
    environment = os.environ.get("ENVIRONMENT", "").strip().lower()
    if environment not in _TAG_ENVIRONMENTS:
        environment = "dev"
    tags = {
        "Environment": environment,
        "Project": "aa-ecosys",
        "App": "cis",
        "Component": "api",
        "Owner": "tech-lead",
        "ManagedBy": "manual",
        "CostCenter": "technology",
        "DataClassification": "restricted",
    }
    return [{"Key": k, "Value": v} for k, v in tags.items()]


def _create_tagged_secret(client, secret_key: str, payload: str) -> None:
    """create_secret with the mandatory tags. A CreateSecret with Tags also needs TagResource: when
    the task role does not have it yet (Infra grant not applied), create the secret untagged rather
    than fail the tenant's click; the infra tag backfill tool tags it later."""
    try:
        client.create_secret(Name=secret_key, SecretString=payload, Tags=channel_secret_tags())
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") != "AccessDeniedException":
            raise
        client.create_secret(Name=secret_key, SecretString=payload)
        logger.warning("integration_secret_created_untagged", secret_key=secret_key)


def _put_secret(secret_key: str, value: dict) -> None:
    """Create-or-update — same net effect as v1_s4_blog.py's cms_secret_key convention, just
    given a real writer for the first time (that router only ever built the key string, never
    wrote to it for a real tenant)."""
    client = _sm_client()
    payload = json.dumps(value)
    try:
        _create_tagged_secret(client, secret_key, payload)
        logger.info("integration_secret_created", secret_key=secret_key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "ResourceExistsException":
            client.put_secret_value(SecretId=secret_key, SecretString=payload)
            logger.info("integration_secret_updated", secret_key=secret_key)
        else:
            raise


def _get_secret(secret_key: str) -> dict:
    """Same shape as services/acp_s4_blog/cms/publisher.py::_get_cms_creds() — arbitrary
    secret_key at call time, no caching (a connect/test/publish action is a rare, deliberate
    tenant click, not a hot path). Sync boto3: callers run it through asyncio.to_thread (AA-859)."""
    client = _sm_client()
    return json.loads(client.get_secret_value(SecretId=secret_key)["SecretString"])


# AA-815 / AA-859 — what disconnect writes over the credentials (see _tombstone_secret below). A row can
# still point at a tombstoned secret: a disconnect whose DELETE failed after the tombstone, or a request
# that read the row just before a concurrent disconnect deleted it. Every credential reader checks for it
# and answers 422 "reconnect", never a KeyError (500) on creds["wp_url"].
_TOMBSTONE = {"disconnected": True}


def is_tombstoned_secret(creds) -> bool:
    return creds == _TOMBSTONE


def reconnect_detail(name: str) -> str:
    return f"{name} was disconnected — reconnect it and try again"


def _row_to_status(row) -> dict:
    config = row["config"]
    if isinstance(config, str):
        config = json.loads(config)
    return {
        "connected": True,
        "site_url": config.get("site_url"),
        "connected_at": row["connected_at"].isoformat() if row["connected_at"] else None,
        "last_verified_at": row["last_verified_at"].isoformat() if row["last_verified_at"] else None,
        "last_verify_error": row["last_verify_error"],
    }


# ── AA-859 W9 — status / connect / test-connection on the tenant pool ─────────────────────────────────
# Behind INTEGRATION_CONNECT_FLAG (aa859:integration_connect_pool), fail closed. S241 D-12: a missing key is
# ON; rollback = SET <key> false, which gives the main pool, one statement per acquire, exactly as before.
# Flag on: aa_app_user with app.tenant_id set LOCAL, so the 237 policy (FOR ALL, USING = WITH CHECK = own
# tenant) holds the boundary even if a WHERE were wrong, and the 241 column grants bound what the writes can
# touch. No tenant connection is ever held across Secrets
# Manager or the remote HTTP call (max_size 2 per task):
#   GET status : one block, the SELECT.
#   POST       : Secrets Manager put first (worker thread, no connection), then one block with the UPSERT.
#   POST /test : block 1 reads secret_key; GetSecretValue + the remote GET with no connection; block 2 the
#                verify UPDATE. A row gone by block 2 (a disconnect in between) is a 404, not a 500.
# SQL lives in these constants so tests can mutate them (forgotten-WHERE checks). integration_type is $2.
_STATUS_SQL = (
    "SELECT config, connected_at, last_verified_at, last_verify_error "
    "FROM shared.tenant_integrations WHERE tenant_id = $1::uuid AND integration_type = $2"
)
# Writes only 241's column grants: INSERT (tenant_id, integration_type, config, secret_key, connected_at)
# and, on conflict, UPDATE (config, secret_key, updated_at). connected_at is set on the first connect only
# (a credential update is not a new connection); tenant_id / integration_type are the conflict key and
# never updated. Adding a column here needs a grant first (else 42501 on the tenant pool).
_CONNECT_UPSERT_SQL = """
    INSERT INTO shared.tenant_integrations
        (tenant_id, integration_type, config, secret_key, connected_at)
    VALUES ($1::uuid, $2, $3::jsonb, $4, now())
    ON CONFLICT (tenant_id, integration_type) DO UPDATE SET
        config = EXCLUDED.config,
        secret_key = EXCLUDED.secret_key,
        updated_at = now()
    RETURNING config, connected_at, last_verified_at, last_verify_error
"""
_TEST_SELECT_SQL = (
    "SELECT config, secret_key FROM shared.tenant_integrations "
    "WHERE tenant_id = $1::uuid AND integration_type = $2"
)
# Success: last_verified_at bumped, error cleared. Failure: last_verify_error set, last_verified_at LEFT
# UNCHANGED (a failed retest must not mark a previously good connection as freshly verified).
_VERIFY_OK_SQL = """
    UPDATE shared.tenant_integrations
    SET last_verified_at = now(), last_verify_error = NULL, updated_at = now()
    WHERE tenant_id = $1::uuid AND integration_type = $2
    RETURNING config, connected_at, last_verified_at, last_verify_error
"""
_VERIFY_FAILED_SQL = """
    UPDATE shared.tenant_integrations
    SET last_verify_error = $3, updated_at = now()
    WHERE tenant_id = $1::uuid AND integration_type = $2
    RETURNING config, connected_at, last_verified_at, last_verify_error
"""


async def _fetch_status_row(request: Request, tenant_id: str, integration_type: str):
    async with acquire_scoped_conn(
        request, tenant_id, INTEGRATION_CONNECT_FLAG, fail_closed=True,
    ) as (conn, used_tenant_pool):
        logger.info("aa859_integration_status", tenant_id=str(tenant_id), integration_type=integration_type,
                    used_tenant_pool=used_tenant_pool)
        return await conn.fetchrow(_STATUS_SQL, tenant_id, integration_type)


async def _upsert_integration(request: Request, tenant_id: str, integration_type: str, config: str,
                              secret_key: str):
    """The DB half of connect; the caller has already written the secret (no connection held then)."""
    async with acquire_scoped_conn(
        request, tenant_id, INTEGRATION_CONNECT_FLAG, fail_closed=True,
    ) as (conn, used_tenant_pool):
        logger.info("aa859_integration_connect", tenant_id=str(tenant_id), integration_type=integration_type,
                    used_tenant_pool=used_tenant_pool)
        return await conn.fetchrow(_CONNECT_UPSERT_SQL, tenant_id, integration_type, config, secret_key)


async def _fetch_test_row(request: Request, tenant_id: str, integration_type: str):
    """Block 1 of test-connection; released before Secrets Manager and the remote call."""
    async with acquire_scoped_conn(
        request, tenant_id, INTEGRATION_CONNECT_FLAG, fail_closed=True,
    ) as (conn, used_tenant_pool):
        logger.info("aa859_integration_test", tenant_id=str(tenant_id), integration_type=integration_type,
                    used_tenant_pool=used_tenant_pool)
        return await conn.fetchrow(_TEST_SELECT_SQL, tenant_id, integration_type)


async def _record_test_result(request: Request, tenant_id: str, integration_type: str, success: bool,
                              message: Optional[str], name: str):
    """Block 2 of test-connection. No row any more (a disconnect between the two blocks) -> 404."""
    async with acquire_scoped_conn(
        request, tenant_id, INTEGRATION_CONNECT_FLAG, fail_closed=True,
    ) as (conn, used_tenant_pool):
        if success:
            updated = await conn.fetchrow(_VERIFY_OK_SQL, tenant_id, integration_type)
        else:
            updated = await conn.fetchrow(_VERIFY_FAILED_SQL, tenant_id, integration_type, message)
    if updated is None:
        logger.warning("aa859_integration_test_row_gone", tenant_id=str(tenant_id),
                       integration_type=integration_type, used_tenant_pool=used_tenant_pool)
        raise HTTPException(status_code=404, detail=f"{name} is not connected yet")
    return updated


@router.get("/wordpress")
async def get_wordpress_status(request: Request, tenant=Depends(get_tenant)):
    """Current connection status — never returns the secret itself, only non-secret config +
    verification state. Used by the FE to decide: show the connect form, or the connected state."""
    row = await _fetch_status_row(request, tenant["sub"], "wordpress")
    if not row:
        return {"connected": False, "site_url": None, "connected_at": None,
                "last_verified_at": None, "last_verify_error": None}
    return _row_to_status(row)


@router.post("/wordpress")
async def save_wordpress(body: SaveWordPressRequest, request: Request, tenant=Depends(get_tenant)):
    """Save/update WordPress credentials. Writes the real credential JSON to Secrets Manager at
    acp/cms/{tenant_id}; the DB row only ever gets site_url + the secret's KEY NAME, never the
    application password. connected_at is set only on first connect (ON CONFLICT leaves it
    alone) — a credential UPDATE isn't a new "connection"."""
    # AA-875: static checks, then one DNS lookup — a host resolving to a private/reserved address is
    # refused here (422, logged as safe_http_blocked). A name that does not resolve yet is still
    # accepted (the test connection classifies it); the connect-time check in safe_http.request()
    # is the real control.
    try:
        wp_url = _normalize_wp_url(body.wp_url)
        await safe_http.check_destination(wp_url, allow_unresolved=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    if not body.username.strip() or not body.app_password.strip():
        raise HTTPException(status_code=422, detail="username and app_password are required")

    tenant_id = tenant["sub"]
    secret_key = f"acp/cms/{tenant_id}"

    try:
        await asyncio.to_thread(_put_secret, secret_key, {
            "wp_url": wp_url, "username": body.username, "app_password": body.app_password,
        })
    except ClientError as exc:
        logger.error("integration_secret_write_failed", tenant_id=tenant_id, error=str(exc))
        raise HTTPException(status_code=502, detail="Could not save credentials — try again")

    row = await _upsert_integration(request, tenant_id, "wordpress", json.dumps({"site_url": wp_url}), secret_key)

    logger.info("wordpress_integration_saved", tenant_id=tenant_id, site_url=wp_url)
    return _row_to_status(row)


def _classify_test_failure(status: Optional[int], exc: Optional[Exception], invalid_200_body: bool = False) -> str:
    if status == 401:
        return "Wrong username or application password"
    if status == 404:
        return "WordPress REST API is not enabled on this site"
    if status == 200 and invalid_200_body:
        # AA-460: a 200 with the wrong shape/content-type is real and common — WAF/anti-bot
        # challenge pages, maintenance pages, and misconfigured catch-all routes all return
        # 200 at arbitrary paths. Live-verify (AA-457-02) confirmed this exact case: InfinityFree's
        # anti-bot layer returns 200/text-html for every request, previously misread as success
        # for correct AND wrong AND garbage credentials alike.
        return "Unexpected response from this URL — verify it's a WordPress site with REST API enabled"
    if status is not None:
        return f"WordPress returned an unexpected response (HTTP {status})"
    return "Could not connect to this WordPress site — check the URL"


@router.post("/wordpress/test")
async def test_wordpress(request: Request, tenant=Depends(get_tenant)):
    """Real connection test — GET {wp_url}/wp-json/wp/v2/users/me with Basic Auth, the standard
    WordPress Application Password smoke-test. Success -> last_verified_at bumped, error cleared.
    Failure -> last_verify_error set with a classified message, last_verified_at LEFT UNCHANGED
    (a failed retest must not silently mark a previously-good connection as freshly verified)."""
    tenant_id = tenant["sub"]

    row = await _fetch_test_row(request, tenant_id, "wordpress")
    if not row or not row["secret_key"]:
        raise HTTPException(status_code=404, detail="WordPress is not connected yet")

    try:
        creds = await asyncio.to_thread(_get_secret, row["secret_key"])
    except ClientError as exc:
        # AA-457 live-verify (24/08/2026) hit this path via a real, unrelated IAM gap
        # (ECS task role missing secretsmanager:CreateSecret) and this branch logged nothing,
        # making the 502 hard to diagnose from CloudWatch alone — logging added after that.
        logger.error("integration_secret_read_failed", tenant_id=tenant_id,
                     secret_key=row["secret_key"], error=str(exc))
        raise HTTPException(status_code=502, detail="Could not read saved credentials — try reconnecting")
    if is_tombstoned_secret(creds):
        raise HTTPException(status_code=422, detail=reconnect_detail("WordPress"))

    try:
        wp_url = _normalize_wp_url(creds["wp_url"])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    status_code: Optional[int] = None
    error: Optional[Exception] = None
    invalid_200_body = False
    try:
        resp = await safe_http.request(
            "GET", f"{wp_url}/wp-json/wp/v2/users/me",
            auth=aiohttp.BasicAuth(creds["username"], creds["app_password"]), timeout=_TEST_TIMEOUT_S,
        )
        status_code = resp.status
        if status_code == 200:
            # AA-460: status 200 alone doesn't mean this is real WordPress — a WAF/
            # anti-bot challenge page, a maintenance page, or a misconfigured catch-all
            # route can all return 200 at this exact path (confirmed live, AA-457-02:
            # InfinityFree's anti-bot layer did exactly this for every credential tried,
            # correct and wrong alike). Require content-type + real WordPress user-object
            # shape (an "id" field) before trusting it.
            content_type = resp.headers.get("content-type", "")
            body_text = resp.text()
            parsed_body = None
            if content_type.startswith("application/json"):
                try:
                    parsed_body = json.loads(body_text)
                except (json.JSONDecodeError, ValueError):
                    parsed_body = None
            if not (isinstance(parsed_body, dict) and "id" in parsed_body):
                invalid_200_body = True
    except safe_http.UnsafeURLError as exc:
        # AA-875: the site (or a redirect from it) resolves to a private/reserved address — refused
        # before any connection, logged by safe_http as safe_http_blocked. Same 422 as the static check.
        logger.warning("wordpress_test_connection_blocked", tenant_id=tenant_id, error=str(exc))
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:  # noqa: BLE001 — classified below, any network failure lands here
        error = exc

    success = status_code == 200 and not invalid_200_body
    message = None if success else _classify_test_failure(status_code, error, invalid_200_body)

    updated = await _record_test_result(request, tenant_id, "wordpress", success, message, "WordPress")

    logger.info("wordpress_test_connection", tenant_id=tenant_id, success=success,
                status_code=status_code, error=str(error) if error else None)

    result = _row_to_status(updated)
    result["success"] = success
    return result


# ── AA-462 — Facebook (T11's first non-blog channel) ────────────────────────────────────────
# Mirrors the WordPress save/status/test shape above exactly (same table, same secret-never-
# touches-Postgres principle, same AA-460 don't-trust-bare-200 lesson) — the generalization
# migration 117 already anticipated ("this table is meant to hold more than just WordPress
# later"), so no new migration needed. secret_key uses a distinct acp/social/{tenant_id} prefix
# (not acp/cms/{tenant_id}) — a Page Access Token isn't a CMS credential, and a tenant
# connecting both WordPress and Facebook needs two independent secrets, not one shared blob.


class SaveFacebookRequest(BaseModel):
    page_id: str
    page_access_token: str


def _fb_row_to_status(row) -> dict:
    config = row["config"]
    if isinstance(config, str):
        config = json.loads(config)
    return {
        "connected": True,
        "page_id": config.get("page_id"),
        "connected_at": row["connected_at"].isoformat() if row["connected_at"] else None,
        "last_verified_at": row["last_verified_at"].isoformat() if row["last_verified_at"] else None,
        "last_verify_error": row["last_verify_error"],
    }


@router.get("/facebook")
async def get_facebook_status(request: Request, tenant=Depends(get_tenant)):
    row = await _fetch_status_row(request, tenant["sub"], "facebook")
    if not row:
        return {"connected": False, "page_id": None, "connected_at": None,
                "last_verified_at": None, "last_verify_error": None}
    return _fb_row_to_status(row)


@router.post("/facebook")
async def save_facebook(body: SaveFacebookRequest, request: Request, tenant=Depends(get_tenant)):
    """Save/update Facebook Page credentials. The Page Access Token never touches Postgres —
    written to Secrets Manager at acp/social/{tenant_id}; the DB row only ever holds the
    non-secret page_id + the secret's KEY NAME. connected_at set only on first connect."""
    if not body.page_id.strip() or not body.page_access_token.strip():
        raise HTTPException(status_code=422, detail="page_id and page_access_token are required")

    tenant_id = tenant["sub"]
    secret_key = f"acp/social/{tenant_id}"

    try:
        await asyncio.to_thread(_put_secret, secret_key, {
            "page_id": body.page_id.strip(), "page_access_token": body.page_access_token.strip(),
        })
    except ClientError as exc:
        logger.error("integration_secret_write_failed", tenant_id=tenant_id, error=str(exc))
        raise HTTPException(status_code=502, detail="Could not save credentials — try again")

    row = await _upsert_integration(request, tenant_id, "facebook", json.dumps({"page_id": body.page_id.strip()}),
                                    secret_key)

    logger.info("facebook_integration_saved", tenant_id=tenant_id, page_id=body.page_id)
    return _fb_row_to_status(row)


def _classify_facebook_test_failure(status, body: Optional[dict]) -> str:
    if isinstance(body, dict) and "error" in body:
        err = body["error"]
        code = err.get("code")
        if code in (190,):  # OAuthException — expired/invalid token
            return "Invalid or expired Page Access Token"
        if code in (100,):  # Unsupported get request — usually a bad page_id
            return "Facebook Page not found — check the Page ID"
        return f"Facebook returned an error: {err.get('message', 'unknown')}"
    if status is not None:
        return f"Facebook returned an unexpected response (HTTP {status})"
    return "Could not connect to the Facebook Graph API"


@router.post("/facebook/test")
async def test_facebook(request: Request, tenant=Depends(get_tenant)):
    """Real connection test — GET /{page_id}?fields=id,name&access_token=... (the standard Graph
    API token/page smoke-test, same idea as WordPress's own /users/me check). Success ->
    last_verified_at bumped; failure -> last_verify_error set, last_verified_at unchanged."""
    tenant_id = tenant["sub"]

    row = await _fetch_test_row(request, tenant_id, "facebook")
    if not row or not row["secret_key"]:
        raise HTTPException(status_code=404, detail="Facebook is not connected yet")

    try:
        creds = await asyncio.to_thread(_get_secret, row["secret_key"])
    except ClientError as exc:
        logger.error("integration_secret_read_failed", tenant_id=tenant_id,
                     secret_key=row["secret_key"], error=str(exc))
        raise HTTPException(status_code=502, detail="Could not read saved credentials — try reconnecting")
    if is_tombstoned_secret(creds):
        raise HTTPException(status_code=422, detail=reconnect_detail("Facebook"))

    status_code: Optional[int] = None
    parsed_body: Optional[dict] = None
    try:
        params = {"fields": "id,name", "access_token": creds["page_access_token"]}
        # AA-875: fixed Graph host; the tenant's page_id is one percent-encoded path segment.
        resp = await safe_http.request(
            "GET", f"https://graph.facebook.com/{quote(str(creds['page_id']), safe='')}",
            params=params, timeout=_TEST_TIMEOUT_S,
        )
        status_code = resp.status
        content_type = resp.headers.get("content-type", "")
        body_text = resp.text()
        if content_type.startswith("application/json"):
            try:
                parsed_body = json.loads(body_text)
            except (json.JSONDecodeError, ValueError):
                parsed_body = None
    except Exception:  # noqa: BLE001 — classified below (status_code stays None -> generic message)
        pass

    success = (
        status_code == 200 and isinstance(parsed_body, dict)
        and "id" in parsed_body and "error" not in parsed_body
    )
    message = None if success else _classify_facebook_test_failure(status_code, parsed_body)

    updated = await _record_test_result(request, tenant_id, "facebook", success, message, "Facebook")

    logger.info("facebook_test_connection", tenant_id=tenant_id, success=success, status_code=status_code)

    result = _fb_row_to_status(updated)
    result["success"] = success
    return result


# ── AA-815 — disconnect (WordPress + Facebook) ──────────────────────────────────────────────
# Deletes the shared.tenant_integrations row and overwrites the secret with a tombstone via
# PutSecretValue. Not DeleteSecret: the ECS task role is granted only CreateSecret/PutSecretValue
# on acp/cms/* and acp/social/* (AA-CIS-Infra modules/ecs/main.tf), and a reconnect reuses the
# same secret name through _put_secret() anyway.
#
# AA-859 (item 6) — two short transactions around the tombstone, so no tenant connection is held across
# Secrets Manager (the tenant pool has 1-2 connections per task; AA-817's single transaction held one
# for up to ~16 s on a slow PutSecretValue):
#   1. read secret_key + updated_at; release. No row -> 200 disconnected=false.
#   2. tombstone, no connection held. Failure -> 502, the row and the credentials stay intact.
#   3. DELETE exactly the row read in step 1 (same updated_at). 0 rows -> re-SELECT in the same
#      transaction: gone -> 200 disconnected=false + aa859_integration_disconnect_raced (a double click:
#      the other request deleted it); still visible -> 503 aa817_integration_disconnect_row_mismatch (RLS
#      refused the DELETE, or a reconnect/test changed updated_at), credentials already tombstoned.
#   4. audit on MAIN after commit (best-effort).
# Step 3 failing after step 2 (no tenant connection, connection drop, COMMIT error) is logged as
# aa859_integration_disconnect_tombstoned_not_deleted: the row stays with dead credentials (every
# credential reader answers 422 "reconnect" on a tombstone) and a retry of the disconnect heals it.

_DISCONNECTED_STATUS = {
    "wordpress": {"connected": False, "site_url": None, "connected_at": None,
                  "last_verified_at": None, "last_verify_error": None},
    "facebook": {"connected": False, "page_id": None, "connected_at": None,
                 "last_verified_at": None, "last_verify_error": None},
}


# Bounded, so one disconnect cannot hang on botocore's default 60 s x retries.
_TOMBSTONE_SM_CONFIG = BotoConfig(connect_timeout=3, read_timeout=5,
                                  retries={"mode": "standard", "total_max_attempts": 2})  # <= ~16 s


def _tombstone_secret(secret_key: str) -> None:
    try:
        _sm_client(_TOMBSTONE_SM_CONFIG).put_secret_value(
            SecretId=secret_key, SecretString=json.dumps(_TOMBSTONE))
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") != "ResourceNotFoundException":
            raise


# Step 1, and the re-SELECT of step 3.
_SELECT_INTEGRATION_SQL = (
    "SELECT secret_key, updated_at FROM shared.tenant_integrations "
    "WHERE tenant_id = $1::uuid AND integration_type = $2"
)
# Step 3: only the row step 1 read (a reconnect in between changes updated_at and is not deleted).
_DELETE_INTEGRATION_SQL = (
    "DELETE FROM shared.tenant_integrations "
    "WHERE tenant_id = $1::uuid AND integration_type = $2 AND updated_at = $3 RETURNING secret_key"
)


async def _disconnect(request: Request, tenant_id: str, integration_type: str) -> dict:
    pool = request.app.state.pool
    ids = {"tenant_id": str(tenant_id), "integration_type": integration_type}

    # 1. read the row (short transaction; the tenant pool path is acquire_scoped_conn's own, GUC LOCAL)
    async with acquire_scoped_conn(
        request, tenant_id, INTEGRATION_DISCONNECT_FLAG, fail_closed=True,
    ) as (conn, used_tenant_pool):
        logger.info("aa817_integration_disconnect", **ids, used_tenant_pool=used_tenant_pool)
        async with (nullcontext() if used_tenant_pool else conn.transaction()):
            row = await conn.fetchrow(_SELECT_INTEGRATION_SQL, tenant_id, integration_type)
    if not row:  # idempotent: already disconnected
        return {**_DISCONNECTED_STATUS[integration_type], "disconnected": False}

    # 2. tombstone the credentials with no connection held
    tombstoned = False
    if row["secret_key"]:
        try:
            await asyncio.to_thread(_tombstone_secret, row["secret_key"])
        except (ClientError, BotoCoreError) as exc:  # BotoCoreError: the bounded timeouts
            logger.error("integration_secret_tombstone_failed", **ids, error=str(exc))
            raise HTTPException(status_code=502, detail="Could not remove saved credentials — try again")
        tombstoned = True

    # 3. delete exactly that row (second short transaction)
    try:
        async with acquire_scoped_conn(
            request, tenant_id, INTEGRATION_DISCONNECT_FLAG, fail_closed=True,
        ) as (conn, used_tenant_pool):
            async with (nullcontext() if used_tenant_pool else conn.transaction()):
                deleted = await conn.fetchrow(_DELETE_INTEGRATION_SQL, tenant_id, integration_type,
                                              row["updated_at"])
                if deleted is not None:
                    outcome = "deleted"
                elif await conn.fetchrow(_SELECT_INTEGRATION_SQL, tenant_id, integration_type) is None:
                    outcome = "raced"
                else:
                    outcome = "row_mismatch"
    except Exception as exc:
        if tombstoned:
            logger.error("aa859_integration_disconnect_tombstoned_not_deleted", **ids, error=repr(exc))
        raise

    if outcome == "row_mismatch":
        logger.error("aa817_integration_disconnect_row_mismatch", **ids, rows_deleted=0,
                     tombstoned=tombstoned, used_tenant_pool=used_tenant_pool)
        raise HTTPException(status_code=503, detail="Could not disconnect right now — try again")
    if outcome == "raced":  # another request (double click) deleted it between steps 1 and 3
        logger.info("aa859_integration_disconnect_raced", **ids, used_tenant_pool=used_tenant_pool)
        return {**_DISCONNECTED_STATUS[integration_type], "disconnected": False}

    logger.info("integration_disconnected", **ids)
    # 4. AA-859 MAIN exception: audit_log has no RLS; written after the tenant transaction committed.
    try:  # best-effort: the disconnect already happened, a lost audit row must not undo the answer
        await write_audit_log(
            pool, tenant_id=str(tenant_id), actor=f"tenant:{tenant_id}",
            action=TenantAuditAction.INTEGRATION_DISCONNECTED, resource_type="tenant_integration",
            resource_id=integration_type, details={"integration_type": integration_type},
        )
    except Exception as exc:
        logger.warning("integration_disconnect_audit_failed", tenant_id=tenant_id, error=str(exc))
    return {**_DISCONNECTED_STATUS[integration_type], "disconnected": True}


@router.delete("/wordpress")
async def disconnect_wordpress(request: Request, tenant=Depends(get_tenant)):
    return await _disconnect(request, tenant["sub"], "wordpress")


@router.delete("/facebook")
async def disconnect_facebook(request: Request, tenant=Depends(get_tenant)):
    return await _disconnect(request, tenant["sub"], "facebook")


__all__ = ["router"]
