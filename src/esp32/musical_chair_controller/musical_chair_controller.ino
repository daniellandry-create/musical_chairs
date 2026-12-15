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

// ----------------------------------------
// Helper Functions
// ----------------------------------------

void sendMessage(ESP32Message *msg) {
  udp.beginPacket(piIP, piPort);
  udp.write((const uint8_t*)msg, sizeof(ESP32Message));
  udp.endPacket();
}

// ----------------------------------------
// setup() and loop()
// ----------------------------------------

void setup() {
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
}

void loop() {
  ESP32Message msg = {
    LANE_C,
    true,
    true,
    false,
  };

  sendMessage(&msg);
  Serial.println("Sent message");
  delay(500);

  msg.pressed = false;
  msg.event_pressed = false;
  msg.event_released = true;

  sendMessage(&msg);
  Serial.println("Sent message");
  delay(500);
}