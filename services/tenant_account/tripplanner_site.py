"""AA-1038 R5 slice 3 follow-up (S272) — the lead route of a tenant's TripPlanner site, edited on Tenant 360.

CIS 390 gave ``shared.tenant_tripplanner_site`` the lead route of a tenant WITHOUT the CRM add-on: ``lead_channel``
(none | webhook | email), ``lead_webhook_url`` and ``lead_email``. Its CHECK only asks for ``https://`` and a host of
``[A-Za-z0-9.-]``, so ``https://127.0.0.1/hook`` or ``https://10.0.3.7:8443/leads`` could be stored and TripPlanner
would then refuse every lead of that tenant at send time (``webhook_target_problem``: 503, nothing stored). The editor
here refuses such a target when it is written:

* :func:`webhook_url_problem` — not https, not the CHECK's shape, longer than 500 characters, an IP literal that is not
  a global unicast address (private, loopback, link-local, CGNAT, multicast, unspecified, reserved; IPv4 and IPv6,
  IPv4-mapped / NAT64 / 6to4 / IPv4-compatible IPv6 unwrapped, the legacy IPv4 spellings ``127.1``, ``2130706433``,
  ``0x7f.0.0.1`` included) or a host name that is plainly internal (one label, ``localhost``, ``*.local``,
  ``*.internal`` ...). No DNS lookup here: a name may resolve differently later, so TripPlanner checks the resolved
  addresses again before it stores a lead and before each POST (``public_address_check``).
* :func:`email_problem` — the CHECK's shape and length.
* :func:`lead_route` / :func:`set_lead_route` — read and write the three columns (the row is created with the table's
  defaults when the tenant has none yet), audited ``tenant.tripplanner_lead_route_changed`` (before / after; the URL
  and the address are the agency's business targets, never a traveller's).

Routes: ``api/routers/admin_tenant_subscription.py`` (GET / PUT ``/admin/tenants/{id}/tripplanner-site/lead-route``).
A refusal is :class:`LeadRouteError` (status 422 with the field it is about; 404 / 409 for the tenant).

AA-1139 (the TripPlanner module of the agency app; contract tenant.addons.v1 1.1, ``api/routers/tenant_addons.py``):
the agency's owner edits the same route from the agency app through the CRM (actor ``crm-member:<id>``), with the same
checks, plus the planner's appearance:

* :func:`email_problem` also refuses an address whose domain is plainly internal (``*.local``, ``*.internal``,
  ``localhost`` ... the webhook host rule, ``lead_email_not_public``), for staff and agency alike;
* :func:`validate_appearance` / :func:`set_appearance` — the theme (only the kit's brand tokens,
  :data:`THEME_TOKENS`, each ``#rrggbb``; an empty object = the kit's colours) and the locale (en | vi), audited
  ``tenant.tripplanner_appearance_changed``;
* :func:`module_view` — what the module page shows: the planner addresses (``planner_site``), every custom domain with
  its state, the stored route and the channel leads take now (``crm`` while ``crm.core`` is live, as the CIS 390 view
  resolves it), the theme, the locale and the month's AI sessions quota (``tp.ai_sessions``; null = no limit).

AA-1486 (contract 1.3, columns of CIS 580): the agency's own introduction and logo on the planner's start page, for the
same person and with the same audit action as the look, never through :func:`set_appearance` (an older client must not
be able to wipe them):

* :func:`clean_intro` / :func:`set_intro`: plain text in one paragraph; blank clears it;
* :func:`set_logo`: the picture is read and rendered first (``planner_logo.render``, no connection held), then stored
  and recorded in one transaction under the row lock: when S3 fails nothing changed;
* :func:`remove_logo`: the row stops showing the logo at once and keeps ``logo_key``, so an erasure can list the file;
* :func:`settle_logo_file`: after the answer, best effort: a removed logo is closed for the CDN and the edge copies are
  dropped.
"""
from __future__ import annotations

import ipaddress
import json
import re
import socket
import unicodedata
import urllib.parse
from typing import Any, Optional

import structlog

from services.photos.cdn_state import run_to_end
from services.acp_shared.audit_log import AdminTenantAuditAction, write_audit_log
from services.tenant_account import crm_agency, planner_logo

logger = structlog.get_logger()

