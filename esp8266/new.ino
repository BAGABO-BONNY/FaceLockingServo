#include <ESP8266WiFi.h>
#include <PubSubClient.h>
#include <Servo.h>

// Legacy sketch — prefer esp8266/vision_servo/vision_servo.ino
// Set credentials here locally only; do not commit real passwords.

const char* ssid = "YOUR_WIFI_SSID";
const char* password = "YOUR_WIFI_PASSWORD";
const char* mqtt_server = "localhost";
const int mqtt_port = 1883;
const char* client_id = "esp8266_team213";
const char* topic_movement = "vision/team213/movement";
const char* topic_heartbeat = "vision/team213/heartbeat";

Servo myServo;
const int servoPin = D5;
int currentAngle = 90;

bool isSearching = true;
unsigned long lastSweepTime = 0;
int sweepStep = 2;

unsigned long lastFaceDetectTime = 0;
const unsigned long FACE_TIMEOUT = 2000;

WiFiClient espClient;
PubSubClient client(espClient);

void setup_wifi() {
  delay(10);
  Serial.println("\nConnecting to WiFi...");
  WiFi.mode(WIFI_STA);
  WiFi.begin(ssid, password);
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println("\nWiFi connected");
}

void moveServo(int delta) {
  currentAngle += delta;
  if (currentAngle < 0) currentAngle = 0;
  if (currentAngle > 180) currentAngle = 180;
  myServo.write(currentAngle);
}

void callback(char* topic, byte* payload, unsigned int length) {
  String message = "";
  for (int i = 0; i < length; i++) {
    message += (char)payload[i];
  }

  if (message.indexOf("MOVE_LEFT") >= 0) {
    isSearching = false;
    lastFaceDetectTime = millis();
    moveServo(-3);
  } else if (message.indexOf("MOVE_RIGHT") >= 0) {
    isSearching = false;
    lastFaceDetectTime = millis();
    moveServo(3);
  } else if (message.indexOf("CENTERED") >= 0) {
    isSearching = false;
    lastFaceDetectTime = millis();
  } else if (message.indexOf("NO_FACE") >= 0) {
    isSearching = true;
  }
}

void reconnect() {
  while (!client.connected()) {
    Serial.print("Attempting MQTT connection...");
    if (client.connect(client_id)) {
      Serial.println("Connected!");
      client.subscribe(topic_movement);
    } else {
      Serial.print("failed, rc=");
      Serial.print(client.state());
      Serial.println(" trying again in 5s");
      delay(5000);
    }
  }
}

void setup() {
  Serial.begin(115200);
  myServo.attach(servoPin);
  myServo.write(currentAngle);

  setup_wifi();
  client.setServer(mqtt_server, mqtt_port);
  client.setCallback(callback);
}

void loop() {
  if (!client.connected()) {
    reconnect();
  }
  client.loop();

  unsigned long now = millis();

  if (!isSearching && (now - lastFaceDetectTime > FACE_TIMEOUT)) {
    Serial.println("Face lost! Watchdog triggered. Starting search...");
    isSearching = true;
  }

  if (isSearching) {
    if (now - lastSweepTime > 30) {
      lastSweepTime = now;
      currentAngle += sweepStep;

      if (currentAngle >= 180) {
        currentAngle = 180;
        sweepStep = -2;
      } else if (currentAngle <= 0) {
        currentAngle = 0;
        sweepStep = 2;
      }
      myServo.write(currentAngle);
    }
  }

  static unsigned long lastHeartbeat = 0;
  if (now - lastHeartbeat > 5000) {
    lastHeartbeat = now;
    String heartbeat = "{\"node\": \"esp8266\", \"status\": \"ONLINE\"}";
    client.publish(topic_heartbeat, heartbeat.c_str());
  }
}
