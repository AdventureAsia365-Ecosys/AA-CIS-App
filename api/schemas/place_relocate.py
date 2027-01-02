"""Request of POST /admin/places/relocate (api/routers/admin_places.py explains every mode)."""
from __future__ import annotations

import uuid
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from services.places import guards, policy, relookup
from shared import settings as platform_settings


class RelocateRequest(BaseModel):
    mode: str = Field("dry_run", pattern="^(dry_run|apply|hide|unhide|hide_flagged|join_known|relookup)$")
    located_by: list[str] = Field(default_factory=lambda: ["llm"], min_length=1, max_length=2)
    country: Optional[str] = Field(None, max_length=80)
    limit: int = Field(400, ge=1, le=400)
    hide_unconfirmed: bool = False
    # AA-997 v2
    recheck: list[str] = Field(default_factory=list, max_length=4)
    strategy: str = Field("v1", pattern="^(v1|v2)$")
    accept_rule: str = Field("v1", pattern="^(v1|aa997\\.[234])$")
    max_requests: Optional[int] = Field(None, ge=1, le=100_000)
    reasons: Optional[list[str]] = Field(None, max_length=8)      # hide
    confirm: bool = False        # hide, hide_flagged, join_known, relookup: false = report only
    # AA-997 S260 hide_flagged / unhide
    outcomes: Optional[list[str]] = Field(None, max_length=3)
    stamp_versions: list[str] = Field(default_factory=list, max_length=4)
    stamp_accept: Optional[str] = Field(None, pattern="^(v1|aa997\\.[234])$")
    by: Optional[list[str]] = Field(None, max_length=4)            # unhide: the policy stamps to revert
    destination_ids: Optional[list[uuid.UUID]] = Field(None, max_length=500)   # unhide: only these rows
    # AA-1495 relookup: one country, or these tours (tour or source ids; cis.places.relookup_max_tours)
    tour_ids: Optional[list[uuid.UUID]] = Field(     # max_length = the setting's bound; the route checks its value
        None, min_length=1,
        max_length=int(platform_settings.definition(policy.RELOOKUP_MAX_TOURS_KEY).max_value))
    # far_from_hint (only when asked): places in use whose point and hint disagree (services/places/hint_recheck.py)
    include: list[Literal["unconfirmed", "unknown_to_model", "other", "far_from_hint"]] = Field(
        default_factory=lambda: ["unconfirmed", "unknown_to_model", "other"], min_length=1, max_length=4)
    again: bool = False                                          # also the names today's rule already refused

    @field_validator("outcomes")
    @classmethod
    def _outcomes(cls, v):
        from services.places.relocate import HIDE_FLAGGED_OUTCOMES
        if v is None:
            return v
        bad = [x for x in v if x not in HIDE_FLAGGED_OUTCOMES]
        if bad:
            raise ValueError(f"outcomes must be in {list(HIDE_FLAGGED_OUTCOMES)}")
        return sorted(set(v))

    @field_validator("stamp_versions")
    @classmethod
    def _stamp_versions(cls, v):
        bad = [x for x in v if not x.startswith("aa997.") or len(x) > 16]
        if bad:
            raise ValueError("stamp_versions are relocate rule versions such as 'aa997.1' or 'aa997.2'")
        return sorted(set(v))

    @field_validator("by")
    @classmethod
    def _by(cls, v):
        from services.places.relocate import POLICY_STAMPS
        if v is None:
            return v
        bad = [x for x in v if x not in POLICY_STAMPS]
        if bad:
            raise ValueError(f"by must be in {list(POLICY_STAMPS)}")
        return sorted(set(v))

    @field_validator("recheck")
    @classmethod
    def _recheck(cls, v):
        from services.places.relocate import RECHECK_ALLOWED
        bad = [x for x in v if x not in RECHECK_ALLOWED]
        if bad:
            raise ValueError(f"recheck must be in {list(RECHECK_ALLOWED)}")
        return sorted(set(v))

    @model_validator(mode="after")
    def _strict_rechecks(self):
        from services.places.relocate import RECHECK_DRY_RUN_ONLY, RECHECK_STRICT_ONLY, is_strict
        need = [x for x in self.recheck if x in RECHECK_STRICT_ONLY]
        if need and not is_strict(self.accept_rule):
            raise ValueError(f"recheck {need} re-judges stored answers with the strict rule: "
                             "send accept_rule 'aa997.2', 'aa997.3' or 'aa997.4'")
        held = [x for x in self.recheck if x in RECHECK_DRY_RUN_ONLY]
        if held and self.mode == "apply":
            raise ValueError(f"recheck {held} is dry-run only until a labelled sample clears it")
        return self

    @model_validator(mode="after")
    def _relookup_selection(self):
        if self.mode != relookup.MODE:
            sent = sorted(self.model_fields_set & {"tour_ids", "include", "again"})
            if sent:
                raise ValueError(f"{sent} belong to mode '{relookup.MODE}'")
            return self
        if (self.country is None) == (self.tour_ids is None):
            raise ValueError("relookup takes one country or a list of tour_ids")
        if self.country is not None:
            name = guards.canonical_country(self.country)
            if name is None:
                raise ValueError("country must be the name of one country")
            self.country = name
        return self

    @field_validator("located_by")
    @classmethod
    def _sources(cls, v):
        from services.places.relocate import LOCATED_BY_ALLOWED
        bad = [x for x in v if x not in LOCATED_BY_ALLOWED]
        if bad:
            raise ValueError(f"located_by must be in {list(LOCATED_BY_ALLOWED)}")
        return sorted(set(v))
