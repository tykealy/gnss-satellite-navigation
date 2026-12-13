# ZED-F9P → XIAO ESP32S3 → MRTKLIB Monitor

**New: hybrid USB + Wi-Fi firmware.** The XIAO can now stream the same F9P bytes through USB and a Wi-Fi TCP server (`:9000`), with an optional TCP → F9P return path. See **`WIFI-HYBRID-GUIDE.md`** for credentials, flashing, and MRTKLIB settings. The sections below describe the original USB-only workflow, which is still supported.

Live GNSS display with no receiver driver, no USB passthrough and no Docker device mapping:

the XIAO relays raw UBX/NMEA as a USB-CDC stream, Chrome opens the COM port, and the

containerised MRTKLIB decodes it.



```
 ZED-F9P            XIAO ESP32S3                 Windows                    Docker
┌──────────┐  UART1  ┌──────────────┐  USB-CDC  ┌───────────────┐  WebSocket  ┌──────────┐
│ TX1 ─────┼────────►│ D7  GPIO44   │           │  COM5         │             │ MRTKLIB  │
│ RX1 ◄────┼─────────│ D6  GPIO43   │◄──────────│  (Chrome/Edge)│────────────►│ Monitor  │
│ GND ─────┼─────────│ GND          │           │  localhost:8080             │          │
│ VCC ◄────┼─────────│ 3V3 / 5V     │           └───────────────┘             └──────────┘
└──────────┘         └──────────────┘
```

## 1. Wiring



| F9P signal        | Typical board label | XIAO ESP32S3 pin | GPIO   | Note                              |
| ----------------- | ------------------- | ---------------- | ------ | --------------------------------- |
| UART1 TX (output) | `TX1` / `TXD`       | **D7**           | GPIO44 | module output → MCU input         |
| UART1 RX (input)  | `RX1` / `RXD`       | **D6**           | GPIO43 | needed later for RTCM corrections |
| GND               | `GND`               | `GND`            | —      | common ground is mandatory        |
| VCC               | `VCC` / `VIN`       | `3V3` or `5V`    | —      | see power note                    |
| Antenna           | `ANT` / u.FL / SMA  | —                | —      | needs sky view; without it no fix |

Wiring rules that actually bite:



* **Cross the pair.** Module TX goes to `D7`, module RX goes to `D6`. Same-name-to-same-name is the

  single most common failure here.

* **3.3 V logic only.** F9P UART pins are not 5 V tolerant. The XIAO is 3.3 V, so direct is fine —

  do not add a 5 V USB-TTL adapter without checking its logic level switch.

* **UART1, not UART2.** The F9P has two UARTs; the default output and USB both sit on UART1.

* **Power.** A bare F9P draws \~100 mA, \~150 mA with an active antenna. The XIAO's 3V3 regulator

  handles that, but if your breakout has its own regulator, feed its `VIN` from the XIAO `5V`

  pin instead — it spreads the heat off the XIAO.

* **Do not connect&#x20;**`D6`**/**`D7`**&#x20;to anything else.** They are the UART0 console pins.

## 2. Flash



1. Arduino IDE → Boards Manager → `esp32` by Espressif (2.0.11 or newer).

2. Board: **XIAO\_ESP32S3**.

3. Tools → **USB CDC On Boot: Enabled** ← the whole design depends on this.

4. Open `esp32-f9p-bridge.ino`, upload.

5. After flashing, a new COM port appears in Windows (usually "USB 串行设备" / "USB JTAG/serial").

   Replug if it does not.

## 3. See the data



1. Container running: `docker ps --filter name=mrtklib-web-ui`.

2. Chrome or Edge → `http://localhost:8080` → **Monitor**.

3. Input type → **Browser serial** → **Start** → pick the COM port in the browser dialog.

4. Default F9P output at 38400 already carries NMEA (GGA/RMC/GSA/GSV), which Monitor decodes:

   position and quality, sky plot, SNR per satellite. That is the first milestone — no

   reconfiguration of the receiver needed.

Note: the baud field in the picker is irrelevant for a CDC port. If nothing decodes, the problem is

`GNSS_BAUD` in the sketch versus the receiver's actual UART1 rate, not the host setting.

## 4. Automatic UBX configuration for raw logging

