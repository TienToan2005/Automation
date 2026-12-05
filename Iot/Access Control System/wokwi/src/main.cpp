#include <Arduino.h>
#include <Wire.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <Keypad.h>

// Kiem soat ra vao: quet the -> (PIN neu nguoi dung co dat) -> quet mat -> mo khoa. ESP32 chi giao tiep voi BACKEND
// (Iot/backend, FastAPI cong 8080); backend moi la noi goi AI va quyet dinh mo cua.
//   1. Nhap ma the (toi da 12 ky tu, # xac nhan) -> POST /api/v1/access/card-scan
//        202 enter_pin -> nhap PIN tren ban phim (# gui) -> POST /api/v1/access/session/<id>/pin
//        202 scan_face -> chuyen sang quet mat (backend da kich hoat AI)
//        403 forbidden -> hien ly do
//   Cam bien cua (MC-38) mo phong bang cong tac gat: gui trong heartbeat de backend bao cay cua / cua mo qua lau.
//   2. Poll GET /api/v1/access/session/<id> moi 500 ms: granted | denied | timeout | pending(+goi y)
//   3. Heartbeat POST /api/v1/device/heartbeat moi 3 s: bao trang thai, nhan lenh tu web
//        (open_lock = mo cua tu xa, reset_lockout = go khoa tam)
// Wokwi khong co dau doc RFID: ma the nhap bang ban phim, backend coi do la UID cua the.
// So chan giong mach that (firmware/include/config.h), rieng ban phim: mach that qua PCF8574 (I2C 0x20),
// Wokwi khong co PCF8574 nen ban phim noi thang vao GPIO 4-7, 15-18 (cac chan con trong tren mach that).
#define PIN_SDA 1
#define PIN_SCL 14
#define PIN_RELAY 21
#define PIN_EXIT 47       // nut mo cua phia trong
#define PIN_DOOR 2        // cam bien cua MC-38 (cong tac gat): noi GND = cua dong, ho = cua mo
#define DOOR_OPEN_LEVEL HIGH

// Wokwi for VS Code: host.wokwi.internal tro toi may tinh dang chay backend.
#define WIFI_SSID "Wokwi-GUEST"
#define WIFI_PASS ""
#define BACKEND_URL "http://host.wokwi.internal:8080"
#define DEVICE_ID "door-esp32-01"
// Token that nam trong src/config_local.h (da gitignore, khong dua len git). Khong co file do thi dung token dev mac dinh.
#if __has_include("config_local.h")
#include "config_local.h"
#endif
#ifndef DEVICE_TOKEN
#define DEVICE_TOKEN "dev-device-token"   // phai trung LAB_DEVICE_TOKEN cua backend
#endif

const uint8_t MAX_TRIES = 3;
const unsigned long UNLOCK_MS = 8000;         // mo cua sau khi xac thuc xong
const unsigned long LOCKOUT_MS = 15000;
const unsigned long FACE_TIMEOUT_MS = 31000;  // AI timeout 30s (AI_SCAN_TIMEOUT_S) + du phong mang
const unsigned long POLL_MS = 500;
const unsigned long HEARTBEAT_MS = 3000;
const unsigned long PIN_TIMEOUT_MS = 30000;   // trung LAB_PIN_STEP_S cua backend
const uint8_t PIN_MAX_LEN = 8;

Adafruit_SSD1306 oled(128, 64, &Wire, -1);

// Ban phim 4x4 dung de nhap ma the (toi da 12 ky tu, chi gom 0-9 va A-D), # = xac nhan, * = xoa
const byte ROWS = 4, COLS = 4;
char keys[ROWS][COLS] = {
  {'1', '2', '3', 'A'},
  {'4', '5', '6', 'B'},
  {'7', '8', '9', 'C'},
  {'*', '0', '#', 'D'}};
byte rowPins[ROWS] = {18, 17, 16, 15};
byte colPins[COLS] = {7, 6, 5, 4};
Keypad keypad(makeKeymap(keys), rowPins, colPins, ROWS, COLS);

const uint8_t CARD_LEN = 12;   // toi da 12 ky tu (OLED hien duoc "Ma the: " + 12 ky tu)
String cardInput = "";
String pinInput = "";
int doorState = -1;           // 1 mo, 0 dong, -1 chua doc

