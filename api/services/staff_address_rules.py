"""Which addresses may never become a staff directory account (AA-1384; split out of
:mod:`api.services.staff_directory` to keep ``create_staff`` small).

- A break-glass address (``staff_directory.BREAKGLASS_EMAILS``): 403 ``breakglass``, the account lives only in its
  runbook.
- A role mailbox (admin@ / sales@ / info@, Platform › Settings ``cis.platform.mail_role_mailboxes``, business owner
  decision D16 scope 4): 400 ``role_mailbox``. It answers system e-mail for a team; a person signs in with their own
  named address.

The break-glass rule runs first, so ``admin@`` (both) keeps its 403.
"""
from __future__ import annotations

from shared import mail_roles


def require_personal_address(email: str) -> None:
    """Refuse a break-glass address or a role mailbox as a new staff account (``email`` already normalised)."""
    from api.services.staff_directory import BREAKGLASS_EMAILS, StaffDirectoryError   # noqa: PLC0415 - circular

    if email in BREAKGLASS_EMAILS:
        raise StaffDirectoryError(403, "The break-glass address cannot be a directory account", "breakglass")
    if mail_roles.is_role_mailbox(email):
        raise StaffDirectoryError(400, "A role mailbox (admin, sales or info) cannot be a staff sign-in: use the "
                                  "person's own address", "role_mailbox")