LEAD_ROUTE_CHANGED = AdminTenantAuditAction.TRIPPLANNER_LEAD_ROUTE_CHANGED
CHANNELS = ("none", "webhook", "email")

WEBHOOK_URL_MAX = 500
EMAIL_MAX = 254
# The CIS 390 CHECKs (tenant_tripplanner_site_lead_webhook_chk / _lead_email_chk), matched in full (fullmatch: a
# trailing newline is not a match, as in Postgres).
_WEBHOOK_SHAPE = re.compile(r"https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[^\s]*)?")
_EMAIL_SHAPE = re.compile(r"[^@\s]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,63}")

# Host names that only ever mean "inside some network": RFC 6761 / 6762 / 8375, the ICANN private-use .internal and
# the names corporate resolvers answer for. Matched as the whole name or its last labels.
INTERNAL_SUFFIXES = ("localhost", "local", "internal", "localdomain", "home.arpa", "lan", "intranet", "corp", "home")
_DIGITS = frozenset("0123456789")
_HEX_DIGITS = frozenset("0123456789abcdef")
_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")

# Error codes (the ``detail`` of a 422) and the field each is about.
URL_REQUIRED = "lead_webhook_url_required"
URL_TOO_LONG = "lead_webhook_url_too_long"
URL_NOT_HTTPS = "lead_webhook_url_not_https"
URL_INVALID = "lead_webhook_url_invalid"
URL_NOT_PUBLIC = "lead_webhook_url_not_public"
EMAIL_REQUIRED = "lead_email_required"
EMAIL_INVALID = "lead_email_invalid"
EMAIL_NOT_PUBLIC = "lead_email_not_public"
MESSAGES = {
    URL_REQUIRED: "A webhook route needs the agency's https URL.",
    URL_TOO_LONG: f"The webhook URL is longer than {WEBHOOK_URL_MAX} characters.",
    URL_NOT_HTTPS: "The webhook URL must start with https://.",
    URL_INVALID: "The webhook URL must be https://<host name>[:port][/path] with a public host name "
                 "(letters, digits, dots and hyphens).",
    URL_NOT_PUBLIC: "The webhook URL points to a private or internal address (a private, loopback, link-local or "
                    "reserved IP, or an internal host name). Use the agency's public https endpoint.",
    EMAIL_REQUIRED: "An e-mail route needs the agency's address.",
    EMAIL_INVALID: f"Enter one e-mail address of the agency (at most {EMAIL_MAX} characters).",
    EMAIL_NOT_PUBLIC: "The e-mail address has an internal domain (such as .local or .internal). Use an address the "
                      "agency receives mail at on the internet.",
}


class LeadRouteError(ValueError):
    """A route the editor refuses; ``code`` is stable, ``field`` the body field it is about (None: the tenant)."""

    def __init__(self, code: str, field: Optional[str] = None, status: int = 422, message: Optional[str] = None):
        super().__init__(code, field, status, message)
        self.code = code
        self.field = field
        self.status = status
        self.message = message or MESSAGES.get(code, code)


# ── pure checks ─────────────────────────────────────────────────────────────────────────────────────────────────