enum State { WAIT_CARD, WAIT_FACE, UNLOCKED, LOCKOUT, WAIT_PIN };
State state = WAIT_CARD;
const char *STATE_NAMES[] = {"WAIT_CARD", "WAIT_FACE", "UNLOCKED", "LOCKOUT", "WAIT_PIN"};
uint8_t tries = 0;
unsigned long stateSince = 0;
unsigned long unlockMs = UNLOCK_MS;

// Phien quet mat hien tai (do backend cap)
String sessionId = "";
String studentName = "";
String hintCode = "";         // no_face | move_closer | multiple_faces (tu AI, qua backend)
String challengeType = "";    // turn_left | turn_right | blink (rong = chua toi buoc thach thuc)
String challengeText = "";
unsigned long lastPoll = 0;
unsigned long lastHeartbeat = 0;

bool wifiOk() { return WiFi.status() == WL_CONNECTED; }

// ---------------- HTTP toi backend ----------------
// Tra ve ma HTTP (>0) hoac -1 neu mat mang/loi ket noi.
int httpCall(bool post, const String &path, const String &body, String &out, int timeoutMs = 2000) {
  if (!wifiOk()) return -1;
  HTTPClient http;
  http.setTimeout(timeoutMs);
  http.begin(String(BACKEND_URL) + path);
  http.addHeader("X-Device-Token", DEVICE_TOKEN);
  http.addHeader("Content-Type", "application/json");
  int code = post ? http.POST(body) : http.GET();
  out = code > 0 ? http.getString() : "";
  http.end();
  return code;
}

const char *denyText(const char *reason) {
  if (!strcmp(reason, "unknown_card")) return "The la";
  if (!strcmp(reason, "card_revoked")) return "The bi thu hoi";
  if (!strcmp(reason, "account_suspended")) return "Tai khoan bi khoa";
  if (!strcmp(reason, "not_enrolled")) return "Chua dang ky mat";
  if (!strcmp(reason, "ai_unavailable")) return "AI khong san sang";
  if (!strcmp(reason, "face_mismatch")) return "Sai khuon mat";
  if (!strcmp(reason, "spoof_pad")) return "Phat hien gia mao";
  if (!strcmp(reason, "challenge_failed")) return "Khong qua thu thach";
  if (!strcmp(reason, "pin_wrong")) return "Sai PIN";
  if (!strcmp(reason, "pin_not_set")) return "Chua dat PIN";
  if (!strcmp(reason, "card_locked")) return "The tam khoa";
  if (!strcmp(reason, "outside_schedule")) return "Ngoai gio cho phep";
  return "Bi tu choi";
}

// ---------------- OLED ----------------
void drawScreen(const char *l1, const char *l2 = "", const char *l3 = "") {
  oled.clearDisplay();
  oled.setTextColor(SSD1306_WHITE);
  oled.setTextSize(1);
  oled.setCursor(0, 0);
  oled.print("KIEM SOAT RA VAO");
  oled.setCursor(104, 0);
  oled.print(wifiOk() ? "WiFi" : "----");
  oled.drawLine(0, 10, 127, 10, SSD1306_WHITE);
  oled.setTextSize(2);
  oled.setCursor(0, 16);
  oled.print(l1);
  oled.setTextSize(1);
  oled.setCursor(0, 40);
  oled.print(l2);
  oled.setCursor(0, 52);
  oled.print(l3);
  oled.display();
}

unsigned long faceSecondsLeft() {
  unsigned long elapsed = millis() - stateSince;
  return elapsed >= FACE_TIMEOUT_MS ? 0 : (FACE_TIMEOUT_MS - elapsed) / 1000 + 1;
}

