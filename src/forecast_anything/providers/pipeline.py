"""Product provider composing members, constrained weights, Ridge, and conformal."""

import os
from collections.abc import Mapping

import numpy as np

from ..contracts import Capabilities, DomainError, ForecastRequest, ForecastResult
from ..evaluation.residual_correction import correct_forecast
from .base import ForecastProvider
from .ensemble import TIMESTRAL_APPROVALS, EnsembleProvider, combine_forecasts
from .pipeline_backtest import PIPELINE_REVISION, build_development_outputs
from .pipeline_calibration import calibrate_forecast
from .pipeline_options import DEFAULT_PIPELINE_MEMBERS, PipelineOptions


class ForecastPipelineProvider:
    """Select members and compose only causal development outputs for calibration."""

    def __init__(self, members: Mapping[str, ForecastProvider]):
        if not members:
            raise ValueError("pipeline requires at least one forecast member")
        self.members = dict(members)
        defaults = tuple(
            name for name in DEFAULT_PIPELINE_MEMBERS if name in self.members
        )
        if not defaults:
            defaults = tuple(self.members)
        self.ensemble = EnsembleProvider(self.members, default_members=defaults)

    def capabilities(self) -> Capabilities:
        capabilities = [member.capabilities() for member in self.members.values()]
        return Capabilities(
            provider_id="pipeline",
            provider_revision=PIPELINE_REVISION,
            # Forecast options choose the members; point is guaranteed for all choices.
            representations=("point",),
            supports_known_future=any(
                item.supports_known_future for item in capabilities
            ),
        )

    def _options(self, request: ForecastRequest) -> PipelineOptions:
        return PipelineOptions.parse(request.options, set(self.members))

    @staticmethod
    def _check_approval(options: PipelineOptions) -> None:
        for name in options.members:
            variable = TIMESTRAL_APPROVALS.get(name)
            if variable and os.environ.get(variable) != "1":
                raise DomainError(
                    "timestral_weights_not_approved",
                    {"provider_id": name, "required_environment_variable": variable},
                )

    def forecast(self, request: ForecastRequest) -> ForecastResult:
        request = ForecastRequest.model_validate(request.model_dump())
        options = self._options(request)
        self._check_approval(options)
        member_options = {
            name: dict(options.member_options.get(name, {})) for name in options.members
        }
        default_period = 7 if request.frequency.endswith("d") else 24
        for name in ("ets", "theta", "autoarima"):
            if name in options.members:
                member_options[name].setdefault("period", default_period)
        needs_examples = (
            options.strategy in {"error_weighted", "stacking"}
            or options.residual_correction
            or options.calibration != "none"
        )
        examples = (
            self.ensemble._backtest_examples(
                request,
                options.members,
                member_options,
                options.max_training_origins,
                strategy=options.strategy,
                weight_scope=options.weight_scope,
            )
            if needs_examples
            else ()
        )
        forecasts = {}
        for name in options.members:
            member = self.members[name]
            member_request = request.model_copy(
                update={
                    "options": member_options.get(name, {}),
                    "known_future": (
                        request.known_future
                        if member.capabilities().supports_known_future
                        else None
                    ),
                }
            )
            forecasts[name] = member.forecast(member_request)
        try:
            base = combine_forecasts(
                forecasts,
                strategy=options.strategy,
                training_examples=examples,
                weight_scope=options.weight_scope,
                provider_id="pipeline",
                provider_revision=PIPELINE_REVISION,
            )
            correction, features, calibration_history = build_development_outputs(
                request, examples, options, base.timestamps
            )
            if options.residual_correction:
                if correction is None:
                    raise DomainError("pipeline_residual_history_insufficient", {})
                result = correct_forecast(base, correction, features)
            else:
                result = base
            if options.calibration != "none":
                result = calibrate_forecast(
                    result,
                    calibration_history,
                    method=options.calibration,
                    gamma=options.aci_gamma,
                    origin=request.snapshot.as_of,
                )
        except DomainError:
            raise
        except (TypeError, ValueError, KeyError, np.linalg.LinAlgError) as error:
            raise DomainError("pipeline_training_failed", {}) from error
        return result.model_copy(
            update={
                "provider_revision": PIPELINE_REVISION,
                "assumptions": (
                    *result.assumptions,
                    f"pipeline strategy={options.strategy}; weight_scope={options.weight_scope}; "
                    f"members={','.join(options.members)}; residual={options.residual_correction}; "
                    f"calibration={options.calibration}",
                ),
            }
        )
