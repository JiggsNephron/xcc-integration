"""Native control regression tests; all writes are mocked, never live."""
import ast
import asyncio
from datetime import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from .test_circuit_namespacing import _load_module, _xcc_client as client_module, _entity_helpers as helpers

controls = _load_module("_xcc_controls", "control_helpers.py")
parser_module = _load_module("descriptor_parser", "descriptor_parser.py")
writer = _load_module("_xcc_writer", "value_writer.py")
ROOT = Path(__file__).parents[1] / "custom_components" / "xcc"


@pytest.mark.parametrize("prop", ["TUVMINIMALNI", "TUVUTLUM", "TUVUTLUMMIN", "TO-HYSTEREZEPOKOJOVETEPLOTY", "OKRUH1-ADAPTACE-HYSTEREZEH"])
def test_temperature_precision(prop):
    assert controls.native_number_step(prop, {"step": 1}, {"internal_name": "__R123_REAL_.1f"}) == .1
    assert controls.native_number_step(prop, {"step": .5, "step_explicit": True}, {"internal_name": "__R123_REAL_.1f"}) == .5
    assert controls.native_number_step(prop, {"step": 1}, {"internal_name": "__R123_INT_d"}) == 1


def test_descriptor_integer_curve_and_actions():
    configs = parser_module.XCCDescriptorParser().parse_descriptor_files({"tuv1.xml": '''<page>
    <row><number prop="TO-EK101" digits="0"/><number prop="TUVMINIMALNI"/></row>
    <row><time prop="TSC-CAS"/><time prop="READONLY" config="readonly"/></row>
    <row><button prop="MAIN-PRIORIZATORSPOTREBY-PRITUV-SANITACE" value="0" text_en="Stop"/>
    <button prop="MAIN-PRIORIZATORSPOTREBY-PRITUV-SANITACE" value="1" text_en="Run"/></row></page>'''})
    assert configs["TO-EK101"]["digits"] == 0
    assert helpers.number_step(configs["TO-EK101"]["step"], "__R1_SINT_d") == 1
    assert configs["TO-EK101"]["entity_type"] == "number"
    # Full table labels/units are tested against the captured curve end to end.
    assert configs["TSC-CAS"]["time_control"]
    assert not configs["READONLY"]["time_control"]
    sanitation = configs["MAIN-PRIORIZATORSPOTREBY-PRITUV-SANITACE"]
    assert sanitation["value"] == "1"
    assert [x["value"] for x in sanitation["other_buttons"]] == ["0"]


def test_curve_pipeline_preserves_both_circuits_and_ignores_floor_curing():
    raw = []
    for page, register in [("OKRUH20.XML", "__R10"), ("OKRUH21.XML", "__R20")]:
        raw += client_module.parse_xml_entities(f'<root><INPUT P="TO-EK00" NAME="{register}_REAL_.1f" VALUE="-13"/><INPUT P="TO-NATOP-START" NAME="__R30_BOOL_i" VALUE="1"/></root>', page)
    data, metadata = helpers.process_entities(raw, {"TO-EK00": {"entity_type": "number", "writable": True}}, "english")
    assert set(data["numbers"]) == {"xcc_to_ek00", "xcc_okruh1_ek00"}
    assert all(metadata[key]["device"] == "OKRUH" for key in data["numbers"])


def metadata(prop, writable=False, register="__R100_TIME_Thh:mm"):
    return {"prop": prop, "descriptor_config": {"time_control": writable}, "data": {"attributes": {"internal_name": register}}}


def test_clock_selection_and_duration_format():
    for prop in ["PAGE-OKRUH10-US-MON-TON1", "PAGE-OKRUH112-US-SUN-TOFF2", "PAGE-TUV11-US-TUE-TON2"]:
        assert controls.clock_control(metadata(prop))
    assert controls.clock_control(metadata("TSC-CAS", True))
    assert not controls.clock_control(metadata("TSC-CAS", False))
    assert not controls.clock_control(metadata("PAGE-TUV11-US-MON-TON1", register=""))
    assert not controls.clock_control(metadata("PAGE-TUV11-CS-MON-TON1"))
    assert not controls.clock_control(metadata("TO-ADAPTACE-DOCASNEBEZCIDLACAS", True))
    assert controls.duration_prop("OKRUH1-ADAPTACE-DOCASNEBEZCIDLACAS")
    assert controls.clock_value("08:10") == time(8, 10)
    assert controls.clock_value("24:00") is None
    assert controls.duration_minutes("27:30") == 1650
    assert controls.duration_value(90) == "01:30"
    with pytest.raises(ValueError):
        controls.duration_value(1.5)
    assert "period 2 end" in controls.schedule_name("PAGE-TUV11-US-MON-TOFF2")


