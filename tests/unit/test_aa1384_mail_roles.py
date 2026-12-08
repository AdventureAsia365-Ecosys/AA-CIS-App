"""AA-1384 (S308; business owner decision D16) — role mailboxes of CIS system e-mail (setting
cis.platform.mail_role_mailboxes, CIS 529): Reply-To per mail role, the prod-only blind copy, the shape check of the
settings API, the fallback to the compiled default, the SES request, every CIS mail kind's role and the staff directory
guard (a role mailbox is never a sign-in). Mock-only (stub SES client, no DB)."""
import inspect
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from shared import mail_roles, settings
from shared.aws_client import ses_mailer
from shared.jobs import registry
from shared.jobs.queue import Job

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = {"technical": "admin@adventure.asia", "agency": "sales@adventure.asia", "supplier": "info@adventure.asia",
           "copy_roles": ["agency", "supplier"]}


class StubSes:
    def __init__(self):
        self.calls = []

    def send_email(self, **kwargs):
        self.calls.append(kwargs)
        return {"MessageId": "msg-1"}


@pytest.fixture
def value(monkeypatch):
    """Serve a stored value for the key (None = the compiled default)."""
    holder = {"v": None}
    real_get = settings.get

    def fake_get(key, tenant_id=None):
        if key == mail_roles.KEY and holder["v"] is not None:
            return holder["v"]
        return real_get(key, tenant_id)

    monkeypatch.setattr(settings, "get", fake_get)
    return holder


def _msg(to="someone@example.com"):
    return ses_mailer.Message(to=to, subject="S", text="T", html="<p>H</p>")


# ── the setting ─────────────────────────────────────────────────────────────────────────────

def test_the_compiled_default_is_the_d16_decision():
    d = settings.definition(mail_roles.KEY)
    assert d.default_value == DEFAULT
    assert d.value_type == "json" and d.approval == "maker_checker" and d.area == "platform"
    assert mail_roles.value_problem(d.default_value) is None


@pytest.mark.parametrize("bad,needle", [
    ([], "object"),
    ({**DEFAULT, "extra": 1}, "unknown field"),
    ({k: v for k, v in DEFAULT.items() if k != "supplier"}, "\"supplier\" is required"),
    ({**DEFAULT, "agency": "Sales <sales@adventure.asia>"}, "plain e-mail address"),
    ({**DEFAULT, "agency": "a@x.com, b@x.com"}, "plain e-mail address"),
    ({**DEFAULT, "technical": "admin@adventure.asia\r\nBcc: x@evil.test"}, "plain e-mail address"),
    ({**DEFAULT, "technical": ""}, "one e-mail address"),
    ({**DEFAULT, "copy_roles": ["sales"]}, "copy_roles"),
    ({**DEFAULT, "copy_roles": "agency"}, "copy_roles"),
])
def test_value_problem_refuses_a_broken_shape(bad, needle):
    assert needle in (mail_roles.value_problem(bad) or "")


def test_value_problem_accepts_a_changed_value_and_no_copies():
    assert mail_roles.value_problem({"technical": "ops@example.com", "agency": "agencies@example.com",
                                     "supplier": "dmc@example.com", "copy_roles": []}) is None
    assert mail_roles.value_problem({k: v for k, v in DEFAULT.items() if k != "copy_roles"}) is None


def test_the_settings_api_runs_the_shape_check():
    from api.services import settings_registry

    assert settings_registry.shape_problem(mail_roles.KEY, {"technical": "x"}) is not None
    assert settings_registry.shape_problem(mail_roles.KEY, DEFAULT) is None


def test_mailboxes_default(value):
    boxes = mail_roles.mailboxes()
    assert (boxes.technical, boxes.agency, boxes.supplier) == (
        "admin@adventure.asia", "sales@adventure.asia", "info@adventure.asia")
    assert boxes.copy_roles == {"agency", "supplier"}


def test_mailboxes_follow_an_approved_value(value):
    value["v"] = {"technical": "ops@example.com", "agency": "agencies@example.com", "supplier": "dmc@example.com",
                  "copy_roles": ["supplier"]}
    boxes = mail_roles.mailboxes()
    assert boxes.address("agency") == "agencies@example.com" and boxes.copy_roles == {"supplier"}