void showState() {
  char buf[24];
  snprintf(buf, sizeof(buf), "Sai: %u/%u", tries, MAX_TRIES);
  if (state == WAIT_CARD) {
    String l2 = "Ma the: " + cardInput;
    drawScreen("QUET THE", l2.c_str(), buf);
  } else if (state == WAIT_PIN) {
    char stars[PIN_MAX_LEN + 8];
    snprintf(stars, sizeof(stars), "PIN: %.*s_", (int)pinInput.length(), "********");
    unsigned long elapsed = millis() - stateSince;
    char l3[24];
    snprintf(l3, sizeof(l3), "#=OK *=Xoa %lus", elapsed >= PIN_TIMEOUT_MS ? 0 : (PIN_TIMEOUT_MS - elapsed) / 1000 + 1);
    drawScreen("NHAP PIN", stars, l3);
  } else if (state == WAIT_FACE) {
    // Day la man hinh DUY NHAT nguoi dung nhin thay khi dung truoc cua, nen dong chu TO la viec can lam ngay.
    // "Trai/phai" tinh theo ben cua chinh nguoi dung (khong phai ben cua camera).
    // Uu tien: van de can sua (khong thay mat, qua xa...) > thach thuc cua AI > nhac nhin camera.
    const char *big = "NHIN VAO";
    String l2 = "Nhin thang vao camera";
    if (hintCode == "move_closer") {
      big = "LAI GAN";
      l2 = "Dung gan camera hon";
    } else if (hintCode == "no_face") {
      big = "KHONG THAY";
      l2 = "Dung truoc camera";
    } else if (hintCode == "multiple_faces") {
      big = "1 NGUOI";
      l2 = "Chi 1 nguoi trong khung";
    } else if (challengeType == "turn_left") {
      big = "QUAY TRAI";
      l2 = "<< " + challengeText;
    } else if (challengeType == "turn_right") {
      big = "QUAY PHAI";
      l2 = challengeText + " >>";
    } else if (challengeType == "blink") {
      big = "CHOP MAT";
      l2 = challengeText;
    }
    char l3[24];
    snprintf(l3, sizeof(l3), "%.12s %lus", studentName.c_str(), faceSecondsLeft());
    drawScreen(big, l2.c_str(), l3);
  }
}

// ---------------- Trang thai ----------------
void cancelSession() {
  if (sessionId.length() == 0) return;
  String out;
  httpCall(true, "/api/v1/access/session/" + sessionId + "/cancel", "{}", out, 1000);
  Serial.println("[AUTH] Huy phien quet mat");
  sessionId = "";
}

void setState(State s) {
  bool inSession = state == WAIT_FACE || state == WAIT_PIN;
  if (inSession && s != WAIT_FACE && s != WAIT_PIN) cancelSession();   // roi phien (PIN / quet mat) khi chua co ket luan
  if (s != WAIT_PIN) pinInput = "";
  state = s;
  stateSince = millis();
  digitalWrite(PIN_RELAY, s == UNLOCKED ? HIGH : LOW);
  if (s == UNLOCKED) {
    drawScreen("MO CUA");
    Serial.println("[LOCK] UNLOCKED");
  } else if (s == LOCKOUT) {
    drawScreen("BI KHOA", "Sai qua nhieu lan");
    Serial.println("[LOCK] LOCKOUT");
  } else {
    cardInput = "";
    hintCode = "";
    challengeType = "";
    challengeText = "";
    showState();
    Serial.println(s == WAIT_CARD ? "[LOCK] Cho quet the" : s == WAIT_PIN ? "[LOCK] Cho nhap PIN" : "[LOCK] Cho quet mat");
  }
}

// Mot lan xac thuc that bai: tinh vao so lan sai chung.
void fail(const char *why) {
  tries++;
  Serial.printf("[AUTH] %s (%u/%u)\n", why, tries, MAX_TRIES);
  if (tries >= MAX_TRIES) {
    tries = 0;
    setState(LOCKOUT);
    return;
  }
  drawScreen("TU CHOI", why);
  delay(1500);
  setState(WAIT_CARD);
}

void unlock(unsigned long ms) {
  unlockMs = ms;
  setState(UNLOCKED);
}

// ---------------- Luong nghiep vu ----------------
void submitCard(const String &uid) {
  drawScreen("DANG DOC", "Gui backend...");
  JsonDocument req;
  req["device_id"] = DEVICE_ID;
  req["uid"] = uid;
  String body, resp;
  serializeJson(req, body);
  int code = httpCall(true, "/api/v1/access/card-scan", body, resp, 5000);
  Serial.printf("[CARD] uid=%s -> HTTP %d\n", uid.c_str(), code);

  if (code <= 0) {                       // mat mang: khong tinh la sai the
    drawScreen("LOI MANG", "Khong toi backend");
    delay(1500);
    setState(WAIT_CARD);
    return;
  }
  if (code == 401) {
    drawScreen("LOI TOKEN", "Sai device token");
    delay(1500);
    setState(WAIT_CARD);
    return;
  }

  JsonDocument doc;
  if (deserializeJson(doc, resp)) {
    fail("Loi du lieu");
    return;
  }
  if (code == 202) {
    sessionId = doc["data"]["session_id"] | "";
    studentName = doc["data"]["student_name"] | "";
    hintCode = "";
    challengeType = "";
    challengeText = "";
    lastPoll = millis();
    const char *action = doc["action"] | "scan_face";
    Serial.printf("[CARD] Hop le: %s, phien %s, buoc tiep: %s\n", studentName.c_str(), sessionId.c_str(), action);
    setState(!strcmp(action, "enter_pin") ? WAIT_PIN : WAIT_FACE);
    return;
  }
  fail(denyText(doc["data"]["reason"] | ""));
}

