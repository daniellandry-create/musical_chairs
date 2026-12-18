// ----------------------------------------
// Imports
// ----------------------------------------

#include <WiFi.h>
#include <WiFiUdp.h>
#include <ESPmDNS.h>
#include <map>
#include <cstdint>
#include <SPI.h>
#include <Adafruit_BNO08x.h>

// ----------------------------------------
// Data Structures
// ----------------------------------------

// Struct for messages to be sent to the Pi. Must match the Pi's message format in
// src/processing/esp_handler.py, and the drum pads' message in drum_controller.ino.
typedef struct {
  int player; // Which controller sent this: PLAYER_ID (1 = this chair, 2 = the drum pads)
  int lane; // What lane the chair is pointing towards, [-1, 4]
  bool pressed; // Whether the touch sensor is currently pressed or not
  bool event_pressed; // (Event) Whether the touch sensor was just pressed
  bool event_released; // (Event) Whether the touch sensor was just released
  bool facing_back; // Whether the chair faces backwards (past BACK_ZONE_START_DEG). Holding there exits a song.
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

// A vibration made of one or more equal buzzes with gaps between them
typedef struct {
  int buzzes; // How many times the motor runs
  unsigned long buzz_ms; // How long each buzz lasts
  unsigned long gap_ms; // How long the motor rests between buzzes
} VibrationPattern;

// ----------------------------------------
// Global Variables
// ----------------------------------------

WiFiUDP udp;

// Port for ESP32
unsigned int localPort = 9999;

// RPi IP address and port
IPAddress piIP(10, 67, 75, 220);
unsigned int piPort = 8888;

// This controller's player number, sent with every message so the Pi can tell the
// chair (player 1, guitar) from the drum pads (player 2)
const int PLAYER_ID = 1;

// WiFi name
const char *ssid = "yale wireless"; 

//buffer for recieving data from RPi
char packetBuffer[255];

// Pins
const int TOUCH_PIN = 7;
const int RIGHT_VIBRATION_PIN = 4; // Driven high to run the right vibration motor, which buzzes for hits
const int LEFT_VIBRATION_PIN = 5; // Driven high to run the left vibration motor, which buzzes on each lane change

// IMU pins (BNO08x over SPI)
//   VCC, PS0, PS1 -> 3V3     (PS0 = PS1 = high selects SPI)
//   GND           -> GND
//   RST           -> GPIO 9
//   INT           -> GPIO 10
//   CS            -> GPIO 11 ONLY. Do not also connect it to GND.
//   ADD           -> GPIO 12 (MOSI: ESP32 to IMU)
//   SDA           -> GPIO 13 (MISO: IMU to ESP32)
//   SCL           -> GPIO 14 (SPI clock)
const int IMU_RST_PIN = 9;
const int IMU_INT_PIN = 10;
const int IMU_CS_PIN = 11;
const int IMU_MOSI_PIN = 12;
const int IMU_MISO_PIN = 13;
const int IMU_SCK_PIN = 14;

// Vibration patterns for each hit type (a miss doesn't vibrate)
const VibrationPattern NICE_VIBRATION = {1, 100, 0}; // One short buzz
const VibrationPattern GREAT_VIBRATION = {2, 100, 100}; // Two short buzzes
const VibrationPattern PERFECT_VIBRATION = {1, 400, 0}; // One long buzz

// Hit vibration state (the right motor)
const VibrationPattern *vibration = nullptr; // Pattern being played, or nullptr if the motor is idle
int buzzesLeft = 0; // Buzzes still to finish in the pattern, including the current one
bool motorOn = false;
unsigned long vibrationStepStart = 0; // When the current buzz or gap started

// Lane change buzz (the left motor): a quick buzz each time the chair turns to a different lane
const unsigned long LANE_CHANGE_BUZZ_MS = 150;
int lastBuzzedLane = LANE_NONE; // Lane at the last lane change buzz
bool laneBuzzOn = false;
unsigned long laneBuzzStart = 0; // When the current lane change buzz started

// Touch sensor configuration
const unsigned long TOUCH_DEBOUNCE_MS = 10;
const int TOUCH_ACTIVE_STATE = HIGH;

// Holding the touch sensor this long sets the current direction as yaw 0 (calibration)
const unsigned long CALIBRATION_HOLD_MS = 10000;

// Touch sensor state
volatile bool touchInterruptPending = false;
bool touchDebouncing = false;
bool touchPressed = false;
unsigned long lastTouchChange = 0;
unsigned long touchPressStart = 0; // When the current press started
bool calibratedThisPress = false; // So a long hold only calibrates once

// IMU configuration
const uint32_t IMU_REPORT_INTERVAL_US = 20000; // Sensor updates at 50 Hz
const unsigned long STATUS_PRINT_INTERVAL_MS = 2000; // How often to print the yaw and lane

// How often to resend the lane and touch state when nothing has changed, so the game
// recovers if a message is lost (UDP doesn't resend dropped packets)
const unsigned long STATE_RESEND_INTERVAL_MS = 500;

// Lane layout in degrees, mirrored around yaw 0 (lane A at positive yaw, lane D at negative yaw).
// Every direction is a lane: lanes A and D wrap around the back and meet at +/-180.
//
//   lane D | lane C | lane B | lane A
//  -180   -25       0       25     180
const float INNER_LANE_WIDTH_DEG = 25.0; // Width of lanes B and C, either side of straight ahead

// Past this angle either side (through 180 at the back), the chair counts as facing backwards.
// During a song the back is its own zone, used to exit. In the menus, lanes A and D still
// wrap all the way around, so the flag is sent alongside the lane rather than replacing it.
const float BACK_ZONE_START_DEG = 90.0;

// True puts lane A at positive yaw. Set to false to number the lanes the other way (lane A at negative yaw).
const bool REVERSE_LANES = true;

// IMU state
Adafruit_BNO08x imu(IMU_RST_PIN);
float rawYaw = 0; // Yaw reported by the IMU, in degrees
float yawOffset = 0; // Raw yaw that counts as 0, set by calibration
float yaw = 0; // Calibrated yaw, in degrees (-180, 180]
Lane currentLane = LANE_NONE; // Lane the chair is pointing towards
bool facingBack = false; // Whether the chair faces backwards
uint32_t imuEventCount = 0; // IMU reports received since the last status print

// What was last sent to the Pi
int lastSentLane = LANE_NONE;
bool lastSentFacingBack = false;
unsigned long lastSendTime = 0;

// ----------------------------------------
// Helper Functions
// ----------------------------------------

// Sends a message to the RPi
void sendMessage(ESP32Message *msg) {
  udp.beginPacket(piIP, piPort);
  udp.write((const uint8_t*)msg, sizeof(ESP32Message));
  udp.endPacket();
  Serial.println("Sent message");

  lastSentLane = msg->lane;
  lastSentFacingBack = msg->facing_back;
  lastSendTime = millis();
}

// Wraps an angle into the range (-180, 180] degrees
float wrapDegrees(float deg) {
  while (deg > 180) deg -= 360;
  while (deg <= -180) deg += 360;
  return deg;
}

// Prints a message forever, so it is visible whenever the serial monitor is opened.
// Only used during setup(), when the controller can't work without the IMU.
void stopWithError(const char *message) {
  while (true) {
    Serial.println(message);
    delay(2000);
  }
}

// ---- IMU setup ----

// CS should float high through the pull-up. If it reads low, it is grounded,
// and driving it high would short the GPIO.
bool imuCsIsFree() {
  pinMode(IMU_CS_PIN, INPUT_PULLUP);
  delay(10);
  return digitalRead(IMU_CS_PIN) == HIGH;
}

// After a reset, the IMU pulls INT low once it has booted
bool imuIntRespondsToReset() {
  pinMode(IMU_INT_PIN, INPUT_PULLUP);
  pinMode(IMU_RST_PIN, OUTPUT);
  digitalWrite(IMU_RST_PIN, LOW);
  delay(10);
  digitalWrite(IMU_RST_PIN, HIGH);

  unsigned long start = millis();
  while (millis() - start < 1000) {
    if (digitalRead(IMU_INT_PIN) == LOW) return true;
  }
  return false;
}

// Asks the IMU for orientation reports. The game rotation vector doesn't use the
// magnetometer, so nearby metal and motors don't pull the yaw around.
bool enableImuReports() {
  return imu.enableReport(SH2_GAME_ROTATION_VECTOR, IMU_REPORT_INTERVAL_US);
}

// Connects to the IMU, stopping with an error message if it can't
void setupImu() {
  Serial.println("[IMU 1/4] Checking CS is not grounded...");
  if (!imuCsIsFree())
    stopWithError("FAIL: CS (GPIO 11) reads low. Remove the wire from CS to GND.");
  digitalWrite(IMU_CS_PIN, HIGH);
  pinMode(IMU_CS_PIN, OUTPUT);

  Serial.println("[IMU 2/4] Resetting IMU and waiting for INT...");
  if (!imuIntRespondsToReset())
    stopWithError("FAIL: INT never went low. Check VCC, GND, INT (10) and RST (9).");

  // The library waits here with no timeout if the data wires are wrong
  Serial.println("[IMU 3/4] Starting SPI... (if it stops here, check SCL to 14, "
                 "SDA to 13, ADD to 12, and PS0/PS1 to 3V3)");
  SPI.begin(IMU_SCK_PIN, IMU_MISO_PIN, IMU_MOSI_PIN);
  if (!imu.begin_SPI(IMU_CS_PIN, IMU_INT_PIN, &SPI))
    stopWithError("FAIL: no SPI reply. Check the wires listed above.");

  Serial.println("[IMU 4/4] Enabling sensor reports...");
  if (!enableImuReports()) stopWithError("FAIL: could not enable sensor reports.");

  imu.wasReset(); // Clear the flag set by the startup reset
  Serial.println("IMU is working");
}

// ---- IMU readings ----

// The IMU forgets its settings if it resets on its own, e.g. from a loose power wire
void checkImuReset() {
  if (!imu.wasReset()) {
    return;
  }

  Serial.println("IMU reset itself, re-enabling reports. Hold the touch sensor to recalibrate.");
  if (!enableImuReports()) Serial.println("Could not re-enable IMU reports");
}

// Converts an orientation quaternion into yaw (rotation around the vertical axis), in degrees
float quaternionToYaw(float w, float x, float y, float z) {
  return degrees(atan2f(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)));
}

