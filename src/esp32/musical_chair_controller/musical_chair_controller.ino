// ----------------------------------------
// Imports
// ----------------------------------------

#include <WiFi.h>
#include <WiFiUdp.h>
#include <ESPmDNS.h>
#include <map>
#include <cstdint>

// ----------------------------------------
// Data Structures
// ----------------------------------------

// Struct for messages to be sent to the Pi
typedef struct {
  int lane; // What lane the chair is pointing towards, [-1, 4]
  bool pressed; // Whether the touch sensor is currently pressed or not
  bool event_pressed; // (Event) Whether the touch sensor was just pressed
  bool event_released; // (Event) Whether the touch sensor was just released
} ESP32Message;

// Struct for messages received from the Pi
typedef struct {
  int buzz_location; // Where a buzz should be played on the chair
  int buzz_type; // What type of buzz should be played
} PiMessage;

// Enum for the lanes
enum Lane {
  LANE_NONE = -1, // -1
  LANE_A, // 0
  LANE_B, // 1
  LANE_C, // 2
  LANE_D, // 3
};

// Enum for buzz types
enum BuzzType {
  NICE, // 0
  GREAT, // 1
  PERFECT, // 2
  MISS, // 3
};

// Enum for buzz locations
enum BuzzLocation {
  LEFT_ARM = 1, // 1
  RIGHT_ARM, // 2
};

// ----------------------------------------
// Global Variables
// ----------------------------------------

WiFiUDP udp;

// Port for ESP32
unsigned int localPort = 9999;

// RPi IP address and port
IPAddress piIP(10, 66, 222, 98);
unsigned int piPort = 8888;

// WiFi name
const char *ssid = "yale wireless"; 

//buffer for recieving data from RPi
char packetBuffer[255];

// Pins
const int TOUCH_PIN = 38;

// Touch sensor configuration
const unsigned long TOUCH_DEBOUNCE_MS = 10;
const int TOUCH_ACTIVE_STATE = HIGH;

// Touch sensor state
volatile bool touchInterruptPending = false;
bool touchDebouncing = false;
bool touchPressed = false;
unsigned long lastTouchChange = 0;

// ----------------------------------------
// Helper Functions
// ----------------------------------------

// Sends a message to the RPi
void sendMessage(ESP32Message *msg) {
  udp.beginPacket(piIP, piPort);
  udp.write((const uint8_t*)msg, sizeof(ESP32Message));
  udp.endPacket();
  Serial.println("Sent message");
}

// Handles interrupts for the touch sensor
void IRAM_ATTR handleTouchInterrupt() {
  touchInterruptPending = true;
}

// Processes and debounces touch sensor events
void processTouch() {
  // Restart the debounce timer whenever the sensor changes
  if (touchInterruptPending) {
    touchInterruptPending = false;
    lastTouchChange = millis();
    touchDebouncing = true;
  }

  // Wait until the sensor has stabilized
  if (!touchDebouncing ||
      millis() - lastTouchChange < TOUCH_DEBOUNCE_MS) {
    return;
  }

  touchDebouncing = false;

  // Read the current state of the touch sensor
  bool pressed = digitalRead(TOUCH_PIN) == TOUCH_ACTIVE_STATE;

  // Ignore changes that did not result in a new state
  if (pressed == touchPressed) {
    return;
  }

  touchPressed = pressed;

  // Send the corresponding press or release event
  ESP32Message msg = {
    LANE_C,
    pressed,
    pressed,
    !pressed,
  };

  sendMessage(&msg);
}

// ----------------------------------------
// setup() and loop()
// ----------------------------------------

void setup() {
  // Configure pin modes
  pinMode(TOUCH_PIN, INPUT);

  // Initialize serial communication at 9600 baud
  Serial.begin(9600);

  // Attempt WiFi connection
  WiFi.disconnect(true); // Erases stored wifi credentials
  WiFi.mode(WIFI_STA); // Accesses wifi as a station
  WiFi.begin(ssid);

  Serial.println("Trying to connect to WiFi");

  unsigned int max_attempts = 40;
  unsigned int attempts = 0;

  // Attempt until connected, resetting WiFi connection every ~20 seconds
  while (WiFi.status() != WL_CONNECTED){
    delay(500);
    Serial.print(".");

    attempts += 1;

    if (attempts > max_attempts) {
      Serial.println("\nReached max attempts. Trying again...");
      WiFi.disconnect(true);
      WiFi.begin(ssid);

      attempts = 0;
    }
  }

  // Create a UDP socket on the ESP32 port
  udp.begin(localPort);
  Serial.printf("\nUDP Client: %s:%i \n", WiFi.localIP().toString().c_str(), localPort);

  // Initialize touch sensor state
  touchPressed = digitalRead(TOUCH_PIN) == TOUCH_ACTIVE_STATE;

  // Attach interrupts
  attachInterrupt(digitalPinToInterrupt(TOUCH_PIN), handleTouchInterrupt, CHANGE);
}

void loop() {
  processTouch();
}