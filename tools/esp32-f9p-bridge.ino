/*
 * esp32-f9p-bridge.ino — hybrid USB + Wi-Fi raw GNSS bridge
 *
 *   ZED-F9P UART1 -> XIAO ESP32S3 -> USB-CDC (COMx / ttyACM0)
 *                              \-> Wi-Fi TCP server :9000 -> MRTKLIB TCP Client
 *
 * USB carries raw GNSS bytes unless WIFI_DIAGNOSTICS is enabled.
 * Wi-Fi is optional. With empty/placeholder credentials in secrets.h, the sketch
 * behaves exactly like the original USB-only bridge.
 *
 * Auto-baud: probes common F9P UART1 rates, scores valid NMEA/UBX frames, locks
 * onto the best rate, and re-scans if the stream stays garbage for 10 seconds.
 *
 * Wi-Fi TCP is bidirectional: bytes received from the TCP client are forwarded
 * to F9P RX1 (useful for receiver configuration or RTCM). One TCP client at a
 * time keeps the data path simple and avoids accidental duplicate consumers.
 *
 * Board: XIAO_ESP32S3, Tools > USB CDC On Boot = Enabled.
 * LED (GPIO21, active LOW): off = scanning, solid = locked/receiving,
 * slow blink = no GNSS signal.
 */

#include <Arduino.h>
#include <WiFi.h>
#include <ESPmDNS.h>

#if __has_include("secrets.h")
#include "secrets.h"
#endif
#ifndef WIFI_SSID
#define WIFI_SSID ""
#endif
#ifndef WIFI_PASSWORD
#define WIFI_PASSWORD ""
#endif
#ifndef WIFI_USE_ENTERPRISE
#define WIFI_USE_ENTERPRISE 0
#endif
#ifndef EAP_IDENTITY
#define EAP_IDENTITY "anonymous"
#endif
#ifndef EAP_USERNAME
#define EAP_USERNAME ""
#endif
#ifndef EAP_PASSWORD
#define EAP_PASSWORD ""
#endif

// ------------------------------------------------------------------ pin / config
static const int PIN_GNSS_RX = 44; // XIAO D7  <- F9P TX1
static const int PIN_GNSS_TX = 43; // XIAO D6  -> F9P RX1
static const int PIN_LED = 21;     // XIAO ESP32S3 user LED, active LOW

// 0 = auto-detect. Set to a fixed rate (e.g. 115200) to skip scanning entirely.
#define FORCE_BAUD 0

// 1 = report Wi-Fi status over USB. Set to 0 for raw GNSS over USB.
#define WIFI_DIAGNOSTICS 0

static const uint32_t CANDIDATES[] = {
    115200, 38400, 9600, 460800, 57600, 19200, 230400, 4800};
static const size_t N_CAND = sizeof(CANDIDATES) / sizeof(CANDIDATES[0]);
static const uint32_t PROBE_MS = 1100;   // listen time per candidate
static const uint32_t WINDOW_MS = 10000; // streaming health window
static const uint32_t RECEIVER_SILENCE_MS = 5000;
static const uint32_t FRAME_GAP_MS = 200;
static const uint32_t CFG_REPLY_MS = 2000;
static const uint32_t CFG_RETRY_MS = 10000;
static const uint32_t CFG_AUDIT_MS = 30000;

static const uint16_t WIFI_TCP_PORT = 9000;
static const uint32_t WIFI_RETRY_MS = 10000;
static const char MDNS_HOSTNAME[] = "xiao-f9p"; // try xiao-f9p.local

HardwareSerial Gnss(1);
static uint8_t buf[1024];
static uint32_t gnssBaud = 0;
static bool locked = false;
static uint32_t winStart = 0;
static uint32_t winBytes = 0;
static uint32_t winFrames = 0;
static uint32_t lastRxMs = 0;

WiFiServer gnssTcpServer(WIFI_TCP_PORT);
WiFiClient gnssTcpClient;
static bool tcpServerStarted = false;
static bool mdnsStarted = false;
static uint32_t lastWifiRetry = 0;
static uint8_t tcpRxBuf[512];
static uint32_t lastTcpWriteMs = 0;
static uint32_t lastTcpConfigMs = 0;