// Works out the lane from the yaw
Lane laneForYaw(float yawDeg) {
  float angle = REVERSE_LANES ? -yawDeg : yawDeg;

  if (fabsf(angle) < INNER_LANE_WIDTH_DEG) return angle > 0 ? LANE_C : LANE_B;
  return angle > 0 ? LANE_D : LANE_A;
}

// Reads the newest IMU report, if there is one, and updates the yaw and lane
void updateYawAndLane() {
  sh2_SensorValue_t event = {};
  if (!imu.getSensorEvent(&event) || event.sensorId != SH2_GAME_ROTATION_VECTOR) {
    return;
  }

  imuEventCount++;

  rawYaw = quaternionToYaw(event.un.gameRotationVector.real,
                           event.un.gameRotationVector.i,
                           event.un.gameRotationVector.j,
                           event.un.gameRotationVector.k);
  yaw = wrapDegrees(rawYaw - yawOffset);
  currentLane = laneForYaw(yaw);
  facingBack = fabsf(yaw) > BACK_ZONE_START_DEG;
}

// Makes the direction the chair is facing now count as yaw 0
void calibrateYaw() {
  yawOffset = rawYaw;
  yaw = 0;
  currentLane = laneForYaw(yaw);
  facingBack = false;
  Serial.println("Calibrated: yaw set to 0");
}

