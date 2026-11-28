import importlib.util
import pathlib
import sys
import unittest
from unittest import mock

_SPEC = importlib.util.spec_from_file_location(
    "audio_input_ctl", pathlib.Path(__file__).with_name("audio-input-ctl.py")
)
ctl = importlib.util.module_from_spec(_SPEC)
assert _SPEC.loader is not None
_SPEC.loader.exec_module(ctl)


SAMPLE_CARDS = """Card #58
\tName: alsa_card.pci-0000_00_1f.3-platform-sof_sdw
\tDriver: alsa
\tProfiles:
\t\toff: Off (sinks: 0, sources: 0, priority: 0, available: yes)
\t\tHiFi: Play HiFi quality Music (sinks: 5, sources: 2, priority: 10400, available: yes)
\t\tpro-audio: Pro Audio (sinks: 6, sources: 2, priority: 1, available: yes)
\tActive Profile: HiFi
"""

SAMPLE_SOURCES = """Source #66
\tState: SUSPENDED
\tName: alsa_input.pci-0000_00_1f.3-platform-sof_sdw.HiFi__Headset__source
\tDescription: HD Audio Headset Microphone
\tMonitor of Sink: n/a
\tProperties:
\t\talsa.card = "0"
\t\tdevice.name = "alsa_card.pci-0000_00_1f.3-platform-sof_sdw"
\t\tnode.nick = "Headset Microphone"
\tPorts:
\t\t[In] Headset: Headset Microphone (type: Headset, priority: 200, not available)
\tActive Port: [In] Headset

Source #70
\tState: SUSPENDED
\tName: alsa_input.pci-0000_00_1f.3.analog-stereo
\tDescription: Built-in Audio Analog Stereo
\tMonitor of Sink: n/a
\tProperties:
\t\talsa.card = "1"
\t\tdevice.name = "alsa_card.pci-0000_00_1f.3"
\tPorts:
\t\tanalog-input-mic: Microphone (type: Mic, priority: 8700, available)
\t\tanalog-input-linein: Line In (type: Line, priority: 8100, available)
\tActive Port: analog-input-linein
"""

SAMPLE_AMIXER = """numid=29,iface=CARD,name='Headset Mic Jack'
  ; type=BOOLEAN,access=r-------,values=1
  : values=off
numid=5,iface=MIXER,name='rt711 FU0F Capture Volume'
  ; type=INTEGER,access=rw---R--,values=2,min=0,max=63,step=0
  : values=23,23
numid=7,iface=MIXER,name='rt711 FU15 Gain Volume'
  ; type=INTEGER,access=rw---R--,values=2,min=0,max=3,step=0
  : values=0,0
numid=8,iface=MIXER,name='rt711 GE49 Selected Mode'
  ; type=ENUMERATED,access=rw------,values=1,items=3
  ; Item #0 'Auto'
  ; Item #1 'Headphone'
  ; Item #2 'Headset'
  : values=2
"""


class AudioInputCtlTests(unittest.TestCase):
    def test_parse_cards(self):
        cards = ctl.parse_pactl_cards(SAMPLE_CARDS)
        card = cards["alsa_card.pci-0000_00_1f.3-platform-sof_sdw"]
        self.assertEqual(card["activeProfile"], "HiFi")
        self.assertTrue(card["hasProAudio"])

    def test_parse_sources_and_port_line_in(self):
        sources = ctl.parse_pactl_sources(SAMPLE_SOURCES)
        self.assertEqual(len(sources), 2)

        headset, analog = sources
        self.assertTrue(ctl.is_headset_jack_source(headset))
        self.assertFalse(headset["ports"][0]["available"])
        self.assertEqual(ctl.detect_port_line_in(headset), (None, None))

        mic_port, line_port = ctl.detect_port_line_in(analog)
        self.assertEqual(mic_port, "analog-input-mic")
        self.assertEqual(line_port, "analog-input-linein")
        self.assertEqual(analog["activePort"], "analog-input-linein")

    def test_parse_amixer_controls(self):
        controls = ctl.parse_amixer_controls(SAMPLE_AMIXER)
        self.assertEqual(controls["Headset Mic Jack"]["values"], ["off"])
        self.assertEqual(controls["rt711 FU0F Capture Volume"]["values"], ["23", "23"])
        self.assertEqual(controls["rt711 GE49 Selected Mode"]["items"][2], "Headset")
        self.assertEqual(ctl.first_int(controls["rt711 GE49 Selected Mode"]["values"]), 2)

    def test_validate_source_name(self):
        self.assertEqual(
            ctl.validate_source_name("alsa_input.pci-0000_00_1f.3-platform-sof_sdw.HiFi__Headset__source"),
            "alsa_input.pci-0000_00_1f.3-platform-sof_sdw.HiFi__Headset__source",
        )
        for bad in ["", "foo bar", "foo;rm -rf /", "$(whoami)", "a" * 300]:
            with self.assertRaises(ValueError):
                ctl.validate_source_name(bad)

    def test_set_input_mode_propagates_boost_failure(self):
        fake_info = {
            "alsa_input.headset": {
                "lineInKind": "rt711-gain",
                "cardIndex": 0,
            }
        }
        with mock.patch.object(ctl, "inspect_sources", return_value=fake_info):
            with mock.patch.object(
                ctl,
                "run_cmd",
                side_effect=[(1, "", "boost write failed"), (0, "", "")],
            ):
                res = ctl.set_input_mode("alsa_input.headset", "line")
        self.assertFalse(res["ok"])
        self.assertIn("boost write failed", res["error"])

    def test_run_cmd_enforces_output_limit(self):
        rc, out, err = ctl.run_cmd(
            [sys.executable, "-c", "print('x' * 5000)"],
            timeout=2.0,
            max_bytes=1024,
        )
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, "")
        self.assertIn("exceeded 1024 byte limit", err)


if __name__ == "__main__":
    unittest.main()
