// Drum pads controller (player 2, the drums).
//
// Two capacitive touch sensors, one per drum lane: the left pad plays the left lane and the
// right pad plays the right lane. Each pad has its own vibration motor. There is no IMU (the
// drummer doesn't turn). Every press and release is sent to the Pi straight away, and a
// heartbeat every HEARTBEAT_INTERVAL_MS tells the game the pads are connected. The Pi replies
// to each scored hit, and the motor of the pad that was hit buzzes with the hit's pattern.
//
// Wiring (touch sensor modules with a digital output, like the chair's):
//   Left pad OUT    -> GPIO 7  (LEFT_PAD_PIN)
//   Right pad OUT   -> GPIO 8  (RIGHT_PAD_PIN)
//   Both pads VCC   -> 3V3
//   Both pads GND   -> GND
//   Left motor IN   -> GPIO 4  (LEFT_MOTOR_PIN)
//   Right motor IN  -> GPIO 5  (RIGHT_MOTOR_PIN)
// The motor pins are driven HIGH to run a motor, the same as the chair's VIBRATION_PIN.
// Drive each motor through a transistor or driver module, as on the chair: a GPIO pin
// can't power a motor directly.
// Any free GPIO pins work: change the pin constants below to match the wiring.

// ----------------------------------------
// Imports
// ----------------------------------------

#include <WiFi.h>
#include <WiFiUdp.h>

// ----------------------------------------
// Data Structures
// ----------------------------------------

// Struct for messages to be sent to the Pi. Same layout as the chair's message
// (musical_chair_controller.ino), so the Pi reads both the same way (src/processing/esp_handler.py).
typedef struct {
  int player; // Which controller sent this: PLAYER_ID (2 = these drum pads)
  int lane; // The pad pressed or released (PAD_LEFT or PAD_RIGHT), or PAD_NONE for a heartbeat
  bool pressed; // Whether that pad is currently pressed
  bool event_pressed; // (Event) Whether that pad was just pressed
  bool event_released; // (Event) Whether that pad was just released
  bool facing_back; // Only used by the chair. Always false here.
} ESP32Message;

// Struct for messages received from the Pi. Same layout as the chair's.
typedef struct {
  int buzz_location; // Which pad's motor should buzz (BuzzLocation)
  int buzz_type; // What type of buzz should be played (BuzzType)
} PiMessage;

// The drum lanes, left to right
enum Pad {
  PAD_NONE = -1, // -1: a heartbeat, not about either pad
  PAD_LEFT, // 0
  PAD_RIGHT, // 1
};

// Enum for buzz types (the same as the chair's)
enum BuzzType {
  NICE, // 0
  GREAT, // 1
  PERFECT, // 2
  MISS, // 3
};

// Enum for buzz locations. Must match BuzzLocation in src/shared/models.py.
enum BuzzLocation {
  LEFT_PAD = 3, // 3
  RIGHT_PAD, // 4
};

// A vibration made of one or more equal buzzes with gaps between them
typedef struct {
  int buzzes; // How many times the motor runs
  unsigned long buzz_ms; // How long each buzz lasts
  unsigned long gap_ms; // How long the motor rests between buzzes
} VibrationPattern;

// One pad's touch sensor, with its debouncing state
typedef struct {
  int pin;
  bool pressed; // Debounced state, as last sent to the Pi
  bool lastReading; // Raw reading on the last loop
  unsigned long lastReadingChange; // When the raw reading last changed
} PadSensor;

// One pad's vibration motor, with the pattern it is playing
typedef struct {
  int pin;
  const VibrationPattern *vibration; // Pattern being played, or nullptr if the motor is idle
  int buzzesLeft; // Buzzes still to finish in the pattern, including the current one
  bool on;
  unsigned long stepStart; // When the current buzz or gap started
} Motor;

// ----------------------------------------
// Global Variables
// ----------------------------------------

