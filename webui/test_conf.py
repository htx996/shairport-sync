import re
from pathlib import Path
from types import SimpleNamespace

import app as app_module
from app import (
    DEFAULTS,
    EQ_SAMPLE_RATES,
    choose_shairport_container,
    discover_interfaces,
    escape_libconfig_string,
    generate_config,
    normalize_settings,
    parse_aplay_devices,
    read_text_file,
    write_equalizer_ir_files,
)


def top_level_general_count(config_text):
    return len(re.findall(r"(?m)^general\s*=", config_text))


def test_unicode_and_special_chars_are_escaped():
    settings = normalize_settings(
        {
            "name": '客厅 "HomePod" \\ {测试} 🎵',
            "audio_device": "hw:1,0",
            "mixer_control_name": "PCM",
        }
    )
    config_text = generate_config(settings)

    assert 'name = "客厅 \\"HomePod\\" \\\\ {测试} 🎵";' in config_text
    assert 'output_device = "hw:1,0";' in config_text
    assert "mixer_control_name = \"PCM\";" in config_text
    assert top_level_general_count(config_text) == 1


def test_injection_device_name_cannot_escape_string_literal():
    malicious = 'evil"; }; general = { name = "pwned'
    config_text = generate_config({"name": malicious})

    assert 'evil\\"; }; general = { name = \\"pwned' in config_text
    assert top_level_general_count(config_text) == 1
    assert re.search(r'(?m)^general\s*=\s*\{\s*name\s*=\s*"pwned"', config_text) is None


def test_volume_range_is_clamped_to_valid_bounds():
    too_low = normalize_settings({"volume_range_db": -1})
    too_high = normalize_settings({"volume_range_db": 999})

    assert too_low["volume_range_db"] == 30
    assert too_high["volume_range_db"] == 150
    assert "volume_range_db = 30;" in generate_config(too_low)
    assert "volume_range_db = 150;" in generate_config(too_high)


def test_volume_max_is_clamped_to_zero_or_lower():
    too_high = normalize_settings({"volume_max_db": 18})
    too_low = normalize_settings({"volume_max_db": -999})

    assert too_high["volume_max_db"] == 0.0
    assert too_low["volume_max_db"] == -144.0
    assert "volume_max_db = 0.0;" in generate_config(too_high)
    assert "volume_max_db = -144.0;" in generate_config(too_low)


def test_invalid_enums_and_devices_fall_back():
    settings = normalize_settings(
        {
            "model": "DefinitelyNotAHomePod",
            "ignore_volume_control": "maybe",
            "audio_device": 'hw:1,0"; bad',
            "interface": "eth0;bad",
        }
    )

    assert settings["model"] == DEFAULTS["model"]
    assert settings["ignore_volume_control"] == DEFAULTS["ignore_volume_control"]
    assert settings["audio_device"] == DEFAULTS["audio_device"]
    assert settings["interface"] == ""


def test_interface_is_ignored_for_host_network_mode():
    assert normalize_settings({"interface": "bridge0"})["interface"] == ""
    assert normalize_settings({"interface": "br0"})["interface"] == ""
    assert normalize_settings({"interface": "eth0"})["interface"] == ""
    assert "interface =" not in generate_config({"interface": "eth0"})


def test_discover_interfaces_filters_virtual_bridges(tmp_path, monkeypatch):
    net_dir = tmp_path / "net"
    net_dir.mkdir()
    for name in ["lo", "docker0", "br-test", "br0", "bridge0", "veth123", "eth0", "eth1"]:
        iface = net_dir / name
        iface.mkdir()
        (iface / "operstate").write_text("up\n", encoding="utf-8")
        (iface / "address").write_text("00:11:22:33:44:55\n", encoding="utf-8")
        (iface / "carrier").write_text("1\n", encoding="utf-8")
        (iface / "speed").write_text("2500\n", encoding="utf-8")
    (net_dir / "lanbridge").mkdir()
    (net_dir / "lanbridge" / "bridge").mkdir()

    monkeypatch.setenv("NET_CLASS_DIR", str(net_dir))

    assert [item["name"] for item in discover_interfaces()] == ["eth0", "eth1"]