def ip_is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True only for a global unicast address. An IPv6 address that carries an IPv4 one (IPv4-mapped, NAT64
    64:ff9b::/96, 6to4, IPv4-compatible ::a.b.c.d) is judged by that IPv4 address, as TripPlanner's
    ``public_address_check`` does for the mapped form."""
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip in _NAT64:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        elif ip.sixtofour is not None:
            ip = ip.sixtofour
        elif int(ip) >> 32 == 0 and int(ip) > 1:  # IPv4-compatible ::a.b.c.d (deprecated; :: and ::1 stay IPv6)
            ip = ipaddress.IPv4Address(int(ip))
    return bool(ip.is_global) and not ip.is_multicast


def is_legacy_ipv4_spelling(host: str) -> bool:
    """1 to 4 dot-separated labels, each decimal / octal digits (``[0-9]+``) or hex (``0x[0-9a-f]*``): a host the
    resolver library reads as an IPv4 address (inet_aton). One linear pass with no regex (AA-1114: the former pattern
    was a polynomial ReDoS, CodeQL py/polynomial-redos #60); case-sensitive like it (``urlsplit`` lower-cases the
    host)."""
    labels = host.split(".")
    if len(labels) > 4:
        return False
    for label in labels:
        if label.startswith("0x"):
            if not _HEX_DIGITS.issuperset(label[2:]):
                return False
        elif not label or not _DIGITS.issuperset(label):
            return False
    return True


def host_ip(host: str) -> Optional[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """The address a host spells, without any lookup: an IPv4 / IPv6 literal (an IPv6 zone dropped), or a legacy
    IPv4 spelling the resolver library accepts (``127.1``, ``2130706433``, ``0x7f.0.0.1``, ``0177.0.0.1``). None for a
    host name. ValueError for an all-numeric host no resolver reads as an address (``999.1.1.1``)."""
    try:
        return ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        pass
    if is_legacy_ipv4_spelling(host):
        try:
            return ipaddress.IPv4Address(socket.inet_aton(host))  # parses only; never a DNS query
        except OSError:
            raise ValueError("not an address") from None
    return None


def host_is_internal_name(host: str) -> bool:
    """A host name that cannot be a public internet name: one label (resolved through a search domain), or
    ``localhost`` / ``*.local`` / ``*.internal`` / the other :data:`INTERNAL_SUFFIXES`."""
    name = host.rstrip(".").lower()
    if "." not in name:
        return True
    return any(name == s or name.endswith("." + s) for s in INTERNAL_SUFFIXES)


def webhook_url_problem(url: str) -> Optional[str]:
    """None when ``url`` may be stored as a tenant's lead webhook, else the error code. Order: length, https, the
    host (an IP literal must be public, a name must not be internal), then the CIS 390 CHECK shape."""
    if len(url) > WEBHOOK_URL_MAX:
        return URL_TOO_LONG
    if not url.startswith("https://"):
        return URL_NOT_HTTPS
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname or ""
        parts.port  # noqa: B018 — raises ValueError on a port out of range
    except ValueError:
        return URL_INVALID
    if not host:
        return URL_INVALID
    # A trailing root dot ("127.0.0.1.", "10.0.0.1..") is still the same address to getaddrinfo and to WHATWG URL
    # parsers, so every host check below reads the name without it.
    host = host.rstrip(".")
    if not host:
        return URL_INVALID
    try:
        ip = host_ip(host)
    except ValueError:
        return URL_INVALID
    if ip is not None:
        if not ip_is_public(ip):
            return URL_NOT_PUBLIC
    elif host_is_internal_name(host):
        return URL_NOT_PUBLIC
    elif host.rsplit(".", 1)[-1].isdigit():
        return URL_INVALID  # a name whose last label is a number is read as an address by URL parsers
    if not _WEBHOOK_SHAPE.fullmatch(url) or parts.username is not None or parts.password is not None:
        return URL_INVALID  # incl. a public IPv6 literal: the CHECK takes [A-Za-z0-9.-] hosts only
    return None


def email_problem(email: str) -> Optional[str]:
    """None when ``email`` may be stored as a tenant's lead address: the CIS 390 CHECK's shape and length, and a
    domain that is not plainly internal (the webhook host rule, :func:`host_is_internal_name`; AA-1139)."""
    if len(email) > EMAIL_MAX or not _EMAIL_SHAPE.fullmatch(email):
        return EMAIL_INVALID
    if host_is_internal_name(email.rsplit("@", 1)[1]):
        return EMAIL_NOT_PUBLIC
    return None


def _clean(v: Any) -> Optional[str]:
    if v is None:
        return None
    if not isinstance(v, str):
        raise LeadRouteError("invalid_value")
    v = v.strip()
    return v or None


def validate_route(channel: Any, webhook_url: Any, email: Any) -> tuple[str, Optional[str], Optional[str]]:
    """The values to store, or :class:`LeadRouteError`. A target is checked whenever it is given, also when the
    channel does not use it (it is stored and becomes live the moment the channel is switched)."""
    if channel not in CHANNELS:
        raise LeadRouteError("lead_channel_invalid", "lead_channel", message="lead_channel is none, webhook or email.")
    try:
        url = _clean(webhook_url)
    except LeadRouteError:
        raise LeadRouteError(URL_INVALID, "lead_webhook_url") from None
    try:
        mail = _clean(email)
    except LeadRouteError:
        raise LeadRouteError(EMAIL_INVALID, "lead_email") from None
    if url is not None and (code := webhook_url_problem(url)):
        raise LeadRouteError(code, "lead_webhook_url")
    if mail is not None and (code := email_problem(mail)):
        raise LeadRouteError(code, "lead_email")
    if channel == "webhook" and url is None:
        raise LeadRouteError(URL_REQUIRED, "lead_webhook_url")
    if channel == "email" and mail is None:
        raise LeadRouteError(EMAIL_REQUIRED, "lead_email")
    return channel, url, mail


# ── database ────────────────────────────────────────────────────────────────────────────────────────────────────

TENANT_SQL = "SELECT account_status FROM shared.tenants WHERE tenant_id = $1::uuid"
TENANT_LOCK_SQL = TENANT_SQL + " FOR UPDATE"
HAS_TRIPPLANNER_SQL = """
    SELECT EXISTS (SELECT 1 FROM shared.tenant_subscription
                    WHERE tenant_id = $1::uuid AND product = 'tripplanner' AND status <> 'canceled') AS has_tripplanner