static constexpr uint8_t UBX_CFG = 0x06;
static constexpr uint8_t UBX_VALSET = 0x8A;
static constexpr uint8_t UBX_VALGET = 0x8B;

struct ConfigItem
{
  uint32_t key;
  uint16_t value;
  uint8_t width;
};

// u-blox F9 HPG interface descriptions UBX-21023318 and UBX-23006991.
static constexpr ConfigItem PROFILE[] = {
    {0x30210001, 1000, 2}, // CFG-RATE-MEAS, milliseconds
    {0x30210002, 1, 2},    // CFG-RATE-NAV, measurements per solution
    {0x10740001, 1, 1},    // CFG-UART1OUTPROT-UBX
    {0x209102A5, 1, 1},    // CFG-MSGOUT-UBX_RXM_RAWX_UART1
    {0x20910232, 1, 1},    // CFG-MSGOUT-UBX_RXM_SFRBX_UART1
    {0x20910007, 1, 1},    // CFG-MSGOUT-UBX_NAV_PVT_UART1
    {0x20910016, 1, 1},    // CFG-MSGOUT-UBX_NAV_SAT_UART1
    {0x20910039, 1, 1},    // CFG-MSGOUT-UBX_NAV_DOP_UART1
};
static constexpr size_t PROFILE_COUNT = sizeof(PROFILE) / sizeof(PROFILE[0]);
static constexpr size_t CFG_PAYLOAD_CAPACITY = 4 + PROFILE_COUNT * (4 + 2);

enum class ConfigRequest : uint8_t
{
  Apply,
  Verify,
  Audit
};
static ConfigRequest configRequest = ConfigRequest::Apply;
static bool configPending = false;
static uint32_t configStartedMs = 0;
static uint32_t configDelayMs = 0;

static void scheduleConfig(ConfigRequest request, uint32_t now, uint32_t delayMs);

// ------------------------------------------------------------------- measurement
struct Probe
{
  uint32_t bytes = 0;
  uint32_t nmea = 0; // complete $...<CR><LF> sentences with a plausible body
  uint32_t ubx = 0;  // checksum-validated UBX frames
  uint32_t score() const { return nmea * 4 + ubx * 4; }
};

// Parses framing without altering the relayed bytes. Only control replies
// need payload storage, regardless of the size of observation messages.
struct Scanner
{
  enum class State : uint8_t
  {
    Idle,
    Sync,
    Ubx,
    Nmea,
    RtcmHigh,
    RtcmLow,
    RtcmBody
  };
  State state = State::Idle;
  uint8_t ubxClass = 0;
  uint8_t ubxId = 0;
  uint16_t payloadLength = 0;
  uint8_t payload[CFG_PAYLOAD_CAPACITY];
  uint8_t checksumA = 0;
  uint8_t checksumB = 0;
  bool checksumAMatched = false;
  uint32_t position = 0;
  uint16_t remainingRtcm = 0;

  bool atBoundary() const;
  void startFrame(uint8_t byte);
  bool feed(uint8_t byte, Probe &probe);
  bool feedUbx(uint8_t byte, Probe &probe);
};

bool Scanner::atBoundary() const { return state == State::Idle; }

void Scanner::startFrame(uint8_t byte)
{
  position = 0;
  switch (byte)
  {
  case 0xB5:
    state = State::Sync;
    break;
  case '$':
    state = State::Nmea;
    break;
  case 0xD3:
    state = State::RtcmHigh;
    break;
  default:
    state = State::Idle;
    break;
  }
}