After baud lock, the ESP32 enables `RXM-RAWX`, `RXM-SFRBX`, `NAV-PVT`, `NAV-SAT`, and `NAV-DOP` on F9P UART1. Measurements and navigation solutions run at 1 Hz. `RXM-SFRBX` is emitted as broadcast subframes are decoded.

Connect XIAO **D6 to F9P RX1** for configuration commands, as well as F9P TX1 to D7 for data. The receiver must accept UBX input on UART1. The bridge applies this profile in RAM and restores it after receiver resets or loss of baud lock. Existing NMEA and RTCM settings are preserved.

## 5. Recording the stream for a report

Streams page → input Browser serial, output to `/workspace/rtlog/rovr_%n%H.ubx::T` — the `::T`

suffix stores a time tag so Monitor can replay the file later at real time, 10× or 60× speed.

Restart-safe: an existing file gets `_2`, `_3` instead of being overwritten.

## 6. Troubleshooting



| Symptom                            | Cause                                      | Fix                                           |
| ---------------------------------- | ------------------------------------------ | --------------------------------------------- |
| No COM port appears                | CDC On Boot disabled, or charge-only cable | Enable CDC, use a data cable                  |
| Upload fails / port busy           | Monitor tab holding the port               | Close the Chrome tab, then flash              |
| Port opens, `Undecoded bytes` only | baud mismatch on Serial1                   | try 9600 → 38400 → 115200 in `GNSS_BAUD`      |
| Port opens, nothing at all         | TX/RX not crossed, or no common GND        | rewire D6/D7 per table                        |
| NMEA decodes but no sky plot       | GSV/NAV-SAT missing                        | check D6 → RX1 and UBX input on UART1         |
| Position stuck at invalid          | antenna disconnected / indoors             | check antenna status, move outdoors           |
| Stream stalls after enabling RAWX  | 38400 too slow for RAWX at 1 Hz            | raise to 460800 on both sides                 |
| Fine for minutes, then garbage     | USB backpressure, host stopped reading     | keep the tab open; check Chrome sleeping tabs |

## 7. Next



* **RTK**: second F9P as base → RTCM3 into `RX1` (the sketch's TX path), rover in `VRS-RTK` /

  `Kinematic` mode inside MRTKLIB.

* **PPP-RTK**: feed CLAS L6 or BDS B2b corrections and run `PPP-RTK` live — this is where MRTKLIB

  earns its keep over RTKNAVI.

* **Logging**: same relay, output to file, then post-process the `.ubx`→RINEX conversion in the

  Tools → Conversion tab.
## 8. Verified live - 2026-11-29

End-to-end run on this machine, localhost:8080 -> Monitor -> Browser serial -> COM4:

| Quantity | Measured |
|---|---|
| Position | 23.10395933 N, 113.29464683 E, 19.5 m (ellipsoidal) |
| Quality | SINGLE (standalone SPS, no corrections) |
| Satellites used / visible | 28 / 55 |
| Per constellation | GPS 7/14 - GLONASS 5/8 - Galileo 6/11 - QZSS 2/5 - BeiDou 8/17 |
| Throughput | ~3.5 KiB/s at 115200 baud |
| Decoded from | nmea:gga (position) + GSV (sky plot / SNR) |
| Bonus | UBX RXM-RAWX and RXM-SFRBX are already enabled on this module |

Screenshot: ..\mrtklib-monitor-live.png

The fix that mattered. The first attempt showed RECEIVING ~900 B/s with UNDECODED = 100%
and only 2-byte "text" messages - a baud mismatch on the ESP32 <-> F9P UART, not a Docker
or wiring fault. This module is configured for 115200, not the 38400 factory default.
The sketch now auto-detects the rate by scoring NMEA sentences and checksum-valid UBX frames
across 115200 / 38400 / 9600 / 460800 / 57600 / 19200 / 230400 / 4800, locks on, and
re-scans if the link degrades. Set #define FORCE_BAUD 115200 to skip the ~9 s boot scan.

Flash from the command line (stop the Monitor stream first, Chrome holds COM4):

  $cli = "$env:LOCALAPPDATA\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"
  $fqbn = 'esp32:esp32:XIAO_ESP32S3:USBMode=hwcdc,CDCOnBoot=default,CPUFreq=240,FlashSize=8M'
  & $cli compile --fqbn $fqbn "<this folder>"
  & $cli upload -p COM4 --fqbn $fqbn "<this folder>"