// Gui ma PIN len backend. Dung -> sang buoc quet mat; sai -> con lan thu thi nhap lai, het lan thi tu choi.
void submitPin() {
  drawScreen("KIEM TRA", "Dang xac thuc PIN");
  JsonDocument req;
  req["pin"] = pinInput;
  pinInput = "";
  String body, resp;
  serializeJson(req, body);
  int code = httpCall(true, "/api/v1/access/session/" + sessionId + "/pin", body, resp, 5000);
  Serial.printf("[PIN] Gui ma PIN -> HTTP %d\n", code);   // khong bao gio in ma PIN
  if (code <= 0) {
    drawScreen("LOI MANG", "Nhap lai PIN");
    delay(1200);
    showState();
    return;
  }
  JsonDocument doc;
  if (deserializeJson(doc, resp)) {
    sessionId = "";
    fail("Loi du lieu");
    return;
  }
  if (code == 202) {
    Serial.println("[PIN] Dung -> quet mat");
    lastPoll = millis();
    setState(WAIT_FACE);
    return;
  }
  const char *why = doc["data"]["reason"] | "";
  int left = doc["data"]["attempts_left"] | 0;
  if (code == 403 && !strcmp(why, "pin_wrong") && left > 0) {
    char b[24];
    snprintf(b, sizeof(b), "Con %d lan thu", left);
    Serial.printf("[PIN] Sai, %s\n", b);
    drawScreen("SAI PIN", b);
    delay(1200);
    showState();
    return;
  }
  sessionId = "";                           // phien da dong o backend
  fail(denyText(why));
}

// Cam bien cua: chong rung 50 ms, doi trang thai thi bao backend ngay (heartbeat).
void doorPoll() {
  static int candidate = -1;
  static unsigned long since = 0;
  int v = digitalRead(PIN_DOOR) == DOOR_OPEN_LEVEL ? 1 : 0;
  if (v != candidate) {
    candidate = v;
    since = millis();
    return;
  }
  if (v != doorState && millis() - since >= 50) {
    doorState = v;
    Serial.printf("[DOOR] Canh cua %s\n", v ? "MO" : "DONG");
    lastHeartbeat = 0;
  }
}

// Hoi backend ket qua phien quet mat; cap nhat goi y len OLED.
void pollSession() {
  String resp;
  int code = httpCall(false, "/api/v1/access/session/" + sessionId, "", resp, 1500);
  if (code != 200) return;                // loi tam thoi: thu lai o lan sau, FACE_TIMEOUT_MS se chan
  JsonDocument doc;
  if (deserializeJson(doc, resp)) return;

  const char *status = doc["status"] | "";
  if (!strcmp(status, "granted")) {
    sessionId = "";                       // da co ket luan, khong can huy
    Serial.println("[AUTH] Mat hop le -> mo cua");
    tries = 0;
    unlock(UNLOCK_MS);
  } else if (!strcmp(status, "denied")) {
    sessionId = "";
    fail(denyText(doc["reason"] | ""));
  } else if (!strcmp(status, "timeout") || !strcmp(status, "cancelled")) {
    sessionId = "";
    Serial.println("[AUTH] Het thoi gian quet mat");
    setState(WAIT_CARD);
  } else {
    hintCode = String((const char *)(doc["hint"] | ""));
    challengeType = String((const char *)(doc["challenge_type"] | ""));
    challengeText = String((const char *)(doc["challenge_text"] | ""));
    showState();
  }
}

// Gui trang thai len backend va thuc hien lenh nhan ve tu web.
void sendHeartbeat() {
  JsonDocument req;
  req["device_id"] = DEVICE_ID;
  req["state"] = STATE_NAMES[state];
  req["relay"] = state == UNLOCKED ? 1 : 0;
  req["rssi"] = WiFi.RSSI();
  req["uptime_s"] = millis() / 1000;
  req["ip"] = WiFi.localIP().toString();
  req["tries"] = tries;
  if (doorState >= 0) req["door"] = doorState;
  String body, resp;
  serializeJson(req, body);
  if (httpCall(true, "/api/v1/device/heartbeat", body, resp, 1500) != 200) return;

  JsonDocument doc;
  if (deserializeJson(doc, resp)) return;
  for (JsonObject cmd : doc["commands"].as<JsonArray>()) {
    const char *c = cmd["command"] | "";
    if (!strcmp(c, "open_lock")) {
      unsigned long ms = cmd["duration_ms"] | 5000;
      Serial.printf("[CMD] Mo cua tu xa %lu ms: %s\n", ms, (const char *)(cmd["reason"] | ""));
      unlock(ms);
    } else if (!strcmp(c, "reset_lockout")) {
      Serial.println("[CMD] Go khoa tam");
      tries = 0;
      if (state == LOCKOUT) setState(WAIT_CARD);
    }
  }
}

