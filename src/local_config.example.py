"""
Copy this file to src/local_config.py and set your deployment values.
local_config.py is gitignored and will not be pushed.
"""

# MQTT broker IP or hostname (must match ESP8266 secrets.h)
MQTT_BROKER = "your-mqtt-broker-ip"
DEFAULT_BROKER = MQTT_BROKER

# Optional: override team/topic prefix if needed
# TEAM_ID = "Bonny"
# MQTT_TOPIC = "vision/Bonny/ne/movement"
# TOPIC_SERVO_CMD = "vision/Bonny/ne/servo"
# TOPIC_HEARTBEAT = "vision/Bonny/ne/heartbeat"