WiFiUDP udp;

// Port for ESP32
unsigned int localPort = 9999;

// RPi IP address and port (the same as in the chair's controller)
IPAddress piIP(10, 66, 126, 124);
unsigned int piPort = 8888;

// WiFi name
const char *ssid = "yale wireless";

// This controller's player number, sent with every message so the Pi can tell the
// drum pads (player 2) from the chair (player 1)
const int PLAYER_ID = 2;

// Pins
const int LEFT_PAD_PIN = 6;
const int RIGHT_PAD_PIN = 7;
const int LEFT_MOTOR_PIN = 5; // Driven high to run the left pad's vibration motor
const int RIGHT_MOTOR_PIN = 4; // Driven high to run the right pad's vibration motor

// Touch sensor configuration
const unsigned long TOUCH_DEBOUNCE_MS = 10; // A reading must hold this long to count
const int TOUCH_ACTIVE_STATE = HIGH;

// How often to tell the Pi the pads are still connected, when nothing else is sent
const unsigned long HEARTBEAT_INTERVAL_MS = 500;

// Vibration patterns for each hit type (a miss doesn't vibrate). The same as the chair's.
const VibrationPattern NICE_VIBRATION = {1, 100, 0}; // One short buzz
const VibrationPattern GREAT_VIBRATION = {2, 100, 100}; // Two short buzzes
const VibrationPattern PERFECT_VIBRATION = {1, 400, 0}; // One long buzz

PadSensor pads[] = {
  {LEFT_PAD_PIN, false, false, 0}, // PAD_LEFT
  {RIGHT_PAD_PIN, false, false, 0}, // PAD_RIGHT
};
const int NUM_PADS = sizeof(pads) / sizeof(pads[0]);

// Each pad's motor, in the same order as pads
Motor motors[] = {
  {LEFT_MOTOR_PIN, nullptr, 0, false, 0}, // PAD_LEFT
  {RIGHT_MOTOR_PIN, nullptr, 0, false, 0}, // PAD_RIGHT
};

unsigned long lastSendTime = 0;

// ----------------------------------------
// Helper Functions
// ----------------------------------------

// ---- Messages to the Pi ----

// Sends a message to the RPi
void sendMessage(ESP32Message *msg) {
  udp.beginPacket(piIP, piPort);
  udp.write((const uint8_t*)msg, sizeof(ESP32Message));
  udp.endPacket();

  lastSendTime = millis();
}

bool readPad(const PadSensor &pad) {
  return digitalRead(pad.pin) == TOUCH_ACTIVE_STATE;
}

// Checks one pad, and sends a press or release once its reading has been steady for
// TOUCH_DEBOUNCE_MS. Each pad is debounced on its own, so both can be hit at once.
void processPad(int index) {
  PadSensor &pad = pads[index];
  bool reading = readPad(pad);

  // Restart the debounce timer whenever the reading changes
  if (reading != pad.lastReading) {
    pad.lastReading = reading;
    pad.lastReadingChange = millis();
    return;
  }

  // Wait until the reading has settled, and ignore it if nothing changed
  if (millis() - pad.lastReadingChange < TOUCH_DEBOUNCE_MS || reading == pad.pressed) {
    return;
  }

  pad.pressed = reading;

  ESP32Message msg = {
    PLAYER_ID,
    index,
    reading,
    reading,
    !reading,
    false,
  };
  sendMessage(&msg);

  Serial.printf("%s pad %s\n", index == PAD_LEFT ? "Left" : "Right", reading ? "pressed" : "released");
}

// Lets the Pi know the pads are connected when nothing else has been sent for a while.
// A heartbeat is about neither pad, so the game never scores it.
void sendHeartbeat() {
  if (millis() - lastSendTime < HEARTBEAT_INTERVAL_MS) {
    return;
  }

  ESP32Message msg = {
    PLAYER_ID,
    PAD_NONE,
    false,
    false,
    false,
    false,
  };
  sendMessage(&msg);
}

