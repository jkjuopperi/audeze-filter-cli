# audeze-filter-cli

CLI replacement for AudezeHub — read and write settings on the Audeze Filter USB conference speaker.

## Why

AudezeHub can be unreliable on macOS — it may fail to communicate with the device, which can cause unwanted side effects like phantom media key events (Apple Music launching itself) or preventing sleep.

This CLI talks directly to the device's vendor HID interface, so you don't need AudezeHub at all. The device works perfectly as a USB audio device on its own — speaker, microphone, and hardware buttons all function normally. You only need software to change settings like noise reduction, beam forming, and microphone distance.

## Quick Start

### Prerequisites

- Python 3.8+
- `hidapi` system library

```bash
# macOS
brew install hidapi

# Debian/Ubuntu
sudo apt install libhidapi-dev
```

### Install

```bash
pip install git+https://github.com/jkjuopperi/audeze-filter-cli.git
```

Or clone and install locally:

```bash
git clone https://github.com/jkjuopperi/audeze-filter-cli.git
cd audeze-filter-cli
pip install .
```

### First Command

```bash
audeze-filter status
```

```
Audeze Filter (0x3329:0x4007)

  noise-reduction  3 (high)
  beam-forming     2 (medium)
  mic-mute         off
  amp-gain         0
  power            on
  zoom-mode        off
  mic-gain         21
  auto-power-off   0
  voice-prompt     100 (100%)

  battery          4134 mV
  dsp-firmware     2022-09-30 (build 12)
  bt-firmware      039 2024/04/10
```

## Usage

```bash
# Show all settings and device info
audeze-filter status

# Read a single setting
audeze-filter get noise-reduction

# Change a setting (shows before -> after)
audeze-filter set noise-reduction high
audeze-filter set beam-forming narrow
audeze-filter set voice-prompt 75%
audeze-filter set mic-mute on

# Show firmware versions and battery
audeze-filter info

# List all settings and valid values
audeze-filter list
```

### Example: Setting Noise Reduction

```
$ audeze-filter set noise-reduction high
noise-reduction: 1 (low) -> 3 (high)
```

## Available Settings

| CLI Name | AudezeHub Label | Type | Values |
|----------|----------------|------|--------|
| `noise-reduction` | AI Noise Suppression | enum | `off`, `low`, `medium`, `high` |
| `beam-forming` | Beam Forming | enum | `off`, `wide`, `medium`, `narrow` |
| `mic-mute` | Mic Mute | bool | `on` / `off` |
| `amp-gain` | Speaker Boost | uint8 | `0`-`18` (dB) |
| `power` | Power | bool | `on` / `off` |
| `zoom-mode` | Zoom Mode | bool | `on` / `off` |
| `mic-gain` | Microphone Distance | uint8 | `18`-`28` (see [PROTOCOL.md](PROTOCOL.md#microphone-distance) for distance mapping) |
| `auto-power-off` | Auto Shutdown | uint8 | `0`=never, `30`=30min, `60`=1hr, `120`=2hr, `240`=4hr |
| `voice-prompt` | Voice Prompts | enum | `100%`, `75%`, `50%`, `25%`, `muted` |

## Device Info

| Property | Value |
|----------|-------|
| Vendor ID | `0x3329` (Qualcomm) |
| Product ID | `0x4007` |
| USB Speed | Full Speed (12 Mbps) |
| Interfaces | 5 (Consumer Control HID, Vendor HID, Audio Control, Mic In, Speaker Out) |

The vendor HID interface (Usage Page `0xFF00`) is used for settings. The audio interfaces work independently — no software needed for basic speaker/mic functionality.

## Known Quirks

- **Bluetooth pairing on boot** — the device always enters BT pairing mode on power-on. Double-click the power button to exit pairing and make USB audio appear. There is no protocol control for this; it's hardcoded in the Qualcomm firmware.
- **Sleep prevention from coreaudiod** — even without AudezeHub, `coreaudiod` holds a `PreventUserIdleSystemSleep` power assertion while audio streams are active. This is normal macOS behavior for any USB audio device.

## Troubleshooting

### Device not found

```
Error: Audeze Filter not found. Is it connected?
```

- Check USB connection. The device is USB 2.0 Full Speed — it works with any USB port or hub.
- If you just plugged it in, double-click the power button to exit BT pairing mode.

### Permission denied

On Linux, you may need a udev rule to access the HID device without root:

```bash
# /etc/udev/rules.d/99-audeze-filter.rules
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="3329", ATTRS{idProduct}=="4007", MODE="0666"
```

Then reload: `sudo udevadm control --reload-rules && sudo udevadm trigger`

### AudezeHub conflict

If AudezeHub is running, it may interfere with this CLI's access to the vendor HID interface. Close AudezeHub before using this tool. You can also remove it from Login Items (System Settings -> General -> Login Items) if you prefer to use this CLI exclusively.

## Protocol Documentation

- [PROTOCOL.md](PROTOCOL.md) — complete protocol reference (packet format, command table, value conversions). Everything you need to implement a client in any language.
- [REVERSE_ENGINEERING.md](REVERSE_ENGINEERING.md) — how the protocol was extracted from the AudezeHub binary. Applicable methodology for reverse-engineering other HID device software.

## License

MIT