bool Scanner::feed(uint8_t byte, Probe &probe)
{
  probe.bytes++;
  switch (state)
  {
  case State::Idle:
    startFrame(byte);
    break;
  case State::Sync:
    if (byte == 0x62)
    {
      state = State::Ubx;
      position = 0;
      checksumA = checksumB = 0;
    }
    else
      startFrame(byte);
    break;
  case State::Ubx:
    return feedUbx(byte, probe);
  case State::Nmea:
    if (byte == '\n')
    {
      if (position > 20)
        probe.nmea++;
      state = State::Idle;
    }
    else if (byte == '$' || (byte != '\r' && (byte < 0x20 || byte > 0x7E)))
      startFrame(byte);
    else if (byte != '\r' && ++position > 200)
      state = State::Idle;
    break;
  case State::RtcmHigh:
    if (byte & 0xFC)
      startFrame(byte);
    else
    {
      remainingRtcm = static_cast<uint16_t>(byte) << 8;
      state = State::RtcmLow;
    }
    break;
  case State::RtcmLow:
    remainingRtcm += byte + 3; // payload plus CRC
    state = State::RtcmBody;
    break;
  case State::RtcmBody:
    if (--remainingRtcm == 0)
      state = State::Idle;
    break;
  }
  return false;
}

bool Scanner::feedUbx(uint8_t byte, Probe &probe)
{
  const uint32_t offset = position++;
  if (offset >= 4u + payloadLength)
  {
    if (offset == 4u + payloadLength)
    {
      checksumAMatched = byte == checksumA;
      return false;
    }
    if (checksumAMatched && byte == checksumB)
    {
      state = State::Idle;
      probe.ubx++;
      return true;
    }
    startFrame(byte);
    return false;
  }
  checksumA += byte;
  checksumB += checksumA;
  switch (offset)
  {
  case 0:
    ubxClass = byte;
    break;
  case 1:
    ubxId = byte;
    break;
  case 2:
    payloadLength = byte;
    break;
  case 3:
    payloadLength |= static_cast<uint16_t>(byte) << 8;
    break;
  default:
    if (offset - 4 < sizeof(payload) && (ubxClass == 0x05 || (ubxClass == UBX_CFG && ubxId == UBX_VALGET)))
      payload[offset - 4] = byte;
    break;
  }
  return false;
}

static Scanner sc;
static Scanner tcpScanner;

static void appendLittleEndian(uint8_t *&out, uint32_t value, uint8_t width)
{
  for (uint8_t i = 0; i < width; ++i)
  {
    *out++ = static_cast<uint8_t>(value);
    value >>= 8;
  }
}

static uint32_t readLittleEndian(const uint8_t *in, uint8_t width)
{
  uint32_t value = 0;
  for (uint8_t i = 0; i < width; ++i)
    value |= static_cast<uint32_t>(in[i]) << (8 * i);
  return value;
}

static void scheduleConfig(ConfigRequest request, uint32_t now, uint32_t delayMs)
{
  configRequest = request;
  configPending = false;
  configStartedMs = now;
  configDelayMs = delayMs;
}

static bool profileMatches(const uint8_t *payload, uint16_t length)
{
  // VALGET response version 1, RAM layer 0, position 0.
  if (length < 4 || payload[0] != 1 || payload[1] != 0 || readLittleEndian(payload + 2, 2) != 0)
    return false;

  uint32_t seen = 0;
  size_t offset = 4;
  while (offset + 4 <= length)
  {
    const uint32_t key = readLittleEndian(payload + offset, 4);
    offset += 4;
    size_t i = 0;
    while (i < PROFILE_COUNT && PROFILE[i].key != key)
      ++i;
    if (i == PROFILE_COUNT || (seen & (1u << i)))
      return false;

    const ConfigItem &item = PROFILE[i];
    if (offset + item.width > length || readLittleEndian(payload + offset, item.width) != item.value)
      return false;
    offset += item.width;
    seen |= 1u << i;
  }
  return offset == length && seen == (1u << PROFILE_COUNT) - 1;
}

