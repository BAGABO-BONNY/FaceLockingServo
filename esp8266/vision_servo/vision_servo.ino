// BENAX Bonny Face-Servo — ESP8266 MQTT servo controller
// Remove USE_US_TIMER — it breaks ESP8266 Servo timing.
//
// Wiring:
//   signal (yellow/orange) -> D5 (GPIO14)
//   power  (red)           -> VIN (5V)
//   ground (brown/black)   -> GND (common with ESP8266)
//
// Commands (MQTT topic below, or typed in Serial Monitor @115200):
//   LEFT / RIGHT   -> pan toward that side (1 deg per tick)
//   CENTER         -> speaker centered: hold current angle (stop)
//   SEARCH / SCAN  -> sweep 0..180 until the speaker is found
//   IDLE / HOLD    -> hold current angle

#include <ESP8266WiFi.h>
#include <PubSubClient.h>
#include <Servo.h>

// Wi-Fi settings
const char* WIFI_SSID = "EdNet";
const char* WIFI_PASSWORD = "Huawei@123";
// MQTT settings
const char* MQTT_SERVER = "157.173.101.159";
const uint16_t MQTT_PORT = 1883;
const char* MQTT_TOPIC = "vision/Bonny/ne/servo";
const char* MQTT_CLIENT_ID = "teamalpha-face-servo";

// Servo configuration
const uint8_t SERVO_PIN = 14; // D5
const int SERVO_MIN_ANGLE = 0;
const int SERVO_MAX_ANGLE = 180;
const int SERVO_CENTER_ANGLE = 90;
const int TRACK_STEP = 1;
// Sweep speed = SEARCH_STEP / SEARCH_INTERVAL_MS. 2 deg / 60 ms ~= 33 deg/s
// (full 0-180 pass in ~5.5 s). Don't push much higher: the face must stay in
// the camera FOV long enough for recognition + the MQTT stop to arrive.
const int SEARCH_STEP = 2;
const unsigned long TRACK_INTERVAL_MS = 80;
const unsigned long SEARCH_INTERVAL_MS = 60;
const unsigned long COMMAND_TIMEOUT_MS = 2500;
// LEFT/RIGHT only step while commands are fresh. The vision node streams at
// ~20 Hz, so if nothing arrived for this long the command is stale and the
// servo must hold instead of marching on (it used to run up to 2.5 s blind,
// driving right past the face it had just found).
const unsigned long TRACK_AUTHORITY_MS = 500;
const bool ENABLE_SEARCH_SWEEP = true; // Sweep while searching for the locked face.

const bool REVERSE_SERVO = true;

enum MovementCommand {
  CMD_IDLE,
  CMD_LEFT,
  CMD_RIGHT,
  CMD_CENTER,
  CMD_SEARCH
};

WiFiClient wifiClient;
PubSubClient mqttClient(wifiClient);
Servo panServo;

MovementCommand currentCommand = CMD_IDLE;
int servoAngle = SERVO_CENTER_ANGLE;
int sweepDirection = 1;
unsigned long lastMoveAt = 0;
unsigned long lastReconnectAttempt = 0;
unsigned long lastCommandAt = 0;

// --- Core Logic ---

void setServoAngle(int angle) {
  angle = constrain(angle, SERVO_MIN_ANGLE, SERVO_MAX_ANGLE);
  servoAngle = angle;
  panServo.write(servoAngle);
}

void applyTrackingStep(int logicalDirection) {
  int direction = REVERSE_SERVO ? -logicalDirection : logicalDirection;
  setServoAngle(servoAngle + (direction * TRACK_STEP));
}

MovementCommand parseCommand(String message) {
  message.trim();
  message.toUpperCase();

  // Strip "CMD_" prefix if the user types it in Serial
  if (message.startsWith("CMD_")) {
    message = message.substring(4);
  }

  if (message == "LEFT" || message == "MOVE_LEFT" || message == "MOVED_LEFT") return CMD_LEFT;
  if (message == "RIGHT" || message == "MOVE_RIGHT" || message == "MOVED_RIGHT") return CMD_RIGHT;
  if (message == "CENTER" || message == "CENTERED" || message == "LOCK"
      || message == "STOPPED" || message == "STOP") return CMD_CENTER;
  if (message == "SEARCH" || message == "SCAN"
      || message.startsWith("SCAN:")) return CMD_SEARCH;
  return CMD_IDLE; // IDLE / HOLD / OUT_OF_FRAME / unknown -> hold position
}