def test_a_broken_part_falls_back_to_the_default_part_only(value):
    value["v"] = {"technical": "not an address", "agency": "agencies@example.com", "supplier": "dmc@example.com",
                  "copy_roles": ["nope"]}
    boxes = mail_roles.mailboxes()
    assert boxes.technical == "admin@adventure.asia" and boxes.agency == "agencies@example.com"
    assert boxes.copy_roles == {"agency", "supplier"}


def test_a_non_object_falls_back_to_the_default(value):
    value["v"] = ["x@example.com"]
    assert mail_roles.mailboxes().supplier == "info@adventure.asia"


def test_is_role_mailbox(value):
    assert mail_roles.is_role_mailbox(" Sales@Adventure.asia ")
    assert not mail_roles.is_role_mailbox("an.person@adventure.asia")
    assert not mail_roles.is_role_mailbox(None)


# ── routing ─────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("role,address", [("technical", "admin@adventure.asia"), ("agency", "sales@adventure.asia"),
                                          ("supplier", "info@adventure.asia")])
def test_reply_to_per_role_and_no_copy_outside_prod(value, role, address):
    out = mail_roles.route(_msg(), role, environment="dev")
    assert out.reply_to == (address,) and out.bcc == ()


def test_prod_copies_the_copy_roles_only(value):
    assert mail_roles.route(_msg(), "agency", environment="prod").bcc == ("sales@adventure.asia",)
    assert mail_roles.route(_msg(), "supplier", environment="prod").bcc == ("info@adventure.asia",)
    assert mail_roles.route(_msg(), "technical", environment="prod").bcc == ()


def test_prod_reads_environment_when_not_given(value, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "prod")
    assert mail_roles.route(_msg(), "agency").bcc == ("sales@adventure.asia",)
    monkeypatch.setenv("ENVIRONMENT", "test")
    assert mail_roles.route(_msg(), "agency").bcc == ()


def test_no_copy_of_a_message_already_to_the_role_mailbox(value):
    out = mail_roles.route(_msg(to=("x@example.com", "SALES@adventure.asia")), "agency", environment="prod")
    assert out.bcc == () and out.reply_to == ("sales@adventure.asia",)


def test_an_unknown_role_is_a_programming_error(value):
    with pytest.raises(ValueError):
        mail_roles.route(_msg(), "sales")


# ── SES request ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_send_sets_reply_to_and_bcc():
    client = StubSes()
    msg = ses_mailer.Message("a@example.com", "S", "T", "H", reply_to=("info@adventure.asia",),
                             bcc=("info@adventure.asia",))
    await ses_mailer.send(client, msg, sender="no-reply@lumiguides.it.com")
    kw = client.calls[0]
    assert kw["FromEmailAddress"] == "no-reply@lumiguides.it.com"   # the From never changes (SES identity, IAM)
    assert kw["ReplyToAddresses"] == ["info@adventure.asia"]
    assert kw["Destination"] == {"ToAddresses": ["a@example.com"], "BccAddresses": ["info@adventure.asia"]}


@pytest.mark.asyncio
async def test_send_without_routing_has_no_reply_to_or_bcc():
    client = StubSes()
    await ses_mailer.send(client, _msg(), sender="no-reply@lumiguides.it.com")
    assert "ReplyToAddresses" not in client.calls[0]
    assert client.calls[0]["Destination"] == {"ToAddresses": ["someone@example.com"]}


# ── every CIS mail kind has its role and its job routes through it ──────────────────────────

EXPECTED = {
    "ops_alert_email": ("services/jobs/ops_alert_email_job.py", "technical"),
    "report_email": ("services/jobs/report_ops_jobs.py", "technical"),
    "staff_invite_email": ("services/jobs/staff_invite_email_job.py", "technical"),
    "staff_security_notice_email": ("services/jobs/staff_security_notice_email_job.py", "technical"),
    "tour_notice_email": ("services/jobs/tour_retirement_jobs.py", "agency"),
}


@pytest.mark.parametrize("kind", sorted(EXPECTED))
def test_each_mail_kind_has_its_role_and_routes(kind):
    path, role = EXPECTED[kind]
    assert mail_roles.KIND_ROLES[kind] == role
    source = (ROOT / path).read_text(encoding="utf-8")
    assert "mail_roles.route(" in source and "mail_roles.KIND_ROLES[" in source


