"""Tests for custom model pricing registration (cost tracking fix)."""

from src.model_pricing import (
    CUSTOM_MODEL_PRICES,
    ModelPrice,
    build_cost_entry,
    register_custom_model_pricing,
)


def test_build_cost_entry_converts_per_million_to_per_token():
    price = ModelPrice(
        input_per_million=0.95,
        cache_hit_input_per_million=0.19,
        output_per_million=4.00,
        context_window=262_144,
        provider="moonshot",
    )
    entry = build_cost_entry(price)
    assert entry["input_cost_per_token"] == 0.95 / 1_000_000
    assert entry["cache_read_input_token_cost"] == 0.19 / 1_000_000
    assert entry["output_cost_per_token"] == 4.00 / 1_000_000
    assert entry["max_input_tokens"] == 262_144
    assert entry["max_output_tokens"] == 262_144
    assert entry["litellm_provider"] == "moonshot"
    assert entry["mode"] == "chat"


def test_kimi_k27_code_is_registered_with_table_prices():
    assert "moonshot/kimi-k2.7-code" in CUSTOM_MODEL_PRICES
    price = CUSTOM_MODEL_PRICES["moonshot/kimi-k2.7-code"]
    assert price.input_per_million == 0.95
    assert price.cache_hit_input_per_million == 0.19
    assert price.output_per_million == 4.00
    assert price.context_window == 262_144


def test_register_invokes_register_fn_with_correct_entries():
    captured = {}

    def fake_register(mapping):
        captured.update(mapping)

    names = register_custom_model_pricing(register_fn=fake_register)
    assert "moonshot/kimi-k2.7-code" in names
    # registered under the full id...
    assert "moonshot/kimi-k2.7-code" in captured
    # ...and defensively under the bare model name too
    assert "kimi-k2.7-code" in captured
    entry = captured["moonshot/kimi-k2.7-code"]
    assert entry["output_cost_per_token"] == 4.00 / 1_000_000


def test_register_is_safe_when_litellm_missing(monkeypatch):
    # Simulate litellm not importable -> graceful no-op, no exception.
    import builtins

    real_import = builtins.__import__

    def blocked_import(name, *args, **kwargs):
        if name == "litellm":
            raise ImportError("no litellm")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked_import)
    assert register_custom_model_pricing() == []
