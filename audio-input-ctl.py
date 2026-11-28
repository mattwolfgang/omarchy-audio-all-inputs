#!/usr/bin/env python3
"""Helper for the Omarchy Audio (All Inputs) plugin.

Inspects PipeWire sources/cards and ALSA mixer controls, force-enables
unavailable jack inputs (rt711-sdca Headset mode or Pro Audio fallback),
and switches a headset/jack input between Mic and Line-In modes.
"""

from __future__ import annotations

import json
import os
import re
import selectors
import subprocess
import sys
import time
from typing import Any

CMD_TIMEOUT_SEC = 3.0
MAX_OUTPUT_BYTES = 1024 * 1024

# rt711-sdca capture gain levels (rt711 FU0F Capture Volume: 0..63, -17.25 dB to +30.00 dB, 0.75 dB/step).
# 57 = +25.50 dB (matches ALSA UCM2 rt711-sdca/init.conf default for Headset Mic).
# 23 =  0.00 dB (unity gain / -25.5 dB attenuation for line-level sources).
RT711_MIC_CAPTURE_VOL = 57
RT711_LINE_CAPTURE_VOL = 23
RT711_LINE_MAX_VOL = 27
RT711_MIC_BOOST_DEFAULT = 0


def run_cmd(
    args: list[str],
    timeout: float = CMD_TIMEOUT_SEC,
    max_bytes: int = MAX_OUTPUT_BYTES,
) -> tuple[int, str, str]:
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    try:
        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
    except OSError as exc:
        return 1, "", str(exc)

    assert proc.stdout is not None and proc.stderr is not None
    sel = selectors.DefaultSelector()
    buffers: dict[str, bytearray] = {"stdout": bytearray(), "stderr": bytearray()}
    sel.register(proc.stdout, selectors.EVENT_READ, "stdout")
    sel.register(proc.stderr, selectors.EVENT_READ, "stderr")

    deadline = time.monotonic() + timeout
    error_msg = ""

    try:
        while sel.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                error_msg = "Command timed out"
                break
            events = sel.select(timeout=remaining)
            if not events:
                error_msg = "Command timed out"
                break
            for key, _ in events:
                stream_name = str(key.data)
                chunk = os.read(key.fd, 8192)
                if not chunk:
                    sel.unregister(key.fileobj)
                    continue
                buf = buffers[stream_name]
                if len(buf) + len(chunk) > max_bytes:
                    error_msg = f"Command {stream_name} exceeded {max_bytes} byte limit"
                    break
                buf.extend(chunk)
            if error_msg:
                break

        if error_msg:
            proc.kill()
            proc.wait(timeout=1.0)
            return 1, "", error_msg

        remaining = max(0.05, deadline - time.monotonic())
        rc = proc.wait(timeout=remaining)
        return (
            rc,
            buffers["stdout"].decode("utf-8", errors="replace"),
            buffers["stderr"].decode("utf-8", errors="replace"),
        )
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=1.0)
        return 1, "", "Command timed out"
    finally:
        sel.close()
        proc.stdout.close()
        proc.stderr.close()


def parse_pactl_cards(text: str) -> dict[str, dict[str, Any]]:
    cards: dict[str, dict[str, Any]] = {}
    current: dict[str, Any] | None = None
    in_profiles = False

    for line in text.splitlines():
        if line.startswith("Card #"):
            if current and current.get("name"):
                cards[current["name"]] = current
            current = {
                "name": "",
                "activeProfile": "",
                "profiles": [],
                "hasProAudio": False,
            }
            in_profiles = False
            continue
        if current is None:
            continue

        stripped = line.strip()
        if line.startswith("\tName: "):
            current["name"] = stripped.split(":", 1)[1].strip()
            in_profiles = False
        elif line.startswith("\tActive Profile: "):
            current["activeProfile"] = stripped.split(":", 1)[1].strip()
            in_profiles = False
        elif line == "\tProfiles:":
            in_profiles = True
        elif in_profiles:
            if line.startswith("\t\t"):
                prof_name = stripped.split(":", 1)[0].strip()
                if prof_name:
                    current["profiles"].append(prof_name)
                    if prof_name == "pro-audio":
                        current["hasProAudio"] = True
            else:
                in_profiles = False

    if current and current.get("name"):
        cards[current["name"]] = current
    return cards


