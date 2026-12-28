"""What the policy answers when an owner capability (``staff_authz.OWNER_PERMS``) is refused."""
from __future__ import annotations

STAFF_WRITE_NEEDS_COGNITO = "Changing staff accounts needs a company sign-in (Cognito); password sessions cannot"
STAFF_WRITE_NEEDS_OWNER = "Only a platform owner can change staff accounts"
STAFF_ADD_LOCK_NEEDS_MARKER = "Only a platform owner or the business owner can add or lock staff accounts"   # AA-1110
VIEW_AS_ROLE_NEEDS_COGNITO = "Viewing as another role needs a company sign-in (Cognito); password sessions cannot"
VIEW_AS_ROLE_NEEDS_OWNER = "Only a platform owner can view as another role"
# capability -> (not a Cognito session, not the holder)
OWNER_REFUSALS: dict[str, tuple[str, str]] = {
    "staff.add_lock": (STAFF_WRITE_NEEDS_COGNITO, STAFF_ADD_LOCK_NEEDS_MARKER),
    "staff.write": (STAFF_WRITE_NEEDS_COGNITO, STAFF_WRITE_NEEDS_OWNER),
    "staff.view_as_role": (VIEW_AS_ROLE_NEEDS_COGNITO, VIEW_AS_ROLE_NEEDS_OWNER),
}