def test_parse_aplay_devices_lists_hdmi_and_usb_outputs():
    output = """**** List of PLAYBACK Hardware Devices ****
card 0: PCH [HDA Intel PCH], device 3: HDMI 0 [HDMI 0]
  Subdevices: 1/1
  Subdevice #0: subdevice #0
card 0: PCH [HDA Intel PCH], device 7: HDMI 1 [HDMI 1]
  Subdevices: 1/1
  Subdevice #0: subdevice #0
card 0: PCH [HDA Intel PCH], device 8: HDMI 2 [HDMI 2]
  Subdevices: 1/1
  Subdevice #0: subdevice #0
card 0: PCH [HDA Intel PCH], device 9: HDMI 3 [HDMI 3]
  Subdevices: 1/1
  Subdevice #0: subdevice #0
card 1: US05 [US05], device 0: USB Audio [USB Audio]
  Subdevices: 1/1
  Subdevice #0: subdevice #0
"""

    devices = parse_aplay_devices(output)

    assert [item["id"] for item in devices] == ["hw:0,3", "hw:0,7", "hw:0,8", "hw:0,9", "hw:1,0"]
    assert devices[-1]["label"] == "hw:1,0 · US05 · USB Audio"


def test_empty_strings_use_safe_defaults():
    settings = normalize_settings(
        {
            "name": "",
            "model": "",
            "audio_device": "",
            "volume_range_db": "",
            "volume_max_db": "",
        }
    )

    assert settings["name"] == DEFAULTS["name"]
    assert settings["model"] == DEFAULTS["model"]
    assert settings["audio_device"] == DEFAULTS["audio_device"]
    assert settings["volume_range_db"] == DEFAULTS["volume_range_db"]
    assert settings["volume_max_db"] == DEFAULTS["volume_max_db"]


def test_default_name_is_plain_airplay():
    assert DEFAULTS["name"] == "AirPlay"
    assert normalize_settings({})["name"] == "AirPlay"


def test_equalizer_is_disabled_by_default():
    settings = normalize_settings({})

    assert settings["equalizer_enabled"] == "no"
    assert settings["equalizer_preset"] == "flat"
    assert "dsp =" not in generate_config(settings)


def test_equalizer_values_are_clamped_and_invalid_preset_falls_back():
    settings = normalize_settings(
        {
            "equalizer_enabled": "yes",
            "equalizer_preset": "evil",
            "equalizer_bands": {"60": 99, "1000": -99, "12000": "bad"},
        }
    )

    assert settings["equalizer_enabled"] == "no"
    assert settings["equalizer_preset"] == "flat"
    assert settings["equalizer_bands"]["60"] == 12.0
    assert settings["equalizer_bands"]["1000"] == -12.0
    assert settings["equalizer_bands"]["12000"] == 0.0
    config_text = generate_config(settings)
    assert "dsp =" not in config_text
    assert "convolution_ir_files" not in config_text


def test_legacy_equalizer_settings_do_not_write_ir_files(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "CONFIG_DIR", tmp_path)

    written = write_equalizer_ir_files(
        {
            "equalizer_enabled": "yes",
            "equalizer_bands": {"60": 6, "150": 3, "1000": 0, "6000": -2},
        }
    )

    assert written == []
    assert not any((tmp_path / f"equalizer_{sample_rate}.wav").exists() for sample_rate in EQ_SAMPLE_RATES)


def test_escape_libconfig_string_handles_backslash_before_quote():
    assert escape_libconfig_string(r'bad \" name') == r"bad \\\" name"


def test_read_text_file_tolerates_sysfs_read_errors(monkeypatch):
    def raise_oserror(*args, **kwargs):
        raise OSError("Invalid argument")

    monkeypatch.setattr(Path, "read_text", raise_oserror)

    assert read_text_file(Path("/sys/class/net/eth0/speed")) == ""


def fake_container(name, image, service="", status="running"):
    labels = {}
    if service:
        labels["com.docker.compose.service"] = service
    return SimpleNamespace(
        name=name,
        status=status,
        labels=labels,
        image=SimpleNamespace(tags=[image]),
        attrs={"Config": {"Image": image, "Labels": labels}},
    )


def test_container_discovery_prefers_receiver_over_panel():
    receiver = fake_container(
        "airplay-shairport-sync-1",
        "docker.io/hanfu1997/airplay:latest",
        "shairport-sync",
    )
    panel = fake_container(
        "airplay-webui-1",
        "docker.io/hanfu1997/airplay-panel:latest",
        "webui",
    )

    assert choose_shairport_container([panel, receiver]) is receiver


def test_container_discovery_uses_image_when_name_is_rewritten():
    receiver = fake_container(
        "airplay-panel-shairport-sync-1",
        "hanfu1997/airplay:latest",
    )

    assert choose_shairport_container([receiver]) is receiver


def test_container_discovery_rejects_unrelated_running_container():
    unrelated = fake_container("note-service", "example/notes:latest")

    assert choose_shairport_container([unrelated]) is None


def test_container_discovery_rejects_image_repository_prefix_collisions():
    similar = fake_container("audio-tools", "hanfu1997/airplay-tools:latest")
    mirrored = fake_container("unrelated-mirror", "mirror.example/hanfu1997/airplay:latest")

    assert choose_shairport_container([similar, mirrored]) is None