"""
ROUTE_SQL = """
    SELECT lead_channel, lead_webhook_url, lead_email, updated_at, updated_by
      FROM shared.tenant_tripplanner_site WHERE tenant_id = $1::uuid
"""
UPSERT_SQL = """
    INSERT INTO shared.tenant_tripplanner_site (tenant_id, lead_channel, lead_webhook_url, lead_email, updated_by)
    VALUES ($1::uuid, $2, $3, $4, $5)
    ON CONFLICT (tenant_id) DO UPDATE
       SET lead_channel = EXCLUDED.lead_channel, lead_webhook_url = EXCLUDED.lead_webhook_url,
           lead_email = EXCLUDED.lead_email, updated_by = EXCLUDED.updated_by, updated_at = now()
"""


def _route(row: Any) -> dict:
    if row is None:
        return {"site": False, "lead_channel": "none", "lead_webhook_url": None, "lead_email": None,
                "updated_at": None, "updated_by": None}
    at = row["updated_at"]
    return {"site": True, "lead_channel": row["lead_channel"], "lead_webhook_url": row["lead_webhook_url"],
            "lead_email": row["lead_email"], "updated_at": at.isoformat() if at is not None else None,
            "updated_by": row["updated_by"]}


async def lead_route(conn, tenant_id: str) -> Optional[dict]:
    """The tenant's stored lead route (``site`` false = no site row yet: channel none), or None for no tenant."""
    if await conn.fetchval(TENANT_SQL, tenant_id) is None:
        return None
    has_tp = bool(await conn.fetchval(HAS_TRIPPLANNER_SQL, tenant_id))
    # AA-1160: whether the CRM proved the tenant's agency lately (CIS 474, cis.tenant.crm_agency_seen_hours): with the
    # CRM add-on but no live agency, the leads take the stored route below.
    return {"tenant_id": tenant_id, "has_tripplanner": has_tp, **_route(await conn.fetchrow(ROUTE_SQL, tenant_id)),
            "crm_agency": await crm_agency.has_agency(conn, tenant_id)}


async def set_lead_route(conn, tenant_id: str, *, channel: Any, webhook_url: Any, email: Any, actor: str,
                         require_active_planner: bool = False) -> dict:
    """Validate and store the route (creating the site row with its defaults when absent); audited.
    ``require_active_planner`` (the agency's own edit, :func:`set_agency_lead_route`): the active Trip planner check
    runs inside this transaction, after the tenant row is locked, so a cancel cannot land between check and write."""
    channel, url, mail = validate_route(channel, webhook_url, email)
    async with conn.transaction():
        await conn.execute("SELECT set_config('aa.actor', $1, true)", actor)
        if require_active_planner:
            await _require_active_planner(conn, tenant_id)
        else:
            status = await conn.fetchval(TENANT_LOCK_SQL, tenant_id)
            if status is None:
                raise LeadRouteError("tenant_not_found", status=404, message="no tenant with this id")
            if status in ("offboarding", "closed"):
                raise LeadRouteError("tenant_offboarded", status=409, message="restore the tenant first")
        before = _route(await conn.fetchrow(ROUTE_SQL + " FOR UPDATE", tenant_id))
        await conn.execute(UPSERT_SQL, tenant_id, channel, url, mail, actor[:64])
        after = _route(await conn.fetchrow(ROUTE_SQL, tenant_id))
        keys = ("lead_channel", "lead_webhook_url", "lead_email")
        await write_audit_log(conn, tenant_id=tenant_id, actor=actor, action=LEAD_ROUTE_CHANGED,
                              resource_type="tenant", resource_id=tenant_id,
                              details=json.loads(json.dumps({"before": {k: before[k] for k in keys},
                                                             "after": {k: after[k] for k in keys}})))
    has_tp = bool(await conn.fetchval(HAS_TRIPPLANNER_SQL, tenant_id))
    return {"tenant_id": tenant_id, "has_tripplanner": has_tp, **after}