static void handleConfigReply(uint32_t now)
{
  if (!configPending)
    return;

  const bool applying = configRequest == ConfigRequest::Apply;
  const uint8_t expectedId = applying ? UBX_VALSET : UBX_VALGET;
  if (sc.ubxClass == 0x05 && sc.payloadLength == 2 &&
      sc.payload[0] == UBX_CFG && sc.payload[1] == expectedId)
  {
    if (sc.ubxId == 0x00) // ACK-NAK
      scheduleConfig(ConfigRequest::Apply, now, CFG_RETRY_MS);
    else if (applying && sc.ubxId == 0x01) // ACK-ACK
      scheduleConfig(ConfigRequest::Verify, now, 0);
  }
  else if (!applying && sc.ubxClass == UBX_CFG && sc.ubxId == UBX_VALGET)
  {
    if (sc.payloadLength <= sizeof(sc.payload) && profileMatches(sc.payload, sc.payloadLength))
      scheduleConfig(ConfigRequest::Audit, now, CFG_AUDIT_MS);
    else
      scheduleConfig(ConfigRequest::Apply, now, CFG_RETRY_MS);
  }
}

static void serviceReceiverConfig(uint32_t now)
{
  if (!locked)
    return;
  if (configPending)
  {
    if (now - configStartedMs >= CFG_REPLY_MS)
      scheduleConfig(ConfigRequest::Apply, now, CFG_RETRY_MS);
    return;
  }
  if (now - configStartedMs < configDelayMs)
    return;

  // Let any in-flight TCP command or RTCM frame finish before writing our own.
  if (gnssTcpClient.connected() &&
      (!tcpScanner.atBoundary() || gnssTcpClient.available() > 0 ||
       now - lastTcpWriteMs < FRAME_GAP_MS || now - lastTcpConfigMs < CFG_REPLY_MS))
    return;

  const bool applying = configRequest == ConfigRequest::Apply;
  uint8_t packet[CFG_PAYLOAD_CAPACITY + 8] = {0xB5, 0x62, UBX_CFG};
  packet[3] = applying ? UBX_VALSET : UBX_VALGET;
  packet[7] = applying ? 0x01 : 0x00; // RAM bit for VALSET, RAM index for VALGET
  uint8_t *out = packet + 10;         // skip the four-byte version/layer/position header
  for (const ConfigItem &item : PROFILE)
  {
    appendLittleEndian(out, item.key, 4);
    if (applying)
      appendLittleEndian(out, item.value, item.width);
  }
  uint8_t *lengthField = packet + 4;
  appendLittleEndian(lengthField, out - (packet + 6), 2);

  uint8_t checksumA = 0;
  uint8_t checksumB = 0;
  for (const uint8_t *byte = packet + 2; byte < out; ++byte)
  {
    checksumA += *byte;
    checksumB += checksumA;
  }
  *out++ = checksumA;
  *out++ = checksumB;
  const size_t size = out - packet;
  if (Gnss.write(packet, size) != size)
    scheduleConfig(configRequest, now, CFG_RETRY_MS);
  else
  {
    configPending = true;
    configStartedMs = now;
  }
}

static Probe probeBaud(uint32_t baud)
{
  Probe p;
  Gnss.end();
  Gnss.begin(baud, SERIAL_8N1, PIN_GNSS_RX, PIN_GNSS_TX);
  Scanner scanner;
  uint32_t t0 = millis();
  uint32_t lastByte = t0;
  while (millis() - t0 < PROBE_MS)
  {
    int c = Gnss.read();
    if (c < 0)
    {
      delay(2);
      continue;
    }
    const uint32_t now = millis();
    if (now - lastByte >= FRAME_GAP_MS)
      scanner = Scanner();
    scanner.feed(static_cast<uint8_t>(c), p);
    lastByte = now;
  }
  return p;
}

