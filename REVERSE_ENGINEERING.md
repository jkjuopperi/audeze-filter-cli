# Reverse Engineering the Audeze Filter Protocol

How we extracted the vendor HID protocol from the AudezeHub v1.0 binary. The methodology here is generalizable to other Qualcomm-based HID devices and vendor software.

## Target

- **Binary**: `/Applications/AudezeHub.app/Contents/MacOS/AudezeHub` (Mach-O x86_64)
- **Goal**: Extract the command bytes, packet format, and value conversion logic for the vendor HID interface
- **Tools**: `nm`, `otool`, `strings` (all ship with Xcode Command Line Tools)

## Approach

The general strategy for reverse-engineering vendor HID software:

1. Find the device communication classes (transport/client layer)
2. Extract command bytes from read/write methods
3. Locate the static buffer to recover the packet header
4. Decode value conversion logic (enums, formulas)
5. Map UI labels to protocol values via the mediator/controller layer
6. Verify everything against the live device

## Step 1: Find the HID Classes

```bash
nm -C /Applications/AudezeHub.app/Contents/MacOS/AudezeHub | grep -i "Filter"
```

Key classes discovered:

| Class | Role |
|-------|------|
| `Devices::FilterTransport` | Low-level read/write commands. One method per setting. |
| `Platform::FilterHidApiClient` | hidapi wrapper — `write(buf, len)`, `read(buf, len)`, `readString()` |
| `DeviceModels::FilterDeviceModel` | Settings model with get/set for each property |
| `UIMediators::UIFilterSettingsMediator` | Converts between UI values (distance in meters, percentages) and protocol values |

The architecture is typical: **UI ↔ Mediator ↔ Model ↔ Transport ↔ HID Client**. We work from the bottom up.

## Step 2: Extract Command Bytes

Each `FilterTransport` method (e.g., `readNoiseReduction`, `writeMicGain`) writes a command byte into a static buffer before calling `FilterHidApiClient::write`.

```bash
# Disassemble a specific method
otool -xVt /Applications/AudezeHub.app/Contents/MacOS/AudezeHub \
  | sed -n '/^__ZN.*FilterTransport.*readBatteryVoltage/,/^__Z/p' | head -30
```

**Pattern to look for**: `movw $0xffXX` writes two bytes — the command byte and `0xFF` (read marker) — into bytes 4-5 of the static buffer.

Example from `readBatteryVoltage`:

```asm
movw    $0xff39, 0xb7957(%rip)    # CMD=0x39, VALUE=0xFF (read request)
leaq    0xb794c(%rip), %rsi       # pointer to static buffer
movl    $0x6, %edx                # length = 6 bytes
callq   FilterHidApiClient::write
```

For write methods, the pattern is similar but the value byte comes from a register:

```asm
movb    %sil, 0xb7958(%rip)      # VALUE = argument (e.g., noise reduction level)
movb    $0x25, 0xb7957(%rip)     # CMD = 0x25 (noise reduction)
```

By disassembling each `FilterTransport` method, we recovered all command bytes:

| Method | CMD |
|--------|-----|
| `readNoiseReduction` / `writeNoiseReduction` | `0x25` |
| `readBeamForming` / `writeBeamForming` | `0x26` |
| `readMicMute` / `writeMicMute` | `0x27` |
| `readAmpGain` / `writeAmpGain` | `0x28` |
| `readBtFwVersion` | `0x29` |
| `readPower` / `writePower` | `0x32` |
| `readZoomMode` / `writeZoomMode` | `0x33` |
| `readMicGain` / `writeMicGain` | `0x34` |
| `readAutoShutdown` / `writeAutoShutdown` | `0x36` |
| `readBatteryVoltage` | `0x39` |
| `readButtonsStatus` | `0x3A` |
| `readDspFwVersion` | `0x3B` |
| `readVoicePromptLevel` / `writeVoicePromptLevel` | `0x3D` |

## Step 3: Find the Static Buffer (Protocol Header)

Every method uses a `leaq` to load the same static buffer address. The buffer lives in the `__DATA` segment.

Compute the absolute VM address from the RIP-relative offset:

```
VM address = instruction_address + instruction_length + rip_offset
```

Then read it:

```bash
otool -s __DATA __data /Applications/AudezeHub.app/Contents/MacOS/AudezeHub \
  | grep -A 5 "0x1000d7e3"
```

Found at VM `0x1000D7E38`:

```
07 07 f0 02 XX XX
```

Bytes 0-3 are the fixed header `[0x07, 0x07, 0xF0, 0x02]`. Byte 4 is the command and byte 5 is the value, written by each method before the `write` call.

## Step 4: Decode Enum Conversions

Noise Reduction and Beam Forming don't use identity mapping — the UI enum values differ from the wire values.

```bash
otool -xVt /Applications/AudezeHub.app/Contents/MacOS/AudezeHub \
  | sed -n '/FilterTransport.*writeNoiseReduction/,/^__Z/p'
```

The conversion uses a **magic constant shifted by (enum * 8)**:

```asm
leal    (,%rsi,8), %ecx       # ecx = enum * 8
movl    $0x2010003, %eax      # magic constant
shrq    %cl, %rax             # shift right by (enum * 8)
movzbl  %al, %esi             # take lowest byte = raw value
```

Decoding the magic constant:

```python
magic = 0x2010003
for i in range(4):
    print(f"enum {i} -> raw {(magic >> (i*8)) & 0xFF}")
# enum 0 -> raw 3
# enum 1 -> raw 0
# enum 2 -> raw 1
# enum 3 -> raw 2
```

This pattern — packing an enum mapping into a single integer and extracting bytes by shifting — appears in several Qualcomm device firmwares. It's compact but not obvious.

Voice Prompt Level uses a similar technique with magic constant `0x0810183B`:

```python
magic = 0x0810183B
for i in range(5):
    print(f"level {i} -> raw {(magic >> (i*8)) & 0xFF}")
# level 0 (0%)   -> raw 59
# level 1 (25%)  -> raw 24
# level 2 (50%)  -> raw 16
# level 3 (75%)  -> raw 8
# level 4 (100%) -> raw 0
```

## Step 5: Find UI Conversion Formulas

The `UIFilterSettingsMediator` class converts between human-friendly UI values and protocol values. This is where we find formulas like the microphone distance conversion.

```bash
nm -C /Applications/AudezeHub.app/Contents/MacOS/AudezeHub \
  | grep UIFilterSettingsMediator | grep -E "set|get"
```

Disassembling `setMicDistance(double)`:

```bash
otool -xVt /Applications/AudezeHub.app/Contents/MacOS/AudezeHub \
  | sed -n '/UIFilterSettingsMediator.*setMicDistance/,/^__Z/p'
```

```asm
addsd   %xmm0, %xmm0         # distance * 2
cvttsd2si %xmm0, %eax        # truncate to int
addb    $0x11, %al            # + 17
# ... calls setMicGain(uint8_t)
```

So: `mic_gain = int(distance_m * 2) + 17`. A distance of 2.0 m → `int(4.0) + 17` = 21.

## Step 6: Find Enum Value Names

The strings table contains the UI display names:

```bash
strings /Applications/AudezeHub.app/Contents/MacOS/AudezeHub | grep -iE "percent|minute|hour|never"
```

Found:

- Voice prompt levels: `Percents_0`, `Percents_25`, `Percents_50`, `Percents_75`, `Percents_100`
- Auto power off: `Never`, `Minutes_30`, `Hours_1`, `Hours_2`, `Hours_4`
- Noise reduction: strings in the mediator referencing "Off", "Low", "Medium", "High"
- Beam forming: "Off", "Wide", "Medium", "Narrow"

## Step 7: Verify Against Live Device

The final step is to confirm everything works on real hardware.

```python
import hid

devices = hid.enumerate(0x3329, 0x4007)
# IMPORTANT: open by usage_page, not just VID/PID
dev = hid.Device(path=[d for d in devices if d['usage_page'] == 0xFF00][0]['path'])

HEADER = bytes([0x07, 0x07, 0xF0, 0x02])

# Read noise reduction
dev.write(HEADER + bytes([0x25, 0xFF]))
response = dev.read(16, timeout=500)
print(f"Report ID: {response[0]}, raw value: {response[1]}")
```

**Key lesson learned**: Don't open by VID/PID — `hid.Device(vid=0x3329, pid=0x4007)` opens Interface 0 (Consumer Control), not the vendor interface. You must enumerate, filter by `usage_page == 0xFF00`, and open by path.

## Generalizable Patterns

This approach works for any vendor HID device software:

1. **Find the transport layer** — `nm -C binary | grep -iE "transport|hid|device"`. Look for classes that wrap hidapi or IOHIDManager calls.

2. **Extract command bytes from disassembly** — look for `mov` instructions writing immediate values into a buffer before a `write` call. The pattern `movw $0xffXX` (two bytes at once) is common for read commands.

3. **Recover the packet header** — find the static buffer used across all commands. Compute its VM address from RIP-relative addressing and read the `__DATA` segment.

4. **Watch for magic constant enum packing** — if you see a `movl $0xNNNNNNNN` followed by a variable shift and `movzbl`, it's likely a packed enum-to-byte mapping. Extract each byte at 8-bit offsets.

5. **Check the mediator/controller layer** — the transport operates in raw protocol values. The layer above converts human-friendly values (distances, percentages, named levels) to/from raw bytes. This is where the formulas live.

6. **Extract string constants** — `strings binary | grep -i keyword` finds UI labels, enum names, URLs, and API endpoints.

7. **Verify live before documenting** — disassembly can mislead (dead code, multiple code paths, optimized-away branches). Always confirm with the real device.

## Tools Summary

| Tool | Purpose |
|------|---------|
| `nm -C` | List symbols (demangled C++ names) — find classes and methods |
| `otool -xVt` | Disassemble with hex dump — read the actual instructions |
| `otool -s __DATA __data` | Dump data segment — read static buffers and constants |
| `strings` | Extract printable strings — find UI labels, enum names, URLs |
| `sed -n '/pattern1/,/pattern2/p'` | Extract a single function from disassembly output |
