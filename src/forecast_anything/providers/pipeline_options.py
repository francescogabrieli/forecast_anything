"""Validated options for the composed forecast pipeline provider."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

from ..contracts import DomainError

DEFAULT_PIPELINE_MEMBERS = ("timestral_28m", "ets", "theta", "autoarima")
PIPELINE_OPTION_NAMES = {
    "members",
    "strategy",
    "weight_scope",
    "member_options",
    "residual_correction",
    "residual_alpha",
    "calibration",
    "aci_gamma",
    "max_training_origins",
    "covariate_ids",
    "holiday_calendar",
}


@dataclass(frozen=True)
class PipelineOptions:
    members: tuple[str, ...]
    strategy: str
    weight_scope: str
    member_options: dict
    residual_correction: bool
    residual_alpha: float
    calibration: str
    aci_gamma: float
    max_training_origins: int
    covariate_ids: tuple[str, ...]
    holiday_calendar: str

    @classmethod
    def parse(cls, values: dict, available_members: set[str]) -> PipelineOptions:
        unsupported = set(values) - PIPELINE_OPTION_NAMES
        if unsupported:
            raise DomainError(
                "unsupported_pipeline_options", {"options": sorted(unsupported)}
            )
        members = values.get(
            "members",
            tuple(
                name for name in DEFAULT_PIPELINE_MEMBERS if name in available_members
            )
            or tuple(sorted(available_members)),
        )
        if (
            not isinstance(members, (list, tuple))
            or not members
            or any(not isinstance(name, str) for name in members)
            or len(set(members)) != len(members)
            or set(members) - available_members
        ):
            raise DomainError("invalid_pipeline_members", {})
        strategy = values.get("strategy", "stacking")
        if not isinstance(strategy, str) or strategy not in {
            "mean",
            "median",
            "error_weighted",
            "stacking",
        }:
            raise DomainError("invalid_pipeline_strategy", {})
        weight_scope = values.get("weight_scope", "global")
        if not isinstance(weight_scope, str) or weight_scope not in {
            "series",
            "global",
        }:
            raise DomainError("invalid_pipeline_weight_scope", {})
        member_options = values.get("member_options", {})
        if not isinstance(member_options, dict) or set(member_options) - set(members):
            raise DomainError("invalid_pipeline_member_options", {})
        if any(not isinstance(value, dict) for value in member_options.values()):
            raise DomainError("invalid_pipeline_member_options", {})
        residual = values.get("residual_correction", True)
        if type(residual) is not bool:
            raise DomainError("invalid_pipeline_residual_correction", {})
        residual_alpha = values.get("residual_alpha", 0.1)
        if (
            isinstance(residual_alpha, bool)
            or not isinstance(residual_alpha, (int, float))
            or not isfinite(residual_alpha)
            or residual_alpha <= 0
        ):
            raise DomainError("invalid_pipeline_residual_alpha", {})
        calibration = values.get("calibration", "aci")
        if not isinstance(calibration, str) or calibration not in {
            "aci",
            "cqr",
            "none",
        }:
            raise DomainError("invalid_pipeline_calibration", {})
        gamma = values.get("aci_gamma", 0.01)
        if (
            isinstance(gamma, bool)
            or not isinstance(gamma, (int, float))
            or not isfinite(gamma)
            or gamma <= 0
        ):
            raise DomainError("invalid_pipeline_aci_gamma", {})
        origins = values.get("max_training_origins", 32)
        if type(origins) is not int or not 1 <= origins <= 32:
            raise DomainError("invalid_pipeline_training_limit", {})
        covariates = values.get("covariate_ids", ())
        if (
            not isinstance(covariates, (list, tuple))
            or any(not isinstance(name, str) or not name for name in covariates)
            or len(set(covariates)) != len(covariates)
        ):
            raise DomainError("invalid_pipeline_covariates", {})
        holiday_calendar = values.get("holiday_calendar", "none")
        if not isinstance(holiday_calendar, str) or holiday_calendar not in {
            "none",
            "US",
        }:
            raise DomainError("invalid_pipeline_holiday_calendar", {})
        return cls(
            members=tuple(members),
            strategy=strategy,
            weight_scope=weight_scope,
            member_options=member_options,
            residual_correction=residual,
            residual_alpha=float(residual_alpha),
            calibration=calibration,
            aci_gamma=float(gamma),
            max_training_origins=origins,
            covariate_ids=tuple(covariates),
            holiday_calendar=holiday_calendar,
        )