// ---- Messages from the Pi ----

// Turns a motor on or off, and notes when that step of its pattern started
void setMotor(Motor &motor, bool on) {
  digitalWrite(motor.pin, on ? HIGH : LOW);
  motor.on = on;
  motor.stepStart = millis();
}

// Starts playing a vibration pattern on a motor, replacing any pattern it is already playing
void startVibration(Motor &motor, const VibrationPattern *pattern) {
  motor.vibration = pattern;
  motor.buzzesLeft = pattern->buzzes;
  setMotor(motor, true);
}

// Steps through a motor's pattern: ends each buzz after buzz_ms, and starts the
// next one after gap_ms, until every buzz has played
void updateVibration(Motor &motor) {
  if (motor.vibration == nullptr) {
    return;
  }

  unsigned long elapsed = millis() - motor.stepStart;

  if (motor.on && elapsed >= motor.vibration->buzz_ms) {
    setMotor(motor, false);
    motor.buzzesLeft--;
    if (motor.buzzesLeft == 0) {
      motor.vibration = nullptr; // Pattern finished
    }
  } else if (!motor.on && elapsed >= motor.vibration->gap_ms) {
    setMotor(motor, true);
  }
}

// The vibration pattern for a hit type, or nullptr for one that doesn't vibrate
const VibrationPattern *vibrationFor(int buzzType) {
  switch (buzzType) {
    case NICE: return &NICE_VIBRATION;
    case GREAT: return &GREAT_VIBRATION;
    case PERFECT: return &PERFECT_VIBRATION;
    default: return nullptr; // MISS
  }
}

// The motor for a buzz location, or nullptr for a location that isn't one of the pads
Motor *motorFor(int buzzLocation) {
  switch (buzzLocation) {
    case LEFT_PAD: return &motors[PAD_LEFT];
    case RIGHT_PAD: return &motors[PAD_RIGHT];
    default: return nullptr;
  }
}

// Reads any message from the Pi without waiting. The Pi replies to each scored press
// or release with the pad and how well it was timed, which plays that hit type's
// vibration pattern on that pad's motor.
void receivePiMessages() {
  // parsePacket() returns 0 straight away when nothing has arrived
  while (udp.parsePacket() > 0) {
    PiMessage msg;
    int length = udp.read((uint8_t*)&msg, sizeof(PiMessage));

    // Ignore anything that isn't a whole message
    if (length != sizeof(PiMessage)) {
      continue;
    }

    Motor *motor = motorFor(msg.buzz_location);
    const VibrationPattern *pattern = vibrationFor(msg.buzz_type);
    if (motor != nullptr && pattern != nullptr) {
      startVibration(*motor, pattern);
    }
  }
}

// ----------------------------------------
// setup() and loop()
// ----------------------------------------

void setup() {
  // Configure pin modes
  for (int i = 0; i < NUM_PADS; i++) {
    pinMode(pads[i].pin, INPUT);
    pinMode(motors[i].pin, OUTPUT);
    digitalWrite(motors[i].pin, LOW); // Motors off until a hit
  }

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
  while (WiFi.status() != WL_CONNECTED) {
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

  // Start from the pads' current state, so a pad touched at power-on doesn't send a press
  for (int i = 0; i < NUM_PADS; i++) {
    pads[i].pressed = readPad(pads[i]);
    pads[i].lastReading = pads[i].pressed;
    pads[i].lastReadingChange = millis();
  }
}

void loop() {
  // Send presses and releases from both pads
  for (int i = 0; i < NUM_PADS; i++) {
    processPad(i);
  }

  sendHeartbeat();

  // Vibrate the pad that was hit: once for nice, twice for great, long for perfect
  receivePiMessages();
  for (int i = 0; i < NUM_PADS; i++) {
    updateVibration(motors[i]);
  }
}
