"""The SCADA Alarm Manager blueprint: valid for Home Assistant and does the right calls."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from homeassistant.components.blueprint import models
from homeassistant.components.blueprint.schemas import BLUEPRINT_SCHEMA
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml_dict
import pytest

BLUEPRINT = (
    Path(__file__).resolve().parents[1]
    / "blueprints"
    / "automation"
    / "cybersecurity_tuner"
    / "firewall_alarm_to_scada.yaml"
)
EVENT = "cybersecurity_tuner_firewall_alarm"


def test_blueprint_is_valid() -> None:
    """Home Assistant's own blueprint schema accepts it."""
    bp = models.Blueprint(load_yaml_dict(BLUEPRINT), expected_domain="automation", schema=BLUEPRINT_SCHEMA)
    assert set(bp.inputs) == {"threat_alarm_id", "rule_alarm_id", "include_tests"}


async def _setup(hass: HomeAssistant, tmp_path: Path, **inputs: Any) -> list[ServiceCall]:
    """Install the blueprint, create an automation from it and mock the SCADA services."""
    target = Path(hass.config.path("blueprints/automation/cybersecurity_tuner"))
    target.mkdir(parents=True, exist_ok=True)
    (target / BLUEPRINT.name).write_text(BLUEPRINT.read_text(encoding="utf-8"), encoding="utf-8")

    calls: list[ServiceCall] = []

    async def record(call: ServiceCall) -> None:
        calls.append(call)

    for service in ("trigger", "clear"):
        hass.services.async_register("scada_alarm_manager", service, record)

    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "use_blueprint": {
                    "path": f"cybersecurity_tuner/{BLUEPRINT.name}",
                    "input": {"threat_alarm_id": "", "rule_alarm_id": "", **inputs},
                }
            }
        },
    )
    await hass.async_block_till_done()
    return calls


def _event(alarm: str, state: str, **extra: Any) -> dict[str, Any]:
    return {
        "channel": "firewall",
        "alarm": alarm,
        "state": state,
        "title": "Threat detected on the network",
        "message": "An attempt to intrude the network was blocked",
        "seq": 7,
        **extra,
    }


@pytest.fixture(autouse=True)
def _config_dir(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.config.config_dir = str(tmp_path)


async def test_active_triggers_and_cleared_clears(hass: HomeAssistant, tmp_path: Path) -> None:
    """active → scada_alarm_manager.trigger with the message; cleared → .clear."""
    calls = await _setup(hass, tmp_path, threat_alarm_id="abc123", rule_alarm_id="def456")

    hass.bus.async_fire(EVENT, _event("threat", "active"))
    await hass.async_block_till_done()
    hass.bus.async_fire(EVENT, _event("rule", "active", message="Blocked by rule X"))
    await hass.async_block_till_done()
    hass.bus.async_fire(EVENT, _event("threat", "cleared"))
    await hass.async_block_till_done()

    assert [(c.service, dict(c.data)) for c in calls] == [
        ("trigger", {"alarm_id": "abc123", "message": "An attempt to intrude the network was blocked"}),
        ("trigger", {"alarm_id": "def456", "message": "Blocked by rule X"}),
        ("clear", {"alarm_id": "abc123"}),
    ]


async def test_empty_alarm_id_and_tests_are_skipped(hass: HomeAssistant, tmp_path: Path) -> None:
    """No alarm ID for a class means that class is ignored; tests can be filtered out."""
    calls = await _setup(hass, tmp_path, threat_alarm_id="abc123", include_tests=False)

    hass.bus.async_fire(EVENT, _event("rule", "active"))
    hass.bus.async_fire(EVENT, _event("threat", "active", test=True))
    hass.bus.async_fire(EVENT, {**_event("threat", "active"), "channel": "other"})
    await hass.async_block_till_done()

    assert calls == []
