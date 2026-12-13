// Copy this file to secrets.h and fill in your own credentials.
// secrets.h is ignored by Git so your password is not committed.
#pragma once

// 1 = WPA2-Enterprise (PEAP/MSCHAPv2), 0 = WPA2-Personal
#define WIFI_USE_ENTERPRISE 0

// Shared: network name (hotspot name or school SSID such as SYSU-SECURE-2.4G)
#define WIFI_SSID "YOUR_2.4GHZ_WIFI_NAME"

// Personal hotspot/router (WIFI_USE_ENTERPRISE = 0)
#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"

// School/enterprise (WIFI_USE_ENTERPRISE = 1)
#define EAP_IDENTITY "anonymous"
#define EAP_USERNAME "YOUR_STUDENT_ID"
#define EAP_PASSWORD "YOUR_SCHOOL_PASSWORD"