def parse_pactl_sources(text: str) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    section = ""

    for line in text.splitlines():
        if line.startswith("Source #"):
            if current and current.get("name"):
                sources.append(current)
            current = {
                "name": "",
                "description": "",
                "monitorOf": "",
                "properties": {},
                "ports": [],
                "activePort": "",
            }
            section = ""
            continue
        if current is None:
            continue

        if line.startswith("\tName: "):
            current["name"] = line.split(":", 1)[1].strip()
            section = ""
        elif line.startswith("\tDescription: "):
            current["description"] = line.split(":", 1)[1].strip()
            section = ""
        elif line.startswith("\tMonitor of Sink: "):
            current["monitorOf"] = line.split(":", 1)[1].strip()
            section = ""
        elif line == "\tProperties:":
            section = "properties"
        elif line == "\tPorts:":
            section = "ports"
        elif line.startswith("\tActive Port: "):
            current["activePort"] = line.split(":", 1)[1].strip()
            section = ""
        elif line.startswith("\t") and not line.startswith("\t\t"):
            section = ""
        elif section == "properties" and line.startswith("\t\t"):
            if " = " in line:
                key, val = line.strip().split(" = ", 1)
                current["properties"][key.strip()] = val.strip().strip('"')
        elif section == "ports" and line.startswith("\t\t"):
            raw = line.strip()
            port_name = raw.split(":", 1)[0].strip()
            available = "not available" not in raw
            current["ports"].append(
                {
                    "name": port_name,
                    "raw": raw,
                    "available": available,
                }
            )

    if current and current.get("name"):
        sources.append(current)
    return sources


def parse_amixer_controls(text: str) -> dict[str, dict[str, Any]]:
    """Parse `amixer -c <N> contents` into a dict keyed by control name."""
    controls: dict[str, dict[str, Any]] = {}
    current_name = ""
    current: dict[str, Any] | None = None

    name_re = re.compile(r"name='([^']+)'")
    item_re = re.compile(r";\s*Item #(\d+)\s+'([^']*)'")

    for line in text.splitlines():
        if line.startswith("numid="):
            if current_name and current is not None:
                controls[current_name] = current
            match = name_re.search(line)
            current_name = match.group(1) if match else ""
            current = {"items": {}, "values": [], "type": ""}
            continue
        if current is None or not current_name:
            continue

        stripped = line.strip()
        if stripped.startswith("; type="):
            m = re.search(r"type=([A-Z0-9_]+)", stripped)
            if m:
                current["type"] = m.group(1)
        elif stripped.startswith("; Item #"):
            m = item_re.match(stripped)
            if m:
                current["items"][int(m.group(1))] = m.group(2)
        elif stripped.startswith(": values="):
            val_str = stripped.split("=", 1)[1].strip()
            current["values"] = [v.strip() for v in val_str.split(",") if v.strip() != ""]

    if current_name and current is not None:
        controls[current_name] = current
    return controls


def detect_port_line_in(source: dict[str, Any]) -> tuple[str | None, str | None]:
    """Return (mic_port, line_port) if the source exposes both Mic and Line In ports."""
    mic_port: str | None = None
    line_port: str | None = None

    for port in source.get("ports", []):
        name = port["name"]
        blob = port["raw"].lower()
        is_line = bool(re.search(r"\bline[- ]?in\b|linein|type:\s*line", blob))
        is_mic = bool(re.search(r"\bmic\b|microphone|headset|type:\s*mic|type:\s*headset", blob))
        if is_line and not line_port:
            line_port = name
        elif is_mic and not is_line and not mic_port:
            mic_port = name

    if mic_port and line_port:
        return mic_port, line_port
    return None, None


def is_headset_jack_source(source: dict[str, Any]) -> bool:
    props = source.get("properties", {})
    blob = " ".join(
        [
            source.get("name", ""),
            source.get("description", ""),
            props.get("node.nick", ""),
            props.get("device.profile.name", ""),
            props.get("device.profile.description", ""),
            props.get("device.icon_name", ""),
            " ".join(p["raw"] for p in source.get("ports", [])),
        ]
    ).lower()
    return "headset" in blob or "jack in" in blob