static void scanAndLock()
{
  locked = false;
  digitalWrite(PIN_LED, HIGH); // LED off while scanning

#if FORCE_BAUD
  gnssBaud = FORCE_BAUD;
  Gnss.end();
  Gnss.begin(gnssBaud, SERIAL_8N1, PIN_GNSS_RX, PIN_GNSS_TX);
#else
  uint32_t bestBaud = 115200; // fallback if nothing decodes anywhere
  uint32_t bestScore = 0;
  uint32_t bestBytes = 0;

  for (size_t i = 0; i < N_CAND; i++)
  {
    Probe p = probeBaud(CANDIDATES[i]);
    if (p.score() > bestScore ||
        (p.score() == bestScore && p.bytes > bestBytes && p.score() > 0))
    {
      bestScore = p.score();
      bestBytes = p.bytes;
      bestBaud = CANDIDATES[i];
    }
    if (bestScore >= 8)
      break; // unambiguous signal, stop early
  }

  gnssBaud = bestBaud;
  locked = (bestScore > 0);
  Gnss.end();
  Gnss.begin(gnssBaud, SERIAL_8N1, PIN_GNSS_RX, PIN_GNSS_TX);
#endif

  sc = Scanner();
  winStart = millis();
  lastRxMs = winStart;
  winBytes = 0;
  winFrames = 0;
  scheduleConfig(ConfigRequest::Apply, winStart, 0);
  digitalWrite(PIN_LED, locked ? LOW : HIGH);
}

// ---------------------------------------------------------------------- Wi-Fi
static bool wifiConfigured()
{
#if WIFI_USE_ENTERPRISE
  return strlen(WIFI_SSID) > 0 && strlen(EAP_USERNAME) > 0 &&
         strcmp(EAP_USERNAME, "YOUR_STUDENT_ID") != 0;
#else
  return strlen(WIFI_SSID) > 0 && strcmp(WIFI_SSID, "YOUR_2.4GHZ_WIFI_NAME") != 0;
#endif
}

static void connectWifi()
{
#if WIFI_USE_ENTERPRISE
  // School/university network: WPA2-Enterprise with PEAP/MSCHAPv2.
  // EAP_IDENTITY is the outer identity ("anonymous" works on many networks).
  WiFi.begin(WIFI_SSID, WPA2_AUTH_PEAP, EAP_IDENTITY, EAP_USERNAME, EAP_PASSWORD);
#else
  // Normal WPA2-Personal network (home router, phone/Windows hotspot).
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
#endif
}

static void setupWifiTransport()
{
  if (!wifiConfigured())
  {
#if WIFI_DIAGNOSTICS
    Serial.println("Wi-Fi is not configured.");
#endif
    return; // USB-only mode; no Wi-Fi radio traffic
  }

  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  WiFi.setHostname(MDNS_HOSTNAME);
#if WIFI_DIAGNOSTICS
  Serial.println("Connecting to Wi-Fi...");
#endif
  connectWifi(); // non-blocking; loop() handles retries
  lastWifiRetry = millis();
}

static void serviceWifiTransport()
{
  if (!wifiConfigured())
    return;

  const wl_status_t wifiStatus = WiFi.status();
  if (wifiStatus != WL_CONNECTED)
  {
    if (gnssTcpClient)
      gnssTcpClient.stop();
    if (tcpServerStarted)
    {
      gnssTcpServer.end();
      tcpServerStarted = false;
    }
    if (millis() - lastWifiRetry >= WIFI_RETRY_MS)
    {
#if WIFI_DIAGNOSTICS
      Serial.printf("Wi-Fi status %d. Retrying...\n", static_cast<int>(wifiStatus));
#endif
      WiFi.disconnect();
      connectWifi();
      lastWifiRetry = millis();
    }
    return;
  }

  if (!tcpServerStarted)
  {
    gnssTcpServer.begin();
    gnssTcpServer.setNoDelay(true);
    tcpServerStarted = true;
#if WIFI_DIAGNOSTICS
    Serial.print("ESP32 IP: ");
    Serial.println(WiFi.localIP());
#endif
  }

  if (!mdnsStarted && MDNS.begin(MDNS_HOSTNAME))
  {
    MDNS.addService("gnss", "tcp", WIFI_TCP_PORT);
    mdnsStarted = true;
  }

  // Accept one client. A disconnected client is replaced automatically.
  if (!gnssTcpClient || !gnssTcpClient.connected())
  {
    if (gnssTcpClient)
      gnssTcpClient.stop();
    WiFiClient candidate = gnssTcpServer.available();
    if (candidate)
    {
      gnssTcpClient = candidate;
      gnssTcpClient.setNoDelay(true);
      tcpScanner = Scanner();
      lastTcpWriteMs = millis() - FRAME_GAP_MS;
      lastTcpConfigMs = millis() - CFG_REPLY_MS;
    }
  }

  // Optional return path: MRTKLIB/u-center/RTCM -> F9P RX1.
  if (!configPending && gnssTcpClient && gnssTcpClient.connected())
  {
    while (gnssTcpClient.available() > 0)
    {
      int n = gnssTcpClient.read(tcpRxBuf, sizeof(tcpRxBuf));
      if (n <= 0)
        break;
      Gnss.write(tcpRxBuf, n);
      lastTcpWriteMs = millis();
      Probe traffic;
      for (int i = 0; i < n; ++i)
      {
        if (tcpScanner.feed(tcpRxBuf[i], traffic) && tcpScanner.ubxClass == UBX_CFG)
          lastTcpConfigMs = lastTcpWriteMs;
      }
    }
  }
}