def test_new_upstream_clock_controls_are_additive_and_descriptor_gated():
    item = metadata("PAGE-TUV21-CS-MON-TON1", True)
    item["descriptor_config"]["entity_type"] = "time"
    assert controls.clock_control(item)
    item["descriptor_config"]["time_control"] = False
    assert not controls.clock_control(item)


@pytest.mark.asyncio
@pytest.mark.parametrize("prop,page,raw_prop", [
    ("TO-EK00", "OKRUH20.XML", "TO-EK00"),
    ("OKRUH1-EK111", "OKRUH21.XML", "TO-EK111"),
    ("OKRUH12-POSUN", "OKRUH212.XML", "TO-POSUN"),
    ("PAGE-OKRUH11-US-MON-TON1", "OKRUH11.XML", "US-MON-TON1"),
    ("PAGE-TUV11-US-SUN-TOFF2", "TUV11.XML", "US-SUN-TOFF2"),
    ("TSC-CAS", "TUV11.XML", "TSC-CAS"),
    ("TUVTPS-DAY10-ONTIME", "TUV13.XML", "TUVTPS-DAY10-ONTIME"),
    ("MAIN-PRIORIZATORSPOTREBY-PRITUV-SANITACE", "TUV11.XML", "MAIN-PRIORIZATORSPOTREBY-PRITUV-SANITACE"),
])
async def test_native_write_routes(prop, page, raw_prop):
    raw = client_module.parse_xml_entities(
        f'<root><INPUT P="{raw_prop}" NAME="__R100_TIME_Thh:mm" VALUE="08:00"/></root>', page)
    _, metadata = helpers.process_entities(raw, {}, "english")
    target = writer.resolve_write_target("xcc_" + helpers.format_entity_id_suffix(prop), metadata)
    assert (target.page, target.register) == (page, "__R100_TIME_Thh:mm")
    client = client_module.XCCClient("192.0.2.1", "test", "test")
    response = MagicMock(status=200)
    response.read = AsyncMock(return_value=b"<ok/>")
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=response)
    context.__aexit__ = AsyncMock(return_value=False)
    client.session = MagicMock()
    client.session.post.return_value = context
    assert await client.write_register(target.page, target.register, "0")
    client.session.post.assert_called_once_with(
        f"http://192.0.2.1/{page}", data={"__R100_TIME_Thh:mm": "0"})


@pytest.mark.asyncio
async def test_discovery_follows_enabled_circuits_and_curve_groups():
    pages = _load_module("_fork_pages_curve", "pages.py")
    menu = [pages.MenuPage("okruh.xml?page=3", "Guest wing", "", True),
            pages.MenuPage("okruh.xml?page=4", "Unused", "", False)]
    selected = pages.selected_pages(menu, {})
    assert [page.url for page in selected] == ["okruh.xml?page=3"]
    xml = '<page><block data="OKRUH1"/><block data="OKRUH2"/></page>'
    assert set(pages.data_pages_of(selected[0], xml)) == {"OKRUH13.XML", "OKRUH23.XML"}


@pytest.mark.asyncio
async def test_declared_temperature_raising_page_is_discovered():
    pages = _load_module("_fork_pages_tuv", "pages.py")
    page = pages.MenuPage("tuv1.xml", "DHW", "", True)
    assert set(pages.data_pages_of(
        page, '<page><block data="TUV13"/><block data="TUV12"/></page>'
    )) == {"TUV13.XML", "TUV12.XML"}


def test_time_entity_write_resolution_preserves_sensor_register():
    key = "xcc_page_tuv11_us_mon_ton1"
    metadata = {key: {"prop": "PAGE-TUV11-US-MON-TON1", "page": "TUV11.XML",
                     "data": {"attributes": {"internal_name": "__R39409_TIME_Thh:mm"}}}}
    resolved = writer.resolve_write_target(key, metadata)
    assert resolved.prop == "PAGE-TUV11-US-MON-TON1"
    assert resolved.register == "__R39409_TIME_Thh:mm"