def first_int(values: list[str]) -> int | None:
    if not values:
        return None
    try:
        return int(values[0])
    except ValueError:
        return None


def inspect_sources() -> dict[str, dict[str, Any]]:
    rc_src, out_src, _ = run_cmd(["pactl", "list", "sources"])
    if rc_src != 0:
        return {}
    rc_cards, out_cards, _ = run_cmd(["pactl", "list", "cards"])
    cards = parse_pactl_cards(out_cards) if rc_cards == 0 else {}
    sources = parse_pactl_sources(out_src)

    amixer_cache: dict[int, dict[str, dict[str, Any]]] = {}
    result: dict[str, dict[str, Any]] = {}

    for src in sources:
        name = src["name"]
        if src["monitorOf"] and src["monitorOf"] != "n/a":
            continue
        props = src["properties"]
        if props.get("device.class") == "monitor":
            continue

        ports = src["ports"]
        available = (len(ports) == 0) or any(p["available"] for p in ports)

        card_index: int | None = None
        if "alsa.card" in props:
            try:
                card_index = int(props["alsa.card"])
            except ValueError:
                card_index = None

        card_name = props.get("device.name", "")
        card_info = cards.get(card_name, {})
        active_profile = card_info.get("activeProfile", "")
        has_pro_audio = bool(card_info.get("hasProAudio", False))

        controls: dict[str, dict[str, Any]] = {}
        if card_index is not None:
            if card_index not in amixer_cache:
                rc_mix, out_mix, _ = run_cmd(["amixer", "-c", str(card_index), "contents"])
                amixer_cache[card_index] = parse_amixer_controls(out_mix) if rc_mix == 0 else {}
            controls = amixer_cache[card_index]

        jack_mode_control = ""
        jack_mode = ""
        headset_jack_on: bool | None = None
        force_enable_kind = ""
        line_in_kind = ""
        line_in_active = False
        mic_port, line_port = detect_port_line_in(src)

        if mic_port and line_port:
            line_in_kind = "port"
            line_in_active = src["activePort"] == line_port

        headset_source = is_headset_jack_source(src)
        if headset_source and controls:
            for ctrl_name, ctrl in controls.items():
                if ctrl_name.endswith("GE49 Selected Mode") and "Headset" in ctrl["items"].values():
                    jack_mode_control = ctrl_name
                    idx = first_int(ctrl["values"])
                    if idx is not None:
                        jack_mode = ctrl["items"].get(idx, "")
                    break

            if "Headset Mic Jack" in controls and controls["Headset Mic Jack"]["values"]:
                headset_jack_on = controls["Headset Mic Jack"]["values"][0] == "on"

            if not line_in_kind and "rt711 FU0F Capture Volume" in controls:
                line_in_kind = "rt711-gain"
                cap_vol = first_int(controls["rt711 FU0F Capture Volume"]["values"])
                boost_vol = (
                    first_int(controls["rt711 FU15 Gain Volume"]["values"])
                    if "rt711 FU15 Gain Volume" in controls
                    else 0
                )
                line_in_active = (
                    cap_vol is not None
                    and cap_vol <= RT711_LINE_MAX_VOL
                    and (boost_vol is None or boost_vol == 0)
                )

        if jack_mode_control:
            force_enable_kind = "rt711-headset"
        elif card_name and has_pro_audio and active_profile != "pro-audio":
            force_enable_kind = "pro-audio"

        result[name] = {
            "available": available,
            "cardIndex": card_index,
            "cardName": card_name,
            "activeProfile": active_profile,
            "hasProAudio": has_pro_audio,
            "jackModeControl": jack_mode_control,
            "jackMode": jack_mode,
            "headsetJackOn": headset_jack_on,
            "canForceEnable": bool(force_enable_kind),
            "forceEnableKind": force_enable_kind,
            "lineInKind": line_in_kind,
            "lineInActive": line_in_active,
            "micPort": mic_port,
            "linePort": line_port,
        }

    return result


def validate_source_name(name: str) -> str:
    if not name or len(name) > 256 or not re.fullmatch(r"[A-Za-z0-9._:@/-]+", name):
        raise ValueError("Invalid source name")
    return name