// Prints the yaw and lane every few seconds, for debugging
void printStatus() {
  static unsigned long lastPrint = 0;
  if (millis() - lastPrint < STATUS_PRINT_INTERVAL_MS) {
    return;
  }
  lastPrint = millis();

  if (imuEventCount == 0) {
    Serial.println("No data from the IMU since the last print");
  } else if (currentLane == LANE_NONE) {
    Serial.printf("Yaw: %6.1f deg | Lane: NONE\n", yaw);
  } else {
    Serial.printf("Yaw: %6.1f deg | Lane: %c%s\n", yaw, 'A' + currentLane, facingBack ? " (facing back)" : "");
  }
  imuEventCount = 0;
}

// ---- Touch sensor ----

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

  // Start timing the press, for the calibration hold
  if (pressed) {
    touchPressStart = millis();
    calibratedThisPress = false;
  }

  // Send the corresponding press or release event
  ESP32Message msg = {
    PLAYER_ID,
    currentLane,
    pressed,
    pressed,
    !pressed,
    facingBack,
  };

  sendMessage(&msg);
}

// Tells the Pi which lane the chair points at (and whether it faces backwards) when that changes, and resends the current
// state every STATE_RESEND_INTERVAL_MS. These messages carry no press or release event,
// so the game uses them only to show which lane is pointed at, not for scoring.
void sendLaneUpdate() {
  if (currentLane == lastSentLane && facingBack == lastSentFacingBack &&
      millis() - lastSendTime < STATE_RESEND_INTERVAL_MS) {
    return;
  }

  ESP32Message msg = {
    PLAYER_ID,
    currentLane,
    touchPressed,
    false,
    false,
    facingBack,
  };

  sendMessage(&msg);
}

