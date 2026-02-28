#!/usr/bin/env python3
"""CLI tool for Audeze Filter USB conference speaker settings.

Communicates with the device via vendor-specific HID interface (Usage Page 0xFF00),
using a protocol reverse-engineered from AudezeHub v1.0.

Requires: pip install hid
"""

__version__ = "0.1.0"

import argparse
import struct
import sys
import time

try:
    import hid
except ImportError:
    print("Error: 'hid' package not installed. Run: pip install hid", file=sys.stderr)
    sys.exit(1)

VENDOR_ID = 0x3329   # Qualcomm
PRODUCT_ID = 0x4007  # Audeze Filter
USAGE_PAGE = 0xFF00  # Vendor-specific HID interface

# Protocol constants
HEADER = bytes([0x07, 0x07, 0xF0, 0x02])
READ_MARKER = 0xFF
RESPONSE_REPORT_ID = 8
READ_TIMEOUT_MS = 500

# Enum raw <-> logical conversion (shared by NoiseReduction and BeamForming)
# Magic constant 0x2010003 shifted by (enum * 8):
#   enum 0 -> raw 3, enum 1 -> raw 0, enum 2 -> raw 1, enum 3 -> raw 2
_ENUM_TO_RAW = {0: 3, 1: 0, 2: 1, 3: 2}
_RAW_TO_ENUM = {v: k for k, v in _ENUM_TO_RAW.items()}

NOISE_REDUCTION_NAMES = {0: "off", 1: "low", 2: "medium", 3: "high"}
BEAM_FORMING_NAMES = {0: "off", 1: "wide", 2: "medium", 3: "narrow"}
VOICE_PROMPT_NAMES = {100: "100%", 75: "75%", 50: "50%", 25: "25%", 0: "muted"}

# Voice prompt: raw byte is dampening (0=loudest, 59=muted)
_VP_ENUM_TO_RAW = {100: 0, 75: 8, 50: 16, 25: 24, 0: 59}
_VP_RAW_TO_ENUM = {0: 100, 8: 75, 16: 50, 24: 25, 59: 0}


class Setting:
    """Descriptor for a device setting."""

    def __init__(self, cmd, name, typ, description, names=None, enum_to_raw=None, raw_to_enum=None):
        self.cmd = cmd
        self.name = name
        self.typ = typ  # "bool", "enum", "uint8"
        self.description = description
        self.names = names  # {enum_val: display_name} for enums
        self.enum_to_raw = enum_to_raw or _ENUM_TO_RAW
        self.raw_to_enum = raw_to_enum or _RAW_TO_ENUM

    def to_raw(self, value):
        if self.typ == "enum":
            if value not in self.enum_to_raw:
                raise ValueError(f"Invalid enum value {value}")
            return self.enum_to_raw[value]
        if self.typ == "bool":
            if value not in (0, 1):
                raise ValueError(f"Bool value must be 0 or 1, got {value}")
            return value
        # uint8
        if not 0 <= value <= 255:
            raise ValueError(f"Value must be 0-255, got {value}")
        return value

    def from_raw(self, raw):
        if self.typ == "enum":
            return self.raw_to_enum.get(raw, raw)
        return raw

    def format_value(self, logical):
        if self.typ == "bool":
            return "on" if logical else "off"
        if self.typ == "enum" and self.names:
            name = self.names.get(logical, f"unknown({logical})")
            return f"{logical} ({name})"
        return str(logical)

    def parse_input(self, text):
        """Parse user input string to a logical value."""
        text = text.strip().lower()
        if self.typ == "bool":
            if text in ("1", "on", "true", "yes"):
                return 1
            if text in ("0", "off", "false", "no"):
                return 0
            raise ValueError(f"Expected on/off or 0/1, got '{text}'")
        if self.typ == "enum" and self.names:
            # Strip trailing % for voice prompt
            cleaned = text.rstrip("%")
            # Try by name first
            for val, name in self.names.items():
                if text == name or cleaned == name.rstrip("%"):
                    return val
            # Then by number
            try:
                val = int(cleaned)
                if val in self.names:
                    return val
            except ValueError:
                pass
            valid = ", ".join(f"{v}={n}" for v, n in self.names.items())
            raise ValueError(f"Expected one of: {valid}")
        # uint8
        try:
            return int(text)
        except ValueError:
            raise ValueError(f"Expected integer, got '{text}'")


# All known settings (read-write)
SETTINGS = {
    "noise-reduction": Setting(0x25, "noise-reduction", "enum",
                               "Noise suppression level",
                               names=NOISE_REDUCTION_NAMES),
    "beam-forming": Setting(0x26, "beam-forming", "enum",
                            "Beam forming mode",
                            names=BEAM_FORMING_NAMES),
    "mic-mute": Setting(0x27, "mic-mute", "bool",
                        "Microphone mute"),
    "amp-gain": Setting(0x28, "amp-gain", "uint8",
                        "Amplifier gain"),
    "power": Setting(0x32, "power", "bool",
                     "Filter powered on"),
    "zoom-mode": Setting(0x33, "zoom-mode", "bool",
                         "Zoom mode (optimized for video calls)"),
    "mic-gain": Setting(0x34, "mic-gain", "uint8",
                        "Microphone gain"),
    "auto-power-off": Setting(0x36, "auto-power-off", "uint8",
                              "Auto power off timeout"),
    "voice-prompt": Setting(0x3D, "voice-prompt", "enum",
                            "Voice prompt volume",
                            names=VOICE_PROMPT_NAMES,
                            enum_to_raw=_VP_ENUM_TO_RAW,
                            raw_to_enum=_VP_RAW_TO_ENUM),
}