static void sendTcp(const uint8_t *data, size_t len)
{
  if (!gnssTcpClient || !gnssTcpClient.connected())
    return;
  size_t sent = gnssTcpClient.write(data, len);
  if (sent < len)
    gnssTcpClient.stop(); // slow/dead client: drop and reconnect
}

// ------------------------------------------------------------------------- setup
void setup()
{
  pinMode(PIN_LED, OUTPUT);
  digitalWrite(PIN_LED, HIGH);

  Gnss.setRxBufferSize(8192);
  Serial.begin(115200); // nominal only; a CDC port ignores this
#if ARDUINO_USB_CDC_ON_BOOT && ARDUINO_USB_MODE
  // Bound the USB-JTAG driver's wait when the host leaves USB unread, so
  // UART input and the Wi-Fi relay can keep up with the receiver.
  Serial.setTxTimeoutMs(2);
#endif
  scanAndLock();
  setupWifiTransport();
}

// -------------------------------------------------------------------------- loop
void loop()
{
  serviceWifiTransport();

  Probe live; // lightweight per-chunk counters
  int avail = Gnss.available();
  if (avail > 0)
  {
    if (avail > (int)sizeof(buf))
      avail = (int)sizeof(buf);
    int n = Gnss.read(buf, avail);
    if (n > 0)
    {
#if !WIFI_DIAGNOSTICS
      Serial.write(buf, n); // USB: byte-exact relay, nothing added
#endif
      sendTcp(buf, n); // Wi-Fi: same bytes to TCP client
      const uint32_t now = millis();
      if (now - lastRxMs >= FRAME_GAP_MS)
        sc = Scanner();
      lastRxMs = now;
      for (int i = 0; i < n; i++)
      {
        if (sc.feed(buf[i], live))
          handleConfigReply(now);
      }
      if (!locked && live.score() > 0)
      {
        locked = true;
        scheduleConfig(ConfigRequest::Apply, now, 0);
      }
      winBytes += live.bytes;
      winFrames += live.nmea + live.ubx;
    }
  }

  // Recover from receiver power loss as well as a changed or incorrect baud.
  const uint32_t now = millis();
  if (now - lastRxMs >= RECEIVER_SILENCE_MS)
    scanAndLock();
  else if (now - winStart >= WINDOW_MS)
  {
    if (!locked || (winBytes > 1500 && winFrames == 0))
    {
      scanAndLock();
    }
    else
    {
      winStart = millis();
      winBytes = 0;
      winFrames = 0;
    }
  }
  serviceReceiverConfig(millis());

  // LED: solid while locked and receiving, slow blink when there is no signal.
  bool receiving = (millis() - lastRxMs) < 400;
  if (locked && receiving)
  {
    digitalWrite(PIN_LED, LOW);
  }
  else
  {
    digitalWrite(PIN_LED, (millis() / 500) % 2 ? LOW : HIGH);
  }
}
