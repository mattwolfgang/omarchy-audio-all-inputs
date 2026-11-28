# Audio (All Inputs) for Omarchy

A drop-in replacement for the built-in [Omarchy](https://omarchy.org) audio panel
(`omarchy.audio`) that keeps all PipeWire audio inputs visible in the panel even
when ALSA/PipeWire jack detection reports a port as unplugged (`not available`).

Useful when you keep a headphone/microphone splitter, inline adapter, or
multi-jack interface connected and want every input selectable in the panel
regardless of whether a microphone is currently detected on the jack.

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

- **Combo 3.5mm jacks and splitters:** Showing an unplugged input in the panel
  lets you select it, but some combo-jack codecs (such as Realtek SoundWire
  `rt711-sdca`) keep mic bias off until the codec is in headset mode. If a
  splitter-attached microphone is silent after selecting it, switch the codec's
  jack mode from `Auto` to `Headset` (for example,
  `amixer -c 0 cset name='rt711 GE49 Selected Mode' 'Headset'`).
- **Virtual/untyped sources:** `omarchy-audio-sink-availability sources` is
  still queried so untyped virtual sources (such as EasyEffects) continue to be
  discovered normally.

## Development & Tests

```bash
node test.js
omarchy plugin validate .
omarchy agent look plugin .
```

## Remove

```bash
omarchy plugin remove io.github.mattwolfgang.audio-all-inputs
```

## License

[MIT](LICENSE)
