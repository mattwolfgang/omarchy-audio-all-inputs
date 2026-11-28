const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const audio = require('./Model.js')

// Boolean setting parser handles native booleans, numbers, and CLI string values.
assert.equal(audio.parseBoolSetting(true, false), true)
assert.equal(audio.parseBoolSetting(false, true), false)
assert.equal(audio.parseBoolSetting('true', false), true)
assert.equal(audio.parseBoolSetting('FALSE', true), false)
assert.equal(audio.parseBoolSetting('1', false), true)
assert.equal(audio.parseBoolSetting('0', true), false)
assert.equal(audio.parseBoolSetting(undefined, true), true)
assert.equal(audio.parseBoolSetting(null, false), false)
assert.equal(audio.parseBoolSetting('unexpected', true), true)

// Port availability filtering: hidden by default, kept when includeUnavailable is true.
const mic = { name: 'alsa_input.mic' }
const headset = { name: 'alsa_input.headset' }
const usb = { name: 'alsa_input.usb' }
const jacks = {
  'alsa_input.mic': true,
  'alsa_input.headset': false,
  'alsa_input.usb': false
}

assert.deepEqual(
  audio.availableDevices([mic, headset, usb], jacks, mic),
  [mic],
  'hides unavailable inputs when includeUnavailable is omitted'
)
assert.deepEqual(
  audio.availableDevices([mic, headset, usb], jacks, mic, false),
  [mic],
  'hides unavailable inputs when includeUnavailable is false'
)
assert.deepEqual(
  audio.availableDevices([mic, headset, usb], jacks, mic, true),
  [mic, headset, usb],
  'keeps all inputs when includeUnavailable is true'
)
assert.deepEqual(
  audio.availableDevices([mic, headset], jacks, headset, false),
  [headset, mic],
  'always keeps the active device even when unavailable'
)

// Untyped virtual sources remain discoverable even when marked unavailable.
assert.equal(
  audio.isUntypedSource({ name: 'virtual_mic', isSink: false, isStream: false }, { virtual_mic: false }),
  true
)
assert.equal(
  audio.isUntypedSource({ name: 'v4l2_input.camera', isSink: false, isStream: false }, { virtual_mic: true }),
  false
)

// Markup-shaped device descriptions must never render as rich text: every Text element uses PlainText.
const panelQml = fs.readFileSync(path.join(__dirname, 'Panel.qml'), 'utf8')
const textBlocks = panelQml.match(/\bText\s*\{[\s\S]*?\n\s*\}/g) || []
assert.ok(textBlocks.length > 0, 'Panel.qml should contain Text elements')
for (const block of textBlocks) {
  assert.ok(
    /textFormat:\s*Text\.PlainText/.test(block),
    'Every Text element in Panel.qml must set textFormat: Text.PlainText:\n' + block
  )
}

console.log('All audio-all-inputs tests passed.')