# ── AA-1139: the agency app's TripPlanner module ────────────────────────────────────────────────────────────────

APPEARANCE_CHANGED = AdminTenantAuditAction.TRIPPLANNER_APPEARANCE_CHANGED
# The kit tokens a tenant theme may set (frontend/app/_kit/core/brandTheme.ts BRAND_TOKENS; the CIS 379 CHECK accepts
# any token-shaped name, this editor only those the brand layer uses).
THEME_TOKENS = ("accent", "accent-deep", "accent-soft", "accent-tint", "accent-border", "on-accent")
LOCALES = ("en", "vi")
_HEX = re.compile(r"#[0-9a-fA-F]{6}")

ACTIVE_TP_SQL = """
    SELECT EXISTS (SELECT 1 FROM shared.tenant_subscription
                    WHERE tenant_id = $1::uuid AND product = 'tripplanner' AND status <> 'canceled') AS active
"""
APPEARANCE_SQL = """
    SELECT theme, locale, updated_at, updated_by FROM shared.tenant_tripplanner_site WHERE tenant_id = $1::uuid
"""
UPSERT_APPEARANCE_SQL = """
    INSERT INTO shared.tenant_tripplanner_site (tenant_id, theme, locale, updated_by)
    VALUES ($1::uuid, $2::jsonb, $3, $4)
    ON CONFLICT (tenant_id) DO UPDATE
       SET theme = EXCLUDED.theme, locale = EXCLUDED.locale, updated_by = EXCLUDED.updated_by, updated_at = now()
"""
MODULE_SQL = """
    SELECT t.account_status IN ('trial', 'active', 'past_due') AS in_service,
           EXISTS (SELECT 1 FROM shared.v_tenant_entitlement_resolved r
                    WHERE r.tenant_id = t.tenant_id AND r.feature_key = 'crm.core') AS crm_core,
           {crm_agency} AS crm_agency,
           (SELECT r.limit_value FROM shared.v_tenant_entitlement_resolved r
             WHERE r.tenant_id = t.tenant_id AND r.feature_key = 'tp.ai_sessions' LIMIT 1) AS ai_sessions_monthly,
           ARRAY(SELECT jsonb_build_object('domain', d.domain, 'status', d.status)
                   FROM shared.tenant_tripplanner_domain d
                  WHERE d.tenant_id = t.tenant_id AND d.status <> 'removing'
                  ORDER BY d.domain) AS domains
      FROM shared.tenants t
     WHERE t.tenant_id = $1::uuid
""".replace("{crm_agency}", crm_agency.LIVE_SQL.format(n=2))   # $2 = crm_agency.seen_hours() (AA-1160)


def validate_appearance(theme: Any, locale: Any) -> tuple[dict, str]:
    """The theme and locale to store, or :class:`LeadRouteError` (422 with the field). The theme: an object of
    :data:`THEME_TOKENS` -> ``#rrggbb`` (stored lower-case; an empty object = the kit's own colours)."""
    if locale not in LOCALES:
        raise LeadRouteError("locale_invalid", "locale", message="locale is en or vi.")
    if not isinstance(theme, dict):
        raise LeadRouteError("theme_invalid", "theme", message="theme is an object of brand token -> #rrggbb.")
    out: dict[str, str] = {}
    for key, value in theme.items():
        if key not in THEME_TOKENS:
            raise LeadRouteError("theme_token_unknown", "theme",
                                 message=f"theme names only these tokens: {', '.join(THEME_TOKENS)}.")
        if not isinstance(value, str) or not _HEX.fullmatch(value):
            raise LeadRouteError("theme_colour_invalid", "theme", message="each theme colour is #rrggbb.")
        out[key] = value.lower()
    return out, locale


