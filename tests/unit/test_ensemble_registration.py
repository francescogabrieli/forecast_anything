from forecast_anything.providers.configuration import configured_providers


def test_statistical_ensemble_is_registered_without_loading_foundation_weights(
    monkeypatch,
):
    monkeypatch.delenv("FORECAST_ANYTHING_TIMESTRAL_ENABLED", raising=False)
    providers = configured_providers()

    assert {"ets", "theta", "autoarima", "ensemble"} <= set(providers)
    ensemble = providers["ensemble"]
    assert ensemble.capabilities().provider_id == "ensemble"
    assert ensemble.capabilities().representations == ("point",)
    assert "pipeline" in providers
    assert providers["timestral"]._forecaster is None
