"""AA-1486: the setting keys of an agency's planner logo and introduction (Platform > Settings, area tenant; tech lead
S279: every limit is data an administrator edits).

The keys equal the seed of the ``aa1486_planner_brand_settings`` migration. The reader is
``services/tenant_account/planner_logo.py`` (:func:`~services.tenant_account.planner_logo.limits`); the values reach the
editors in the module view, so no editor keeps a copy. The table's CHECKs (CIS 580) are the outer bounds of what is
stored, not these limits.
"""
from __future__ import annotations

LOGO_MAX_KB = "cis.tenant.planner_logo_max_kb"
LOGO_MAX_SIDE_PX = "cis.tenant.planner_logo_max_side_px"
LOGO_RENDER_PX = "cis.tenant.planner_logo_render_px"
INTRO_MAX_CHARS = "cis.tenant.planner_intro_max_chars"