def _appearance(row: Any) -> dict:
    if row is None:
        return {"theme": {}, "locale": "en"}
    theme = row["theme"]
    if isinstance(theme, str):
        theme = json.loads(theme)
    return {"theme": dict(theme or {}), "locale": row["locale"]}


async def _require_active_planner(conn, tenant_id: str) -> None:
    status = await conn.fetchval(TENANT_LOCK_SQL, tenant_id)
    if status is None:
        raise LeadRouteError("tenant_not_found", status=404, message="no tenant with this id")
    if status in ("offboarding", "closed"):
        raise LeadRouteError("tenant_offboarded", status=409, message="the account is closing")
    if not await conn.fetchval(ACTIVE_TP_SQL, tenant_id):
        raise LeadRouteError("tripplanner_not_active", status=409, message="the agency has no Trip planner add-on")


async def set_appearance(conn, tenant_id: str, *, theme: Any, locale: Any, actor: str) -> dict:
    """Validate and store the planner's theme and locale (creating the site row with the table's defaults when absent;
    the lead route is kept); audited with before / after. Only for a tenant with an active Trip planner."""
    theme_v, locale_v = validate_appearance(theme, locale)
    async with conn.transaction():
        await conn.execute("SELECT set_config('aa.actor', $1, true)", actor)
        await _require_active_planner(conn, tenant_id)
        before = _appearance(await conn.fetchrow(APPEARANCE_SQL + " FOR UPDATE", tenant_id))
        await conn.execute(UPSERT_APPEARANCE_SQL, tenant_id, json.dumps(theme_v), locale_v, actor[:64])
        after = _appearance(await conn.fetchrow(APPEARANCE_SQL, tenant_id))
        await write_audit_log(conn, tenant_id=tenant_id, actor=actor, action=APPEARANCE_CHANGED,
                              resource_type="tenant", resource_id=tenant_id,
                              details={"before": before, "after": after})
    return after


async def set_agency_lead_route(conn, tenant_id: str, *, channel: Any, webhook_url: Any, email: Any,
                                actor: str) -> dict:
    """The agency owner's edit of the route (AA-1139): :func:`set_lead_route` with the same checks, for a tenant with
    an active Trip planner only (checked in the write's transaction after the tenant lock, like
    :func:`set_appearance`)."""
    return await set_lead_route(conn, tenant_id, channel=channel, webhook_url=webhook_url, email=email, actor=actor,
                                require_active_planner=True)


# ── AA-1486: the agency's introduction and logo ─────────────────────────────────────────────────────────────────

INTRO_TOO_LONG = "intro_too_long"
INTRO_INVALID = "intro_invalid"
LOGO_STORE_UNAVAILABLE = "logo_store_unavailable"
# White space a person types; every other control character is refused, not collapsed.
_TYPED_SPACE = frozenset("\t\n\r")
# Bidirectional embeddings, overrides and isolates: they can make a text read as another one.
_BIDI_CONTROLS = frozenset("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")

BRAND_SQL = """
    SELECT intro_text, logo_key, logo_sha256, logo_width, logo_height
      FROM shared.tenant_tripplanner_site WHERE tenant_id = $1::uuid
"""
UPSERT_INTRO_SQL = """
    INSERT INTO shared.tenant_tripplanner_site (tenant_id, intro_text, updated_by)
    VALUES ($1::uuid, $2, $3)
    ON CONFLICT (tenant_id) DO UPDATE
       SET intro_text = EXCLUDED.intro_text, updated_by = EXCLUDED.updated_by, updated_at = now()
"""
UPSERT_LOGO_SQL = """
    INSERT INTO shared.tenant_tripplanner_site
           (tenant_id, logo_key, logo_sha256, logo_width, logo_height, updated_by)
    VALUES ($1::uuid, $2, $3, $4, $5, $6)
    ON CONFLICT (tenant_id) DO UPDATE
       SET logo_key = EXCLUDED.logo_key, logo_sha256 = EXCLUDED.logo_sha256, logo_width = EXCLUDED.logo_width,
           logo_height = EXCLUDED.logo_height, updated_by = EXCLUDED.updated_by, updated_at = now()
"""
REMOVE_LOGO_SQL = """
    UPDATE shared.tenant_tripplanner_site SET logo_sha256 = NULL, updated_by = $2, updated_at = now()
     WHERE tenant_id = $1::uuid
"""