void connectWifi() {
  drawScreen("WIFI", "Dang ket noi...", WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASS, 6);
  unsigned long t0 = millis();
  while (!wifiOk() && millis() - t0 < 10000) delay(250);
  if (wifiOk())
    Serial.printf("[WIFI] OK, IP %s\n", WiFi.localIP().toString().c_str());
  else
    Serial.println("[WIFI] That bai -> khong the xac thuc (can mang)");
}

bool pressed(uint8_t pin) { return digitalRead(pin) == LOW; }

void setup() {
  Serial.begin(115200);
  pinMode(PIN_RELAY, OUTPUT);
  pinMode(PIN_DOOR, INPUT_PULLUP);
  pinMode(PIN_EXIT, INPUT_PULLUP);
  Wire.begin(PIN_SDA, PIN_SCL);
  if (!oled.begin(SSD1306_SWITCHCAPVCC, 0x3C)) Serial.println("OLED khong tim thay");
  connectWifi();
  setState(WAIT_CARD);
  sendHeartbeat();
}

void loop() {
  doorPoll();                       // ca khi dang khoa tam: cay cua luc nao cung phai bao
  unsigned long now = millis();

  if (now - lastHeartbeat >= HEARTBEAT_MS) {
    lastHeartbeat = now;
    sendHeartbeat();
  }

  if (state == UNLOCKED && now - stateSince >= unlockMs) setState(WAIT_CARD);

  if (state == LOCKOUT) {
    if (now - stateSince >= LOCKOUT_MS) {
      setState(WAIT_CARD);
    } else {
      char buf[24];
      snprintf(buf, sizeof(buf), "Cho %lus", (LOCKOUT_MS - (now - stateSince)) / 1000 + 1);
      drawScreen("BI KHOA", buf);
    }
    return;
  }

  if (state == WAIT_CARD || state == WAIT_FACE || state == WAIT_PIN) {
    if (pressed(PIN_EXIT)) {
      Serial.println("[EXIT] Nut mo cua trong");
      String out;
      httpCall(true, "/api/v1/access/exit", String("{\"device_id\":\"") + DEVICE_ID + "\"}", out, 1000);
      unlock(UNLOCK_MS);
      return;
    }
  }

  if (state == WAIT_CARD) {
    char k = keypad.getKey();
    if (!k) return;
    if (k == '*') {
      cardInput = "";
    } else if (k == '#') {
      if (cardInput.length() == 0) return;
      String uid = cardInput;
      submitCard(uid);
      return;
    } else if (cardInput.length() < CARD_LEN) {
      cardInput += k;
    }
    showState();
  } else if (state == WAIT_PIN) {
    if (now - stateSince >= PIN_TIMEOUT_MS) {
      Serial.println("[PIN] Het thoi gian nhap PIN");
      drawScreen("HET GIO", "Chua nhap PIN");
      delay(1200);
      setState(WAIT_CARD);
      return;
    }
    char k = keypad.getKey();
    if (k >= '0' && k <= '9') {
      if (pinInput.length() < PIN_MAX_LEN) pinInput += k;
      showState();
    } else if (k == '*') {
      pinInput = "";
      showState();
    } else if (k == '#') {
      if (pinInput.length() >= 4) submitPin();
      else drawScreen("NHAP PIN", "Can 4-8 chu so", "");
      return;
    }
    static unsigned long lastPinDraw = 0;
    if (now - lastPinDraw >= 1000) {        // dem nguoc tren OLED
      lastPinDraw = now;
      showState();
    }
  } else if (state == WAIT_FACE) {
    if (now - stateSince >= FACE_TIMEOUT_MS) {
      Serial.println("[AUTH] Het thoi gian quet mat");
      setState(WAIT_CARD);
      return;
    }
    if (now - lastPoll >= POLL_MS) {
      lastPoll = now;
      pollSession();
    }
  }
}