// Gives a quick buzz on the left motor whenever the chair turns to a different lane, and
// ends the buzz after LANE_CHANGE_BUZZ_MS. No buzz for the first lane after power-on.
void updateLaneChangeBuzz() {
  if (currentLane != lastBuzzedLane) {
    if (lastBuzzedLane != LANE_NONE && currentLane != LANE_NONE) {
      digitalWrite(LEFT_VIBRATION_PIN, HIGH);
      laneBuzzOn = true;
      laneBuzzStart = millis();
    }
    lastBuzzedLane = currentLane;
  }

  if (laneBuzzOn && millis() - laneBuzzStart >= LANE_CHANGE_BUZZ_MS) {
    digitalWrite(LEFT_VIBRATION_PIN, LOW);
    laneBuzzOn = false;
  }
}

// Calibrates the yaw once the touch sensor has been held for CALIBRATION_HOLD_MS
void checkCalibrationHold() {
  if (!touchPressed || calibratedThisPress ||
      millis() - touchPressStart < CALIBRATION_HOLD_MS) {
    return;
  }

  calibratedThisPress = true;
  calibrateYaw();
}

// ---- Messages from the Pi ----

// Turns the hit motor on or off, and notes when that step of the pattern started
void setMotor(bool on) {
  digitalWrite(RIGHT_VIBRATION_PIN, on ? HIGH : LOW);
  motorOn = on;
  vibrationStepStart = millis();
}

// Starts playing a vibration pattern, replacing any pattern already playing
void startVibration(const VibrationPattern *pattern) {
  vibration = pattern;
  buzzesLeft = pattern->buzzes;
  setMotor(true);
}

// Steps through the playing pattern: ends each buzz after buzz_ms, and starts the
// next one after gap_ms, until every buzz has played
void updateVibration() {
  if (vibration == nullptr) {
    return;
  }

  unsigned long elapsed = millis() - vibrationStepStart;

  if (motorOn && elapsed >= vibration->buzz_ms) {
    setMotor(false);
    buzzesLeft--;
    if (buzzesLeft == 0) {
      vibration = nullptr; // Pattern finished
    }
  } else if (!motorOn && elapsed >= vibration->gap_ms) {
    setMotor(true);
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

// Reads any message from the Pi without waiting. The Pi replies to each scored press
// or release with how well it was timed, which plays that hit type's vibration pattern.
void receivePiMessages() {
  // parsePacket() returns 0 straight away when nothing has arrived
  while (udp.parsePacket() > 0) {
    PiMessage msg;
    int length = udp.read((uint8_t*)&msg, sizeof(PiMessage));

    // Ignore anything that isn't a whole message
    if (length != sizeof(PiMessage)) {
      continue;
    }

    const VibrationPattern *pattern = vibrationFor(msg.buzz_type);
    if (pattern != nullptr) {
      startVibration(pattern);
    }
  }
}

// ----------------------------------------
// setup() and loop()
// ----------------------------------------

void setup() {
  // Configure pin modes
  pinMode(TOUCH_PIN, INPUT);
  pinMode(RIGHT_VIBRATION_PIN, OUTPUT);
  digitalWrite(RIGHT_VIBRATION_PIN, LOW); // Hit motor off until a hit
  pinMode(LEFT_VIBRATION_PIN, OUTPUT);
  digitalWrite(LEFT_VIBRATION_PIN, LOW); // Lane change motor off until the chair turns

  // Initialize serial communication at 9600 baud
  Serial.begin(9600);

  // Connect to the IMU
  setupImu();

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
  // Track which lane the chair is pointing at, with a quick buzz on the left motor at each change
  checkImuReset();
  updateYawAndLane();
  updateLaneChangeBuzz();

  // Send presses and releases, and calibrate on a long hold
  processTouch();
  checkCalibrationHold();

  // Tell the Pi when the chair turns to a new lane
  sendLaneUpdate();

  // Vibrate the right motor on a hit: once for nice, twice for great, long for perfect
  receivePiMessages();
  updateVibration();

  printStatus();
}