def clean_intro(value: Any, max_chars: int) -> Optional[str]:
    """The introduction to store: white space collapsed to one paragraph, None for a blank one (no visible character).
    :class:`LeadRouteError` 422 for a control or bidirectional control character, or more than ``max_chars``."""
    if value is None:
        return None
    if not isinstance(value, str) or any(
            c in _BIDI_CONTROLS or (unicodedata.category(c) in ("Cc", "Cs") and c not in _TYPED_SPACE) for c in value):
        raise LeadRouteError(INTRO_INVALID, "intro_text",
                             message="The introduction has a character that is not allowed. Use plain text.")
    text = " ".join(value.split())
    if all(unicodedata.category(c) in ("Cf", "Zs") for c in text):   # nothing, or only invisible characters
        return None
    if len(text) > max_chars:
        raise LeadRouteError(INTRO_TOO_LONG, "intro_text",
                             message=f"The introduction is longer than {max_chars} characters.")
    return text


def _brand(row: Any) -> dict:
    """What an audit row says of the introduction and the logo: never the picture, never its key."""
    if row is None:
        return {"intro_text": None, "logo_sha256": None, "logo_width": None, "logo_height": None}
    shown = row["logo_sha256"] is not None
    return {"intro_text": row["intro_text"], "logo_sha256": row["logo_sha256"],
            "logo_width": row["logo_width"] if shown else None, "logo_height": row["logo_height"] if shown else None}


async def _lock_brand(conn, tenant_id: str, actor: str) -> Any:
    """Inside the write's transaction: the tenant lock, the active-planner check and the site row, locked."""
    await conn.execute("SELECT set_config('aa.actor', $1, true)", actor)
    await _require_active_planner(conn, tenant_id)
    return await conn.fetchrow(BRAND_SQL + " FOR UPDATE", tenant_id)


async def _audit_brand(conn, tenant_id: str, actor: str, before: Any) -> None:
    after = await conn.fetchrow(BRAND_SQL, tenant_id)
    await write_audit_log(conn, tenant_id=tenant_id, actor=actor, action=APPEARANCE_CHANGED,
                          resource_type="tenant", resource_id=tenant_id,
                          details={"before": _brand(before), "after": _brand(after)})


async def set_intro(conn, tenant_id: str, *, intro_text: Any, actor: str) -> None:
    """Store or clear the agency's introduction; audited. Only for a tenant with an active Trip planner."""
    text = clean_intro(intro_text, planner_logo.limits().intro_max_chars)
    async with conn.transaction():
        before = await _lock_brand(conn, tenant_id, actor)
        await conn.execute(UPSERT_INTRO_SQL, tenant_id, text, actor[:64])
        await _audit_brand(conn, tenant_id, actor, before)


async def render_logo(image_base64: str) -> planner_logo.Logo:
    """The checked and rendered upload; call it before taking a connection. :class:`LeadRouteError` 422."""
    try:
        return await planner_logo.render(image_base64, planner_logo.limits())
    except planner_logo.LogoError as e:
        raise LeadRouteError(e.code, "image_base64", message=e.message) from None


async def set_logo(conn, tenant_id: str, *, logo: planner_logo.Logo, actor: str) -> None:
    """Store the rendered logo and show it; audited. The agency's object key is made once, here, and never taken from a
    request. The file is written under the row lock and before the row, so the row never names a picture that is not
    stored: an S3 failure is 503 ``logo_store_unavailable`` with nothing changed."""
    async with conn.transaction():
        before = await _lock_brand(conn, tenant_id, actor)
        key = (before["logo_key"] if before is not None else None) or planner_logo.new_key()
        try:
            await run_to_end(planner_logo.put, key, logo)
        except Exception as exc:  # noqa: BLE001: any S3 or credentials fault; the transaction rolls back
            logger.error("planner_logo_store_failed", tenant_id=tenant_id, reason=type(exc).__name__)
            raise LeadRouteError(LOGO_STORE_UNAVAILABLE, status=503,
                                 message="The logo could not be stored; nothing changed. Try again.") from exc
        await conn.execute(UPSERT_LOGO_SQL, tenant_id, key, logo.sha256, logo.width, logo.height, actor[:64])
        await _audit_brand(conn, tenant_id, actor, before)


