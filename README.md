# Audio (All Inputs) for Omarchy

A drop-in replacement for the built-in [Omarchy](https://omarchy.org) audio panel
(`omarchy.audio`) that keeps all PipeWire audio inputs visible in the panel even
when ALSA/PipeWire jack detection reports a port as unplugged (`not available`),
adds an inline **Enable** action for unavailable jack inputs, and adds a
**Mic | Line** switch next to the headset/jack input.

Useful when you keep a headphone/microphone splitter, inline adapter, or
line-level audio source connected to a combo jack.

## Features

- **Show unplugged inputs:** Lists every PipeWire audio input regardless of jack
  availability (configurable via `showUnavailableInputs`).
- **Unplugged badge + inline `Enable` button:** Unavailable inputs are clearly
  marked `Unplugged` and offer an `Enable` button (also triggered by clicking
  the row):
  - On Realtek `rt711-sdca` SoundWire codecs (such as Dell Latitude/XPS), sets
    `rt711 GE49 Selected Mode` to `Headset`, enables the capture switches, and
    tells you if a one-time jack replug is needed to latch `Headset Mic Jack`.
  - On other ALSA cards with a `pro-audio` profile, switches the card to
    **Pro Audio** so unplugged capture PCMs become selectable in WirePlumber.
- **Inline `Mic | Line` switch:** Appears next to inputs that support it:
  - On cards exposing both PipeWire `Microphone` and `Line In` ports, switches
    the active PipeWire port directly.
  - On Realtek `rt711-sdca` combo jacks (which only wire a single mono input pin
    `MIC2`), toggles the hardware preamp between **Mic** (`+25.5 dB` UCM default
    capture gain) and **Line** (`0 dB` boost and `0 dB` capture gain) so
    line-level signals don't clip.

## Install

```bash
omarchy plugin add https://github.com/mattwolfgang/omarchy-audio-all-inputs.git --enable
```

Because the manifest sets `omarchy.clonedFrom` to `"omarchy.audio"`, enabling it
replaces the built-in audio widget in place on the bar and continues answering
all `omarchy.audio` IPC calls and keybindings. Disabling or removing it restores
the stock `omarchy.audio` panel automatically.

## Settings

Both options can be configured in Bar Settings or via `omarchy bar set`:

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `showUnavailableInputs` | boolean | `true` | Keep all PipeWire audio inputs listed even when their jack reports unplugged. |
| `showUnavailableOutputs` | boolean | `false` | Keep all PipeWire audio outputs listed even when their jack reports unplugged. |

Examples:

```bash
omarchy bar set io.github.mattwolfgang.audio-all-inputs showUnavailableInputs true
omarchy bar set io.github.mattwolfgang.audio-all-inputs showUnavailableOutputs true
```

## Notes

- **USB-C dongles with hardware jack switches:** Some USB-C headphone/mic
  adapters physically disconnect from the USB bus when nothing is plugged into
  their 3.5mm port. While un-enumerated on USB, no software panel can list them;
  leaving a splitter or plug connected keeps them enumerated.
- **Virtual/untyped sources:** `omarchy-audio-sink-availability sources` is
  still queried so untyped virtual sources (such as EasyEffects) continue to be
  discovered normally.
- **Dependencies:** `python3` (standard library only), `pactl`, and `amixer`
  (all included with Omarchy).

## Development & Tests

```bash
node test.js
python3 -m unittest test_audio_input_ctl.py
omarchy plugin validate .
omarchy agent look plugin .
```

## Remove

```bash
omarchy plugin remove io.github.mattwolfgang.audio-all-inputs
```

## License

[MIT](LICENSE)
