# Audeze Filter USB — Vendor HID Protocol

Complete protocol reference for the Audeze Filter USB conference speaker. Everything needed to implement a client in any language.

Reverse-engineered from the AudezeHub v1.0 Mach-O binary and verified against live hardware.

## Device Identity

| Property | Value |
|----------|-------|
| Vendor ID | `0x3329` (Qualcomm) |
| Product ID | `0x4007` |
| USB Speed | Full Speed (12 Mbps, USB 2.0) |

## Composite USB Interfaces

The device exposes 5 USB interfaces:

| Interface | Class | Function |
|-----------|-------|----------|
| 0 | HID | Consumer Control (media keys, volume) + Telephony |
| 1 | HID | **Vendor Specific** (Usage Page `0xFF00`) — settings and firmware |
| 2 | Audio | Audio Control |
| 3 | Audio | Audio Streaming Input (microphone, 16 kHz mono) |
| 4 | Audio | Audio Streaming Output (speaker, 48 kHz stereo) |

## Vendor HID Interface

Interface 1 uses Usage Page `0xFF00` with two HID collections. **Collection 2 is the active one** — Collection 1 exists in the report descriptor but is not used for settings.

### Collection 2 (Usage 0x03) — Active

| Report ID | Direction | Size | Purpose |
|-----------|-----------|------|---------|
| 7 | Output (host→device) | 10 bytes | Commands (write settings, read requests) |
| 8 | Input (device→host) | 15 bytes | Responses (setting values, acknowledgments) |
| 9 | Input (device→host) | 11 bytes | Unknown |

### Collection 1 (Usage 0x01) — Unused

| Report ID | Direction | Size | Purpose |
|-----------|-----------|------|---------|
| 1 | Output | 62 bytes | Not used (mirror of Collection 2 commands) |
| 5 | Output | 254 bytes | Firmware flash data |
| 2 | Input | 16 bytes | Not used |
| 6 | Input | 15 bytes | Notifications |
| 3 | Feature | 62 bytes | Unknown |
| 4 | Feature | 62 bytes | Unknown |

## Packet Format

All commands use Report ID 7 with a fixed header:

```
[0x07, 0x07, 0xF0, 0x02, CMD, VALUE]
```

| Byte | Content |
|------|---------|
| 0 | Report ID `0x07` |
| 1-3 | Fixed header: `0x07 0xF0 0x02` |
| 4 | Command byte |
| 5 | Value for writes, `0xFF` for reads |

### Reading a Setting

Send `[0x07, 0x07, 0xF0, 0x02, CMD, 0xFF]`. Response arrives on Report ID 8:

```
Response[0] = 0x08  (Report ID)
Response[1] = value (single byte for most settings)
```

### Writing a Setting

Send `[0x07, 0x07, 0xF0, 0x02, CMD, VALUE]`. Most settings return an acknowledgment `[0x08, 0x3C, ...]`. The voice-prompt setting (CMD `0x3D`) sends **no acknowledgment**.

Always read back after writing to verify. Use a 150ms delay between write and readback (500ms for voice-prompt, which plays an audio cue).

## Command Reference

### Read/Write Settings