async def remove_logo(conn, tenant_id: str, *, actor: str) -> None:
    """Stop showing the logo; audited. Without one it changes nothing and writes no audit row."""
    async with conn.transaction():
        before = await _lock_brand(conn, tenant_id, actor)
        if before is None or before["logo_sha256"] is None:
            return
        await conn.execute(REMOVE_LOGO_SQL, tenant_id, actor[:64])
        await _audit_brand(conn, tenant_id, actor, before)


async def settle_logo_file(pool: Any, tenant_id: str) -> None:
    """After a logo change is committed and answered: close the file of a removed logo for the photos CDN, then drop the
    CDN's copies of the key. The row is read again under its lock, so a logo uploaded in the meantime is never closed.
    Never raises: the page follows the row, and removing the logo again runs this again."""
    try:
        async with pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(BRAND_SQL + " FOR UPDATE", tenant_id)
            if row is None or row["logo_key"] is None:
                return
            if row["logo_sha256"] is None:
                await run_to_end(planner_logo.close, row["logo_key"])
        await planner_logo.forget_edge_copies(row["logo_key"])
    except Exception as exc:  # noqa: BLE001: best effort, see above
        logger.warning("planner_logo_settle_failed", tenant_id=tenant_id, reason=type(exc).__name__)


def _brand_view(row: Any) -> dict:
    limits = planner_logo.limits().as_view()
    if row is None:
        return {"intro_text": None, "logo": None, "limits": limits}
    return {"intro_text": row["intro_text"], "limits": limits,
            "logo": planner_logo.view(row["logo_key"], row["logo_sha256"], row["logo_width"], row["logo_height"])}


async def module_view(conn, tenant_id: str, *, planner_origin: Optional[str] = None) -> Optional[dict]:
    """The TripPlanner module of the agency app (contract tenant.addons.v1 1.3 ``TripPlannerModule``); None for no
    tenant. ``active`` false (no live Trip planner subscription) still answers the rest, so the page can say why."""
    from services.tenant_account import planner_site  # local: planner_site reads the environment at call time

    row = await conn.fetchrow(MODULE_SQL, tenant_id, crm_agency.seen_hours())
    if row is None:
        return None
    active = bool(await conn.fetchval(ACTIVE_TP_SQL, tenant_id))
    route = _route(await conn.fetchrow(ROUTE_SQL, tenant_id))
    crm_core = bool(row["crm_core"])
    stored = route["lead_channel"]
    # AA-1160: crm only while the CRM add-on is live AND the CRM proved the tenant's agency within
    # cis.tenant.crm_agency_seen_hours (CIS 474); with the add-on but no live agency (none yet, or deleted, offboarded)
    # the leads take the agency's own route, as TripPlanner does on its CRM pull beacon.
    if crm_core and row["crm_agency"]:
        effective = "crm"
    elif stored == "webhook" and route["lead_webhook_url"]:
        effective = "webhook"
    elif stored == "email" and route["lead_email"]:
        effective = "email"
    else:
        effective = "none"
    planner = await planner_site.read(conn, tenant_id, in_service=bool(row["in_service"])) if active else None
    domains = []
    for d in row["domains"] or ():
        item = json.loads(d) if isinstance(d, str) else dict(d)
        domains.append({"domain": str(item["domain"]), "status": str(item["status"])})
    quota = row["ai_sessions_monthly"]
    return {
        "active": active,
        "in_service": bool(row["in_service"]),
        "planner": planner,
        "domains": domains,
        "crm_core": crm_core,
        "lead_route": {"lead_channel": stored, "lead_webhook_url": route["lead_webhook_url"],
                       "lead_email": route["lead_email"], "effective_channel": effective,
                       "updated_at": route["updated_at"]},
        **_appearance(await conn.fetchrow(APPEARANCE_SQL, tenant_id)),
        "ai_sessions_monthly": int(quota) if quota is not None else None,
        **_brand_view(await conn.fetchrow(BRAND_SQL, tenant_id)),
    }