# Read-only info commands
INFO_CMDS = {
    "battery": 0x39,
    "bt-fw": 0x29,
    "dsp-fw": 0x3B,
    "buttons": 0x3A,
}


def open_device():
    """Open the vendor-specific HID interface of the Audeze Filter."""
    devices = hid.enumerate(VENDOR_ID, PRODUCT_ID)
    if not devices:
        print("Error: Audeze Filter not found. Is it connected?", file=sys.stderr)
        sys.exit(1)

    vendor_devs = [d for d in devices if d["usage_page"] == USAGE_PAGE]
    if not vendor_devs:
        print("Error: Found device but no vendor-specific HID interface.", file=sys.stderr)
        sys.exit(1)

    return hid.Device(path=vendor_devs[0]["path"])


def read_raw(dev, cmd, size=16):
    """Send a read command and return raw response bytes."""
    dev.write(HEADER + bytes([cmd, READ_MARKER]))
    return dev.read(size, timeout=READ_TIMEOUT_MS)


def read_setting(dev, setting):
    """Read a setting from the device. Returns the raw response byte."""
    response = read_raw(dev, setting.cmd)
    if not response or response[0] != RESPONSE_REPORT_ID:
        return None
    return response[1]


def read_string(dev, cmd):
    """Read a string response (used for BT firmware version)."""
    dev.write(HEADER + bytes([cmd, READ_MARKER]))
    response = dev.read(32, timeout=READ_TIMEOUT_MS)
    if not response or response[0] != RESPONSE_REPORT_ID:
        return None
    raw = bytes(response[1:])
    end = raw.find(0)
    if end >= 0:
        raw = raw[:end]
    return raw.decode("ascii", errors="replace")


def read_dsp_firmware(dev):
    """Read DSP firmware version (4 BCD bytes: YY MM DD build)."""
    response = read_raw(dev, INFO_CMDS["dsp-fw"])
    if not response or response[0] != RESPONSE_REPORT_ID:
        return None
    if len(response) < 5:
        return None
    # BCD decode: 0x22 -> 22, 0x30 -> 30, etc.
    yy = ((response[1] >> 4) * 10) + (response[1] & 0xF)
    mm = ((response[2] >> 4) * 10) + (response[2] & 0xF)
    dd = ((response[3] >> 4) * 10) + (response[3] & 0xF)
    build = ((response[4] >> 4) * 10) + (response[4] & 0xF)
    return f"20{yy:02d}-{mm:02d}-{dd:02d} (build {build})"


def read_battery_voltage(dev):
    """Read battery voltage. Returns millivolts as int."""
    response = read_raw(dev, INFO_CMDS["battery"])
    if not response or response[0] != RESPONSE_REPORT_ID:
        return None
    # 16-bit big-endian from bytes 1-2 (from disasm: shll $0x10 + bswap)
    if len(response) < 3:
        return None
    return (response[1] << 8) | response[2]


def read_buttons_status(dev):
    """Read physical button status. Returns (noise_reduction, beam_forming)."""
    response = read_raw(dev, INFO_CMDS["buttons"])
    if not response or response[0] != RESPONSE_REPORT_ID:
        return None
    # From disasm: byte[1] upper nibble (>>4 & 0x7) = NR raw, lower nibble (& 0xf) = BF raw
    raw = response[1]
    nr_raw = (raw >> 4) & 0x7
    bf_raw = raw & 0xF
    nr = _RAW_TO_ENUM.get(nr_raw, nr_raw)
    bf = _RAW_TO_ENUM.get(bf_raw, bf_raw)
    return nr, bf


def drain_input(dev, timeout_ms=50):
    """Drain any pending HID input reports."""
    while dev.read(16, timeout=timeout_ms):
        pass


def write_setting(dev, setting, logical_value):
    """Write a setting and verify with read-back. Returns (success, readback_value)."""
    raw = setting.to_raw(logical_value)

    # Drain stale data before writing
    drain_input(dev)

    dev.write(HEADER + bytes([setting.cmd, raw]))

    # Read ack (most settings send [8, 60, ...], some like voice-prompt don't)
    ack = dev.read(16, timeout=READ_TIMEOUT_MS)

    # Let the device settle before readback (voice prompt plays audio, needs more time)
    time.sleep(0.5 if setting.cmd == 0x3D else 0.15)

    raw_readback = read_setting(dev, setting)
    if raw_readback is None:
        return False, None

    readback = setting.from_raw(raw_readback)
    return readback == logical_value, readback