| CMD | CLI Name | AudezeHub Label | Type | Values |
|-----|----------|-----------------|------|--------|
| `0x25` | noise-reduction | AI Noise Suppression | enum | 0=off, 1=low, 2=medium, 3=high |
| `0x26` | beam-forming | Beam Forming | enum | 0=off, 1=wide, 2=medium, 3=narrow |
| `0x27` | mic-mute | Mic Mute | bool | 0=unmuted, 1=muted |
| `0x28` | amp-gain | Speaker Boost | uint8 | 0-18 dB (direct value) |
| `0x32` | power | Power | bool | 0=off, 1=on |
| `0x33` | zoom-mode | Zoom Mode | bool | 0=off, 1=on |
| `0x34` | mic-gain | Microphone Distance | uint8 | See [Microphone Distance](#microphone-distance) |
| `0x36` | auto-power-off | Auto Shutdown | uint8 | 0=never, 30=30min, 60=1hr, 120=2hr, 240=4hr |
| `0x3D` | voice-prompt | Voice Prompts | dampening | See [Voice Prompt Level](#voice-prompt-level) |

### Read-Only Info

| CMD | Info | Response Format |
|-----|------|-----------------|
| `0x29` | BT Firmware Version | ASCII string, null-terminated (e.g. `"039 2024/04/10"`) |
| `0x39` | Battery Voltage | 16-bit big-endian millivolts in bytes 1-2 |
| `0x3A` | Button Status | Packed byte: upper nibble `(>>4 & 0x7)` = NR raw, lower `(& 0xF)` = BF raw |
| `0x3B` | DSP Firmware Version | 4 BCD bytes: YY MM DD build |

## Value Conversions

### Noise Reduction

Enum-to-raw conversion uses a magic constant `0x2010003` shifted by `(enum * 8)`:

| Enum (logical) | Raw (wire) | Level |
|----------------|------------|-------|
| 0 | 3 | off |
| 1 | 0 | low |
| 2 | 1 | medium |
| 3 | 2 | high |

### Beam Forming

Same conversion logic as Noise Reduction:

| Enum (logical) | Raw (wire) | Mode |
|----------------|------------|------|
| 0 | 3 | off |
| 1 | 0 | wide |
| 2 | 1 | medium |
| 3 | 2 | narrow |

### Microphone Distance

The AudezeHub UI shows distance in meters. The wire value is computed as:

```
mic_gain = int(distance_m * 2) + 17
```

| Distance | Raw Value |
|----------|-----------|
| 0.5 m | 18 |
| 1.0 m | 19 |
| 1.5 m | 20 |
| 2.0 m | 21 |
| 2.5 m | 22 |
| 3.0 m | 23 |
| 3.5 m | 24 |
| 4.0 m | 25 |
| 4.5 m | 26 |
| 5.0 m | 27 |
| 5.5 m | 28 |

### Voice Prompt Level

The raw byte is a **dampening value** — 0 is loudest, 59 is muted. Internally derived from magic constant `0x0810183B` with a level enum.

| UI Level | Raw (dampening) |
|----------|-----------------|
| 100% | 0 |
| 75% | 8 |
| 50% | 16 |
| 25% | 24 |
| 0% (muted) | 59 |

### Speaker Boost (amp-gain)

Direct dB passthrough. Value 0-18 maps to 0-18 dB gain. No conversion needed.

### Auto Power Off

| Value | Timeout |
|-------|---------|
| 0 | Never |
| 30 | 30 minutes |
| 60 | 1 hour |
| 120 | 2 hours |
| 240 | 4 hours |

### Battery Voltage

16-bit big-endian millivolts in response bytes 1-2:

```
voltage_mv = (response[1] << 8) | response[2]
```

Example: bytes `[0x10, 0x26]` = 4134 mV = 4.134 V.

### DSP Firmware Version

4 BCD-encoded bytes in response bytes 1-4:

```
YY = ((response[1] >> 4) * 10) + (response[1] & 0xF)
MM = ((response[2] >> 4) * 10) + (response[2] & 0xF)
DD = ((response[3] >> 4) * 10) + (response[3] & 0xF)
build = ((response[4] >> 4) * 10) + (response[4] & 0xF)
```

Example: bytes `[0x22, 0x09, 0x30, 0x12]` = 2022-09-30 build 12.

## Consumer Control Interface (Interface 0)

Interface 0 is a standard Consumer Control HID device. Relevant because it's the source of the AudezeHub-induced Pause key spam.

Report ID 1, 2 bytes. Key usages:

| Bit | Usage | Flag |
|-----|-------|------|
| 0 | Play/Pause (0xCD) | Absolute |
| 4 | Play (0xB0) | **NoPreferred** |
| 5 | Pause (0xB1) | **NoPreferred** |
| 8-9 | Volume Up/Down | |
| 10 | Mute (0xE2) | Relative |

The **NoPreferred** flag on Pause (0xB1) means the device reports a latched state rather than momentary presses. When AudezeHub's crash loop destabilizes the Qualcomm chip, it latches Pause=1, which macOS interprets as continuous Pause key events.

Report ID 2: Telephony — Phone Mute (0x2F), Hook Switch (0x20), Flash (0x21).

## Implementation Notes

1. **Open by usage_page, not just VID/PID.** `hid.Device(vid, pid)` opens Interface 0 (Consumer Control). You need Interface 1: enumerate, filter for `usage_page == 0xFF00`, then open by path.

2. **Drain pending input before writing.** The device may have buffered input reports. Read with a short timeout until empty before sending a command, or you'll read stale data instead of your response.

3. **Don't poll in tight loops.** AudezeHub's crash loop was caused by rapid open/close cycles on the vendor HID interface. Add reasonable delays between operations.

4. **Voice-prompt has no ack.** Unlike other settings, CMD `0x3D` does not return an `[0x08, 0x3C, ...]` acknowledgment. It plays an audio cue instead. Use a longer delay (500ms) before readback.

5. **Enum-to-raw is not identity.** Noise Reduction and Beam Forming use a shifted magic constant for conversion. Don't assume logical value == wire value.

## Firmware

The firmware update manifest is at:

```
https://audeze-filter.s3.amazonaws.com/AudezeFILTER-PVT-FW.xml
```

Firmware flashing uses Report ID 5 (254 bytes, Output) on Collection 1. This is not implemented in the CLI tool — the current firmware versions appear to be the latest available.

## Minimal Python Example

```python
import hid

VID, PID = 0x3329, 0x4007
HEADER = bytes([0x07, 0x07, 0xF0, 0x02])

# Open vendor-specific interface
devices = hid.enumerate(VID, PID)
path = [d for d in devices if d['usage_page'] == 0xFF00][0]['path']
dev = hid.Device(path=path)

# Read noise reduction (CMD 0x25)
dev.write(HEADER + bytes([0x25, 0xFF]))
response = dev.read(16, timeout=500)
print(f"Noise reduction raw: {response[1]}")

# Write noise reduction to "high" (enum 3 -> raw 2)
dev.write(HEADER + bytes([0x25, 0x02]))
ack = dev.read(16, timeout=500)

dev.close()
```