def test_every_ses_send_in_the_code_is_a_known_kind():
    """A new module that calls ses_mailer.send must add its kind to KIND_ROLES (and route through it)."""
    senders = set()
    for base in ("api", "services", "shared", "worker"):
        for p in (ROOT / base).rglob("*.py"):
            text = p.read_text(encoding="utf-8")
            if "ses_mailer.send(" in text and p.name != "ses_mailer.py":
                senders.add(str(p.relative_to(ROOT)))
    assert senders == {v[0] for v in EXPECTED.values()}
    assert set(mail_roles.KIND_ROLES) == set(EXPECTED)


# ── handler level ───────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_ops_alert_handler_sends_reply_to_admin(value, monkeypatch):
    from services.jobs import ops_alert_email_job as job_mod
    from shared import ops_alerts

    monkeypatch.setenv("SES_FROM_ADDRESS", "no-reply@lumiguides.it.com")
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setattr(job_mod, "_reconcile", AsyncMock(return_value=None))
    monkeypatch.setattr(job_mod.alert_recipients, "ops_recipients",
                        AsyncMock(return_value=(["ops@example.com"], None)))
    template = next(iter(job_mod._RENDERERS))
    monkeypatch.setitem(job_mod._RENDERERS, template,
                        lambda payload, to: ses_mailer.Message(to=to, subject="S", text="T", html="H"))
    ses = StubSes()
    job = Job(id="job-1", kind=ops_alerts.KIND, payload={"template": template}, status="running", attempt=1,
              max_attempts=5, progress={}, cost_usd=0.0)
    out = await job_mod.run(registry.JobContext(MagicMock(), job, {"ses": ses}))
    assert out["status"] == "sent"
    assert ses.calls[0]["ReplyToAddresses"] == ["admin@adventure.asia"]
    assert "BccAddresses" not in ses.calls[0]["Destination"]          # technical mail is not copied


@pytest.mark.asyncio
async def test_the_tour_notice_goes_reply_to_sales_with_a_prod_copy(value, monkeypatch):
    from services.jobs import tour_retirement_jobs as trj

    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setattr(trj.notice_mail, "tenant_name", AsyncMock(return_value="Agency"))
    monkeypatch.setattr(trj.notice_mail, "recipients", AsyncMock(return_value=["owner@agency.example.com"]))
    monkeypatch.setattr(trj.notice_mail, "render",
                        lambda notices, to, agency: ses_mailer.Message(to=to, subject="S", text="T", html="H"))
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[{"notice_id": "n-1"}])
    pool.execute = AsyncMock()
    ctx = SimpleNamespace(pool=pool, job_id="job-1", resources={})
    ses = StubSes()
    cfg = ses_mailer.SenderConfig(sender="no-reply@lumiguides.it.com", configuration_set=None, region="us-west-1")
    out = await trj._send_tenant(ctx, cfg, "t-1", [{"notice_id": "n-1"}], ses)
    assert out["status"] == "sent"
    kw = ses.calls[0]
    assert kw["ReplyToAddresses"] == ["sales@adventure.asia"]
    assert kw["Destination"] == {"ToAddresses": ["owner@agency.example.com"], "BccAddresses": ["sales@adventure.asia"]}


# ── a role mailbox is never a staff sign-in ─────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("address", ["sales@adventure.asia", "INFO@adventure.asia"])
async def test_staff_create_refuses_a_role_mailbox(value, address):
    from api.services import staff_directory as sd

    with pytest.raises(sd.StaffDirectoryError) as info:
        await sd.create_staff(MagicMock(), MagicMock(), actor_id="admin-1", email=address, display_name="Team",
                              role="content")
    assert info.value.status == 400 and info.value.code == "role_mailbox"


def test_staff_guard_sits_in_create_staff():
    from api.services import staff_address_rules as rules, staff_directory as sd

    assert "require_personal_address(email)" in inspect.getsource(sd.create_staff)
    assert "mail_roles.is_role_mailbox(email)" in inspect.getsource(rules.require_personal_address)


@pytest.mark.asyncio
async def test_staff_create_keeps_the_breakglass_403_for_admin():
    from api.services import staff_directory as sd

    with pytest.raises(sd.StaffDirectoryError) as info:
        await sd.create_staff(MagicMock(), MagicMock(), actor_id="admin-1", email="admin@adventure.asia",
                              display_name="Team", role="content")
    assert info.value.status == 403 and info.value.code == "breakglass"
