# Hybrid USB + Wi-Fi GNSS Bridge — Setup Guide

Your XIAO ESP32S3 can now send the **same F9P data through USB and Wi-Fi**:

```
                         ┌─ USB cable → COM4 / ttyACM0
ZED-F9P → XIAO S3 ───────┤
                         └─ Wi-Fi → TCP Server :9000 → MRTKLIB TCP Client
```

- **USB works exactly as before** (byte-exact, auto-baud).
- **Wi-Fi is optional** and only starts after you add credentials.
- **TCP is bidirectional:** MRTKLIB → XIAO → F9P RX1 is supported for configuration/RTCM.
- The XIAO accepts **one Wi-Fi client at a time**. For normal work, choose one MRTKLIB input path.

> Important: Wi-Fi removes the cable, not the need for a recording computer.
> If MRTKLIB records on your PC, the PC must stay on. For PC-off recording,
> use an SD logger or a Raspberry Pi later.

## 1. Add your Wi-Fi credentials

Open `secrets.h` in this folder. The firmware supports **two authentication modes**.

### School Wi-Fi — SYSU-SECURE-2.4G (current selection)

The file is already configured for school:

```cpp
#define WIFI_USE_ENTERPRISE 1
#define WIFI_SSID "SYSU-SECURE-2.4G"
#define EAP_IDENTITY "anonymous"
#define EAP_USERNAME "YOUR_STUDENT_ID"
#define EAP_PASSWORD "YOUR_SCHOOL_PASSWORD"
```

Replace **only** `YOUR_STUDENT_ID` and `YOUR_SCHOOL_PASSWORD` with your own school login. Do not send them to me or commit them to Git.

- Mode = **WPA2-Enterprise PEAP/MSCHAPv2**
- `EAP_IDENTITY` is the outer identity; `anonymous` works on many networks. Change it only if school IT gives you a specific value.
- Your PC can remain connected to **SYSU-SECURE on 5 GHz** — both devices are on the school LAN, but the school must allow device-to-device traffic.
- If the XIAO connects to Wi-Fi but `Test-NetConnection` fails, the likely cause is **client isolation**, not MRTKLIB.

### Personal hotspot/router (alternative)

For a home router, phone hotspot, or Windows Mobile Hotspot:

```cpp
#define WIFI_USE_ENTERPRISE 0
#define WIFI_SSID "YOUR_HOTSPOT_NAME"
#define WIFI_PASSWORD "YOUR_HOTSPOT_PASSWORD"
```

**Rules for both modes:**
- ESP32-S3 supports **2.4 GHz Wi-Fi only**, not 5 GHz.
- `secrets.h` is listed in `.gitignore`; do not share or commit it.
- If you leave the credential placeholders unchanged, the firmware runs **USB-only**.

## 2. Flash the hybrid firmware (one time by USB)

1. Stop any MRTKLIB/Browser-serial stream that is holding the XIAO COM port.
2. Arduino IDE → Board **XIAO_ESP32S3**.
3. Tools → **USB CDC On Boot: Enabled**.
4. Open `esp32-f9p-bridge.ino` and upload.
5. Replug the XIAO if the COM port does not reappear.

**Do not flash while usbipd has the device attached to Ubuntu.** Detach it first:
```powershell
& 'C:\Program Files\usbipd-win\usbipd.exe' detach --busid 1-4
```

Your previous USB-only firmware is backed up as:
`esp32-f9p-bridge-usb-only.ino.bak`

## 3. Find the XIAO IP address

After the XIAO connects to Wi-Fi, find its address in your router's client list, for example:

```
xiao-f9p   192.168.137.116
```

You can also try:

```powershell
ping xiao-f9p.local
```

mDNS may not work inside WSL/Docker, so **use the numeric IP in MRTKLIB**.
For a permanent setup, create a **DHCP reservation** in your router so the XIAO keeps the same IP.

## 4. Test Wi-Fi before opening MRTKLIB

Power the XIAO from a charger or power bank. Then in Windows PowerShell:

```powershell
Test-NetConnection 1192.168.137.116 -Port 9000
```

✅ `TcpTestSucceeded : True` means the XIAO's GNSS TCP server is reachable.

From Ubuntu, you can also test with Python:

```bash
python3 -c "import socket; s=socket.create_connection(('192.168.137.116',9000),5); print(s.recv(64)); s.close()"
```

You should see raw NMEA/UBX bytes. Close the test connection before starting MRTKLIB.

## 5. Choose your mode

### Mode A — Wi-Fi (no usbipd, no USB device mapping)

Start normal Docker mode:

```bash
cd /home/ponareaysr/mrtklib-docker-ui
docker compose up -d --no-build
```

MRTKLIB → **Streams → Stream 1**:

| Field | Type | Value |
|---|---|---|
| Input | **TCP Client** | `192.168.137.116:9000` |
| Output 1 | File | `/workspace/rtlog/%Y/%n/rovr_%n%H.ubx::T` |
| Output 2 | **TCP Server** | `:9001` |

Click **Start Stream 1** → **RUNNING**.
For Real-time, set Rover input to **TCP Client** with the same address.

### Mode B — USB through Ubuntu/Docker

```powershell
& 'C:\Program Files\usbipd-win\usbipd.exe' attach --wsl Ubuntu-24.04 --busid 1-4
```
```bash
cd /home/ponareaysr/mrtklib-docker-ui
docker compose -f docker-compose.yml -f docker-compose.usb.yml up -d --no-build
```

MRTKLIB input: **Serial → `ttyACM0:115200`**.

### Mode C — USB through Windows Browser serial

Do **not** run `usbipd attach`. Start normal Docker mode:

```bash
docker compose up -d --no-build
```

MRTKLIB input: **Browser serial → 115200 → select COM4** in Chrome.

## 6. Switching modes

You do **not** need to reflash. Change only the MRTKLIB input:

- USB → choose Serial or Browser serial.
- Wi-Fi → choose TCP Client with the XIAO IP.

**Do not record USB and Wi-Fi into the same output file.** They contain the same bytes and would duplicate your data.

## 7. Troubleshooting

| Symptom | Fix |
|---|---|
| XIAO never appears in router clients | Check 2.4 GHz SSID/password in `secrets.h`; move closer to the router |
| XIAO won't join SYSU-SECURE-2.4G | Confirm PEAP/MSCHAPv2 with IT, then check student ID/password and `EAP_IDENTITY` |
| XIAO gets a school IP but PC cannot reach port 9000 | Likely school **client isolation**; ask IT to allow device-to-device traffic or use a private hotspot |
| `xiao-f9p.local` doesn't resolve | Use the numeric IP from the router; mDNS is unreliable in WSL |
| `TcpTestSucceeded : False` | Confirm XIAO and PC are on the same LAN; check IP and port 9000 |
| MRTKLIB says `Cannot open device/file` in Wi-Fi mode | Input must be **TCP Client**, not Serial |
| Wi-Fi connects, then drops | Check signal strength; firmware retries Wi-Fi every 10 seconds |
| USB stopped working after this change | Keep placeholders in `secrets.h` to force USB-only; check CDC On Boot is Enabled |
| Data stops after your PC sleeps | Disable sleep while recording; the XIAO cannot save to MRTKLIB while the PC is off |

## 8. OTA later

This version streams **data** over Wi-Fi. It does not yet update firmware over Wi-Fi.
ArduinoOTA can be added after the hybrid link is verified stable.