def test_time_platform_loads_once_and_preserves_identity():
    tree = ast.parse((ROOT / "time.py").read_text(encoding="utf-8"))
    source = (ROOT / "time.py").read_text(encoding="utf-8")
    assert "async_config_entry_first_refresh" not in source
    class Base:
        def __init__(self, coordinator, key):
            self.coordinator = coordinator
            self.entity_id_suffix = key
            self._entity_data = coordinator.get_entity_data(key)
            self._attr_unique_id = "ip_" + key
    class TimeEntity:
        pass
    class HAError(Exception):
        pass
    node = next(n for n in tree.body if isinstance(n, ast.ClassDef))
    ns = {"XCCEntity": Base, "TimeEntity": TimeEntity, "time": time, "schedule_name": controls.schedule_name,
          "clock_value": controls.clock_value, "HomeAssistantError": HAError}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "time.py", "exec"), ns)
    entry = {"prop": "PAGE-TUV11-US-MON-TON1", "data": {"state": "09:00"}}
    coord = SimpleNamespace(get_entity_data=lambda key: entry, last_update_success=True,
                            async_set_entity_value=AsyncMock(return_value=True))
    entity = ns["XCCTime"](coord, "xcc_page_tuv11_us_mon_ton1")
    assert entity.entity_id == "time.xcc_page_tuv11_us_mon_ton1"
    assert entity.native_value == time(9)
    asyncio.run(entity.async_set_value(time(10, 30)))
    coord.async_set_entity_value.assert_awaited_once_with("xcc_page_tuv11_us_mon_ton1", "10:30")
    entry["data"]["state"] = "10:30"
    assert entity.native_value == time(10, 30)
    entry["data"]["state"] = "unavailable"
    assert not entity.available
    coord.async_set_entity_value.return_value = False
    with pytest.raises(HAError):
        asyncio.run(entity.async_set_value(time(11)))
    with pytest.raises(HAError):
        asyncio.run(entity.async_set_value(time(11, 0, 30)))


def test_sanitation_stop_preserves_run_identity_and_action_values():
    prop = "MAIN-PRIORIZATORSPOTREBY-PRITUV-SANITACE"
    raw = client_module.parse_xml_entities(
        f'<root><INPUT P="{prop}" NAME="__R20.1_BOOL_i" VALUE="0"/></root>', "TUV11.XML")
    _, metadata = helpers.process_entities(raw, {prop: {
        "entity_type": "button", "writable": True, "value": "1",
        "other_buttons": [{"value": "0", "friendly_name_en": "Stop"}],
    }}, "english")
    key = "xcc_" + helpers.format_entity_id_suffix(prop)
    assert metadata[key]["descriptor_config"]["value"] == "1"
    assert metadata[key + "_stop"]["descriptor_config"]["value"] == "0"
    assert writer.resolve_write_target(key + "_stop", metadata).register == "__R20.1_BOOL_i"


@pytest.mark.asyncio
async def test_duration_command_success_failure_and_cancellation():
    tree = ast.parse((ROOT / "number.py").read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "XCCDuration")
    node = next(n for n in cls.body if isinstance(n, ast.AsyncFunctionDef))
    class HAError(Exception):
        pass
    ns = {"duration_value": controls.duration_value, "HomeAssistantError": HAError}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "number.py", "exec"), ns)
    command = AsyncMock(return_value=True)
    entity = SimpleNamespace(coordinator=SimpleNamespace(async_set_entity_value=command),
                             entity_id_suffix="xcc_tuvdobaklidu", native_max_value=1439)
    await ns["async_set_native_value"](entity, 45)
    command.assert_awaited_once_with("xcc_tuvdobaklidu", "00:45")
    for outcome in [False, OSError("offline"), asyncio.CancelledError()]:
        command.reset_mock()
        command.return_value = outcome
        command.side_effect = outcome if isinstance(outcome, BaseException) else None
        error = asyncio.CancelledError if isinstance(outcome, asyncio.CancelledError) else HAError
        with pytest.raises(error):
            await ns["async_set_native_value"](entity, 45)
    command.reset_mock()
    with pytest.raises(HAError):
        await ns["async_set_native_value"](entity, 1.5)
    command.assert_not_awaited()