// --- Inputs (MQTT & Serial) ---

void mqttCallback(char* topic, byte* payload, unsigned int length) {
  String message = "";
  for (unsigned int i = 0; i < length; i++) {
    message += (char)payload[i];
  }

  MovementCommand newCmd = parseCommand(message);
  currentCommand = newCmd;
  lastCommandAt = millis();

  Serial.print("[MQTT] Received: ");
  Serial.println(message);
}

void handleSerial() {
  if (Serial.available() > 0) {
    String input = Serial.readStringUntil('\n');
    MovementCommand newCmd = parseCommand(input);

    // Only update if it's a valid movement command to avoid accidental idles
    if (newCmd != CMD_IDLE || input.indexOf("IDLE") >= 0) {
      currentCommand = newCmd;
      lastCommandAt = millis();
      Serial.print("[SERIAL] Executing: ");
      Serial.println(input);
    }
  }
}

// --- Networking ---

void connectWiFi() {
  if (WiFi.status() == WL_CONNECTED) return;

  Serial.print("[WiFi] Connecting");
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 10000) {
    delay(500);
    Serial.print(".");
  }

  if (WiFi.status() == WL_CONNECTED) {
    Serial.println("\n[WiFi] Connected");
  } else {
    Serial.println("\n[WiFi] Failed");
  }
}

bool connectMqtt() {
  if (mqttClient.connected()) return true;

  if (millis() - lastReconnectAttempt < 5000) return false;
  lastReconnectAttempt = millis();

  Serial.print("[MQTT] Connecting...");
  if (!mqttClient.connect(MQTT_CLIENT_ID)) {
    Serial.print(" Failed, rc=");
    Serial.println(mqttClient.state());
    return false;
  }

  Serial.println(" Connected");
  mqttClient.subscribe(MQTT_TOPIC);
  Serial.print("[MQTT] Subscribed: ");
  Serial.println(MQTT_TOPIC);
  return true;
}

// --- Servo Handling ---

void handleServo() {
  unsigned long now = millis();

  // Auto-idle if no command received within timeout
  if ((now - lastCommandAt) > COMMAND_TIMEOUT_MS) {
    currentCommand = CMD_IDLE;
  }

  if (currentCommand == CMD_CENTER) {
    // Hold current angle — stop sweep/track without jumping to a fixed position.
    currentCommand = CMD_IDLE;
    return;
  }

  if (currentCommand == CMD_SEARCH) {
    if (!ENABLE_SEARCH_SWEEP) {
      currentCommand = CMD_IDLE;
      return;
    }
    if (now - lastMoveAt < SEARCH_INTERVAL_MS) return;
    lastMoveAt = now;

    setServoAngle(servoAngle + (sweepDirection * SEARCH_STEP));
    if (servoAngle >= SERVO_MAX_ANGLE) sweepDirection = -1;
    if (servoAngle <= SERVO_MIN_ANGLE) sweepDirection = 1;
    return;
  }

  // Tracking Logic (LEFT/RIGHT)
  if ((now - lastCommandAt) > TRACK_AUTHORITY_MS) return; // stale -> hold
  if (now - lastMoveAt < TRACK_INTERVAL_MS) return;
  lastMoveAt = now;

  if (currentCommand == CMD_LEFT) applyTrackingStep(-1);
  else if (currentCommand == CMD_RIGHT) applyTrackingStep(1);
}

// --- Main ---

void setup() {
  Serial.begin(115200);
  delay(10);
  Serial.println("\n[SYS] BENAX Bonny Face-Servo Initializing...");

  panServo.attach(SERVO_PIN);
  setServoAngle(SERVO_CENTER_ANGLE);

  mqttClient.setServer(MQTT_SERVER, MQTT_PORT);
  mqttClient.setCallback(mqttCallback);

  connectWiFi();
  lastCommandAt = millis();
}

void loop() {
  // Ensure connectivity
  if (WiFi.status() != WL_CONNECTED) connectWiFi();
  if (!mqttClient.connected()) connectMqtt();

  mqttClient.loop();
  handleSerial(); // Listen for Serial Monitor commands
  handleServo();

  yield();
}
