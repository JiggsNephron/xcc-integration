"""Upgrade the old fork's registry in real HA; all controller I/O is fake."""
from __future__ import annotations

from unittest.mock import patch

import pytest

pytest.importorskip("homeassistant")
pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.ha_harness import (
    ENTRY_DATA, IP, LIVE_SAMPLE_DATA, fake_controller, running,
)


@pytest.mark.asyncio
async def test_old_fork_registry_and_controls_survive(hass, fake_controller):
    """Keep UID suffixes, IDs, custom names, disabled state and real write targets."""
    fake_controller.sample_dir = LIVE_SAMPLE_DATA
    entry = MockConfigEntry(
        domain="xcc", unique_id=IP, version=1, minor_version=1,
        data=ENTRY_DATA, options={"scan_interval": 120},
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    seeds = {
        "time.xcc_page_tuv11_us_mon_toff1": "xcc_page_tuv11_us_mon_toff1_time_control",
        "sensor.xcc_page_tuv11_us_mon_toff1": "xcc_page_tuv11_us_mon_toff1",
        "number.xcc_tuvdobaklidu_minutes": "xcc_tuvdobaklidu_duration_minutes",
        "number.xcc_to_ek11": "xcc_to_ek11",
        "number.xcc_to_ek01": "xcc_to_ek01",
        "switch.xcc_to_povoleni": "xcc_to_povoleni",
        "binary_sensor.xcc_to_natop_stat_run": "xcc_to_natop_stat_run",
        "button.xcc_main_priorizatorspotreby_prituv_sanitace_stop":
            "xcc_main_priorizatorspotreby_prituv_sanitace_stop",
        "button.xcc_flash_readwrite": "xcc_flash_readwrite",
    }
    before = {}
    for entity_id, suffix in seeds.items():
        domain, object_id = entity_id.split(".", 1)
        item = registry.async_get_or_create(
            domain, "xcc", f"{IP}_{suffix}",
            config_entry=entry, suggested_object_id=object_id,
        )
        item = registry.async_update_entity(
            item.entity_id, name="User retained",
            disabled_by=er.RegistryEntryDisabler.USER
            if entity_id == "number.xcc_to_ek01" else None,
        )
        before[entity_id] = (item.id, item.unique_id, item.name, item.disabled_by)
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED
        _, coordinator, client = running(hass, entry)
        assert coordinator.legacy_compatibility
        # Retaining existing pages must not unconditionally activate new
        # screed-curing data blocks on a normal heating installation.
        assert "OKRUH30.XML" not in {meta["page"] for meta in coordinator.entities.values()}
        for entity_id, expected in before.items():
            item = registry.async_get(entity_id)
            assert item is not None, entity_id
            assert (item.id, item.unique_id, item.name, item.disabled_by) == expected
            if item.disabled_by is None:
                state = hass.states.get(entity_id)
                assert state is not None and state.state != "unavailable", entity_id
        assert not any(
            entity_id.startswith(tuple(seed + "_" for seed in seeds))
            and entity_id.endswith("_2")
            for entity_id in registry.entities
        )
        for domain, service, entity_id, payload, expected in (
            ("time", "set_value", "time.xcc_page_tuv11_us_mon_toff1",
             {"time": "06:35:00"}, "06:35"),
            ("number", "set_value", "number.xcc_to_ek11", {"value": 35}, "35.0"),
            ("button", "press",
             "button.xcc_main_priorizatorspotreby_prituv_sanitace_stop", {}, "0"),
        ):
            key = coordinator.entities[entity_id.split(".", 1)[1]]
            target_page = key["page"]
            register = key["data"]["attributes"]["internal_name"]
            await hass.services.async_call(
                domain, service, {"entity_id": entity_id, **payload}, blocking=True,
            )
            post = client.posts[-1]
            assert post.page.endswith(target_page)
            assert float(post.data[register]) == float(expected) if ":" not in expected else post.data[register] == expected
        assert coordinator.get_entity_data("xcc_flash_readwrite")["descriptor_config"]["value"] == "22"
    finally:
        if entry.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(entry.entry_id)
        fake_controller.sample_dir = LIVE_SAMPLE_DATA.parent
        await hass.async_block_till_done()