def cmd_status(args):
    """Read and display all settings."""
    dev = open_device()
    print(f"Audeze Filter ({VENDOR_ID:#06x}:{PRODUCT_ID:#06x})\n")

    # Settings
    max_name = max(len(s.name) for s in SETTINGS.values())
    for setting in SETTINGS.values():
        raw = read_setting(dev, setting)
        if raw is None:
            print(f"  {setting.name:<{max_name}}  (no response)")
            continue
        logical = setting.from_raw(raw)
        formatted = setting.format_value(logical)
        print(f"  {setting.name:<{max_name}}  {formatted}")

    # Device info
    print()
    battery = read_battery_voltage(dev)
    if battery is not None:
        print(f"  {'battery':<{max_name}}  {battery} mV")

    dsp_fw = read_dsp_firmware(dev)
    if dsp_fw:
        print(f"  {'dsp-firmware':<{max_name}}  {dsp_fw}")

    bt_fw = read_string(dev, INFO_CMDS["bt-fw"])
    if bt_fw:
        print(f"  {'bt-firmware':<{max_name}}  {bt_fw}")

    dev.close()


def cmd_get(args):
    """Read a single setting."""
    setting = SETTINGS.get(args.setting)
    if not setting:
        print(f"Unknown setting '{args.setting}'", file=sys.stderr)
        print(f"Available: {', '.join(SETTINGS.keys())}", file=sys.stderr)
        sys.exit(1)

    dev = open_device()
    raw = read_setting(dev, setting)
    dev.close()

    if raw is None:
        print("No response from device", file=sys.stderr)
        sys.exit(1)

    logical = setting.from_raw(raw)
    print(setting.format_value(logical))


def cmd_set(args):
    """Write a setting."""
    setting = SETTINGS.get(args.setting)
    if not setting:
        print(f"Unknown setting '{args.setting}'", file=sys.stderr)
        print(f"Available: {', '.join(SETTINGS.keys())}", file=sys.stderr)
        sys.exit(1)

    logical_value = setting.parse_input(args.value)
    dev = open_device()

    # Read current value first
    raw_current = read_setting(dev, setting)
    if raw_current is not None:
        current = setting.from_raw(raw_current)
        print(f"{setting.name}: {setting.format_value(current)} -> ", end="")

    success, readback = write_setting(dev, setting, logical_value)
    dev.close()

    if success:
        print(setting.format_value(readback))
    elif readback is not None:
        print(f"{setting.format_value(readback)} (expected {setting.format_value(logical_value)}, verify manually)")
    else:
        print("(no response)")
        sys.exit(1)


def cmd_info(args):
    """Show device info (firmware versions, battery)."""
    dev = open_device()

    battery = read_battery_voltage(dev)
    if battery is not None:
        print(f"  battery        {battery} mV")
    else:
        print(f"  battery        (no response)")

    dsp_fw = read_dsp_firmware(dev)
    print(f"  dsp-firmware   {dsp_fw or '(no response)'}")

    bt_fw = read_string(dev, INFO_CMDS["bt-fw"])
    print(f"  bt-firmware    {bt_fw or '(no response)'}")

    dev.close()


def cmd_list(args):
    """List available settings."""
    print("Read/write settings:")
    for setting in SETTINGS.values():
        if setting.typ == "enum" and setting.names:
            values = ", ".join(f"{v}={n}" for v, n in setting.names.items())
            print(f"  {setting.name:<18} {setting.description} [{values}]")
        elif setting.typ == "bool":
            print(f"  {setting.name:<18} {setting.description} [on/off]")
        else:
            print(f"  {setting.name:<18} {setting.description} [0-255]")
    print("\nRead-only (shown in 'status' and 'info'):")
    print(f"  {'battery':<18} Battery voltage (mV)")
    print(f"  {'dsp-firmware':<18} DSP firmware version")
    print(f"  {'bt-firmware':<18} Bluetooth firmware version")


def main():
    parser = argparse.ArgumentParser(
        description="Manage Audeze Filter USB conference speaker settings.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Examples:\n"
               "  %(prog)s status              Show all settings + device info\n"
               "  %(prog)s get mic-mute         Read mic mute state\n"
               "  %(prog)s set mic-mute on      Mute the microphone\n"
               "  %(prog)s set noise-reduction high\n"
               "  %(prog)s set beam-forming narrow\n"
               "  %(prog)s info                 Show firmware versions + battery\n"
               "  %(prog)s list                 Show available settings\n",
    )

    sub = parser.add_subparsers(dest="command")

    sub.add_parser("status", help="Show all current settings and device info")
    sub.add_parser("info", help="Show firmware versions and battery voltage")
    sub.add_parser("list", help="List available settings and valid values")

    p_get = sub.add_parser("get", help="Read a setting")
    p_get.add_argument("setting", help="Setting name (see 'list')")

    p_set = sub.add_parser("set", help="Write a setting")
    p_set.add_argument("setting", help="Setting name (see 'list')")
    p_set.add_argument("value", help="Value to set")

    args = parser.parse_args()

    if args.command is None:
        args.command = "status"

    {"status": cmd_status, "get": cmd_get, "set": cmd_set,
     "info": cmd_info, "list": cmd_list}[args.command](args)


if __name__ == "__main__":
    main()