def force_enable(source_name: str) -> dict[str, Any]:
    validate_source_name(source_name)
    info = inspect_sources().get(source_name)
    if not info:
        return {"ok": False, "error": "Audio input not found"}

    kind = info.get("forceEnableKind", "")
    card_index = info.get("cardIndex")
    card_name = info.get("cardName", "")

    if kind == "rt711-headset" and card_index is not None:
        ctrl = info["jackModeControl"]
        rc, _, err = run_cmd(["amixer", "-c", str(card_index), "cset", f"name={ctrl}", "Headset"])
        if rc != 0:
            return {"ok": False, "error": err.strip() or "Failed to set Headset mode"}
        run_cmd(["amixer", "-c", str(card_index), "cset", "name=Headset Mic Switch", "on"])
        run_cmd(["amixer", "-c", str(card_index), "cset", "name=rt711 FU0F Capture Switch", "1"])

        time.sleep(0.25)
        refreshed = inspect_sources().get(source_name, {})
        if refreshed.get("available"):
            run_cmd(["pactl", "set-default-source", source_name])
            return {"ok": True, "action": "rt711-headset", "replugNeeded": False}
        return {
            "ok": True,
            "action": "rt711-headset",
            "replugNeeded": True,
            "message": "Headset mode set — unplug and replug the 3.5mm jack once",
        }

    if kind == "pro-audio" and card_name:
        rc, _, err = run_cmd(["pactl", "set-card-profile", card_name, "pro-audio"])
        if rc != 0:
            return {"ok": False, "error": err.strip() or "Failed to switch to Pro Audio"}
        return {"ok": True, "action": "pro-audio", "replugNeeded": False}

    return {"ok": False, "error": "No hardware override available for this input"}


def set_input_mode(source_name: str, mode: str) -> dict[str, Any]:
    validate_source_name(source_name)
    if mode not in ("mic", "line"):
        return {"ok": False, "error": "Mode must be 'mic' or 'line'"}

    info = inspect_sources().get(source_name)
    if not info:
        return {"ok": False, "error": "Audio input not found"}

    kind = info.get("lineInKind", "")
    if kind == "port":
        target_port = info["linePort"] if mode == "line" else info["micPort"]
        if not target_port:
            return {"ok": False, "error": "Target port unavailable"}
        rc, _, err = run_cmd(["pactl", "set-source-port", source_name, target_port])
        if rc != 0:
            return {"ok": False, "error": err.strip() or "Failed to switch input port"}
        return {"ok": True, "kind": "port", "mode": mode, "port": target_port}

    if kind == "rt711-gain" and info.get("cardIndex") is not None:
        card = str(info["cardIndex"])
        boost_val = "0" if mode == "line" else str(RT711_MIC_BOOST_DEFAULT)
        cap_val = str(RT711_LINE_CAPTURE_VOL if mode == "line" else RT711_MIC_CAPTURE_VOL)

        rc_boost, _, err_boost = run_cmd(
            ["amixer", "-c", card, "cset", "name=rt711 FU15 Gain Volume", boost_val]
        )
        if rc_boost != 0:
            return {"ok": False, "error": err_boost.strip() or "Failed to update rt711 boost gain"}

        rc_vol, _, err_vol = run_cmd(
            ["amixer", "-c", card, "cset", "name=rt711 FU0F Capture Volume", cap_val]
        )
        if rc_vol != 0:
            return {"ok": False, "error": err_vol.strip() or "Failed to update rt711 capture volume"}

        return {"ok": True, "kind": "rt711-gain", "mode": mode}

    return {"ok": False, "error": "This input does not support Mic / Line switching"}


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(json.dumps({"ok": False, "error": "Usage: audio-input-ctl.py <inspect|enable|set-input-mode>"}))
        return 1

    cmd = argv[1]
    try:
        if cmd == "inspect":
            print(json.dumps(inspect_sources()))
            return 0
        if cmd == "enable" and len(argv) >= 3:
            res = force_enable(argv[2])
            print(json.dumps(res))
            return 0 if res.get("ok") else 1
        if cmd == "set-input-mode" and len(argv) >= 4:
            res = set_input_mode(argv[2], argv[3])
            print(json.dumps(res))
            return 0 if res.get("ok") else 1
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1

    print(json.dumps({"ok": False, "error": f"Unknown command: {cmd}"}))
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