def test_container_discovery_accepts_docker_hub_alias_and_digest():
    receiver = fake_container("second-room", "index.docker.io/hanfu1997/airplay@sha256:" + "a" * 64)

    assert choose_shairport_container([receiver]) is receiver


def test_container_discovery_keeps_custom_image_hint_for_stopped_receiver(monkeypatch):
    monkeypatch.setattr(app_module, "AIRPLAY_IMAGE_HINTS", ("example/custom-receiver",))
    receiver = fake_container("second-room", "example/custom-receiver:v1", status="exited")
    unrelated = fake_container("note-service", "example/notes:latest")

    assert choose_shairport_container([unrelated, receiver]) is receiver


def test_realtime_volume_does_not_persist_unsaved_settings(monkeypatch):
    saved_settings = normalize_settings(
        {
            "name": "Saved AirPlay",
            "model": "AirPort10,115",
            "audio_device": "hw:1,0",
            "mixer_control_name": "PCM",
            "volume_percent": 40,
        }
    )
    persisted = []
    applied = []

    monkeypatch.setattr(app_module, "load_settings", lambda: saved_settings)
    monkeypatch.setattr(app_module, "save_settings", lambda settings: persisted.append(settings))
    monkeypatch.setattr(
        app_module,
        "apply_hardware_volume",
        lambda settings: applied.append(settings) or {"ok": True},
    )

    response = app_module.app.test_client().post(
        "/api/volume",
        json={
            "name": "Unsaved name",
            "model": "AudioAccessory6,1",
            "audio_device": "hw:1,0",
            "mixer_control_name": "PCM",
            "volume_percent": 86,
        },
    )

    assert response.status_code == 200
    assert response.get_json()["ok"] is True
    assert persisted == []
    assert applied[0]["volume_percent"] == 86


def test_cross_origin_post_is_rejected(monkeypatch):
    monkeypatch.delenv("PANEL_PASSWORD", raising=False)
    monkeypatch.setattr(app_module, "restart_shairport", lambda: {"ok": True})
    with app_module.app.test_client() as client:
        assert client.post("/api/restart", headers={"Origin": "https://other.example"}).status_code == 403
        assert client.post("/api/restart", headers={"Origin": "http://localhost"}).get_json() == {"ok": True}


def test_panel_accepts_non_ascii_basic_auth(monkeypatch):
    import base64

    monkeypatch.setenv("PANEL_USER", "管理员")
    monkeypatch.setenv("PANEL_PASSWORD", "测试密码")
    credentials = base64.b64encode("管理员:测试密码".encode()).decode()
    with app_module.app.test_client() as client:
        assert client.get("/api/config").status_code == 401
        assert client.get("/api/config", headers={"Authorization": f"Basic {credentials}"}).status_code == 200


def test_non_object_json_cannot_overwrite_settings(monkeypatch):
    monkeypatch.delenv("PANEL_PASSWORD", raising=False)
    with app_module.app.test_client() as client:
        assert client.post("/api/save", json=[]).status_code == 400
        assert client.post("/api/save", json=["bad"]).status_code == 400


def test_live_eq_is_independent_of_config_and_has_separate_favorite(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(app_module, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(app_module, "live_eq_supported", lambda: True)
    client = app_module.app.test_client()
    assert client.get("/api/live-eq").json == {
        "enabled": False, "gains": [0] * 7, "favorite": None, "supported": True
    }
    gains = [1.5, 0, -1, 2, -3, 12, -12]
    body = {"enabled": True, "gains": gains}
    assert client.post("/api/live-eq", json=body).json == body
    path = tmp_path / "config" / "live-eq.v1"
    assert list(path.parent.iterdir()) == [path]
    assert path.read_bytes() == b"EQ1 1 3 0 -2 4 -6 24 -24\n"
    assert client.post("/api/live-eq/favorite", json=body).status_code == 200
    assert client.post("/api/live-eq", json={"enabled": False, "gains": [0] * 7}).status_code == 200
    state = client.get("/api/live-eq").json
    assert not state["enabled"] and state["gains"] == [0] * 7 and state["favorite"] == gains
    path.write_bytes(b"bad input")
    assert not client.get("/api/live-eq").json["enabled"]


def test_live_eq_rejects_bad_requests(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "CONFIG_DIR", tmp_path)
    client = app_module.app.test_client()
    for value in [0.1, 12.5, -13, True, "bad", None, float("nan"), float("inf")]:
        body = {"enabled": True, "gains": [value] + [0] * 6}
        assert client.post("/api/live-eq", json=body).status_code == 400
    assert client.post("/api/live-eq", json={"enabled": True, "gains": [0]}).status_code == 400
    assert client.post("/api/live-eq", json={}, headers={"Origin": "http://other"}).status_code == 403
    assert not list(tmp_path.iterdir())
