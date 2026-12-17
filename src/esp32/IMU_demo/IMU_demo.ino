// BNO08x yaw and pointing zone over SPI - ESP32-S3-DevKitC-1
//
// IMU pin -> ESP32-S3
//   VCC, PS0, PS1 -> 3V3     (PS0 = PS1 = high selects SPI)
//   GND           -> GND
//   SCL           -> GPIO 12 (SPI clock)
//   SDA           -> GPIO 13 (MISO: IMU to ESP32)
//   ADD           -> GPIO 11 (MOSI: ESP32 to IMU)
//   CS            -> GPIO 10 ONLY. Do not also connect it to GND.
//   INT           -> GPIO 14
//   RST           -> GPIO 15

#include <Arduino.h>
#include <SPI.h>
#include <Wire.h>
#include <Adafruit_BNO08x.h>

constexpr int PIN_CS   = 10;
constexpr int PIN_MOSI = 11;
constexpr int PIN_SCK  = 12;
constexpr int PIN_MISO = 13;
constexpr int PIN_INT  = 14;
constexpr int PIN_RST  = 15;

constexpr uint32_t REPORT_INTERVAL_US = 20000;  // sensor updates at 50 Hz
constexpr uint32_t PRINT_INTERVAL_MS  = 2000;   // print every 2 seconds

// Zone layout in degrees, mirrored around yaw 0:
//
//   NONE | dead | zone 1 | dead | zone 2 | dead | zone 3 | dead | zone 4 | dead | NONE
//      -52.5  -47.5    -27.5  -22.5    -2.5   2.5     22.5   27.5     47.5   52.5
constexpr float ZONE_WIDTH = 20.0f;
constexpr float DEAD_WIDTH = 5.0f;

constexpr float INNER_START = DEAD_WIDTH / 2;            //  2.5: zones 2 and 3 start
constexpr float INNER_END   = INNER_START + ZONE_WIDTH;  // 22.5: zones 2 and 3 end
constexpr float OUTER_START = INNER_END + DEAD_WIDTH;    // 27.5: zones 1 and 4 start
constexpr float OUTER_END   = OUTER_START + ZONE_WIDTH;  // 47.5: zones 1 and 4 end
constexpr float NONE_START  = OUTER_END + DEAD_WIDTH;    // 52.5: NONE starts

// Set to true to number the zones the other way (zone 1 at positive yaw).
constexpr bool REVERSE_ZONES = false;

constexpr int ZONE_NONE = 0;

Adafruit_BNO08x imu(PIN_RST);

// Latest readings
// float ax = 0, ay = 0, az = 0;     // acceleration, m/s^2 (includes gravity)
// float gx = 0, gy = 0, gz = 0;     // rotation rate, degrees/s
// float roll = 0, pitch = 0;        // orientation, degrees
float yaw = 0;                       // orientation, degrees
int zone = ZONE_NONE;                // zone being pointed at
uint32_t eventCount = 0;             // reports received since the last print

// Print a message forever, so it is visible whenever the monitor is opened.
void stopWithError(const char *message) {
  while (true) {
    Serial.println(message);
    delay(2000);
  }
}

// CS should float high through the pull-up. If it reads low, it is grounded,
// and driving it high would short the GPIO.
bool csIsFree() {
  pinMode(PIN_CS, INPUT_PULLUP);
  delay(10);
  return digitalRead(PIN_CS) == HIGH;
}

// After a reset, the IMU pulls INT low once it has booted.
bool intRespondsToReset() {
  pinMode(PIN_INT, INPUT_PULLUP);
  pinMode(PIN_RST, OUTPUT);
  digitalWrite(PIN_RST, LOW);
  delay(10);
  digitalWrite(PIN_RST, HIGH);

  const uint32_t start = millis();
  while (millis() - start < 1000) {
    if (digitalRead(PIN_INT) == LOW) return true;
  }
  return false;
}

bool enableReports() {
  // imu.enableReport(SH2_ACCELEROMETER, REPORT_INTERVAL_US);
  // imu.enableReport(SH2_GYROSCOPE_CALIBRATED, REPORT_INTERVAL_US);
  return imu.enableReport(SH2_GAME_ROTATION_VECTOR, REPORT_INTERVAL_US);
}

void quaternionToEuler(float w, float x, float y, float z) {
  // roll  = degrees(atan2f(2 * (w * x + y * z), 1 - 2 * (x * x + y * y)));
  // pitch = degrees(asinf(constrain(2 * (w * y - z * x), -1.0f, 1.0f)));
  yaw   = degrees(atan2f(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)));
}

// Work out the zone from the new yaw and the zone we were already in.
int updateZone(float yawDeg, int currentZone) {
  const float angle = REVERSE_ZONES ? -yawDeg : yawDeg;
  const float size = fabsf(angle);

  if (size >= NONE_START) return ZONE_NONE;
  if (size >= OUTER_START && size <= OUTER_END) return angle > 0 ? 4 : 1;
  if (size >= INNER_START && size <= INNER_END) return angle > 0 ? 3 : 2;

  return currentZone;  // in a dead zone: keep the last zone
}

void setup() {
  Serial.begin(9600);
  delay(1000);
  Serial.println("\nBNO08x yaw zones");

  Serial.println("[1/4] Checking CS is not grounded...");
  if (!csIsFree())
    stopWithError("FAIL: CS (GPIO 10) reads low. Remove the wire from CS to GND.");
  digitalWrite(PIN_CS, HIGH);
  pinMode(PIN_CS, OUTPUT);

  Serial.println("[2/4] Resetting IMU and waiting for INT...");
  if (!intRespondsToReset())
    stopWithError("FAIL: INT never went low. Check VCC, GND, INT (14) and RST (15).");

  // The library waits here with no timeout if the data wires are wrong.
  Serial.println("[3/4] Starting SPI... (if it stops here, check SCL to 12, "
                 "SDA to 13, ADD to 11, and PS0/PS1 to 3V3)");
  SPI.begin(PIN_SCK, PIN_MISO, PIN_MOSI);
  if (!imu.begin_SPI(PIN_CS, PIN_INT, &SPI))
    stopWithError("FAIL: no SPI reply. Check the wires listed above.");

  for (int i = 0; i < imu.prodIds.numEntries; i++) {
    const sh2_ProductId_t &id = imu.prodIds.entry[i];
    Serial.printf("      part %lu, firmware %u.%u.%u\n",
                  (unsigned long)id.swPartNumber, (unsigned)id.swVersionMajor,
                  (unsigned)id.swVersionMinor, (unsigned)id.swVersionPatch);
  }

  Serial.println("[4/4] Enabling sensor reports...");
  if (!enableReports()) stopWithError("FAIL: could not enable sensor reports.");

  imu.wasReset();  // clear the flag set by the startup reset
  Serial.println("PASS: IMU is working. Turn it to change zones.\n");
}

void loop() {
  // The IMU forgets its settings if it resets, e.g. from a loose power wire.
  if (imu.wasReset()) {
    Serial.println("IMU reset itself, re-enabling reports");
    if (!enableReports()) Serial.println("Could not re-enable reports");
  }

  sh2_SensorValue_t event = {};
  if (imu.getSensorEvent(&event)) {
    eventCount++;
    switch (event.sensorId) {
      // case SH2_ACCELEROMETER:
      //   ax = event.un.accelerometer.x;
      //   ay = event.un.accelerometer.y;
      //   az = event.un.accelerometer.z;
      //   break;
      // case SH2_GYROSCOPE_CALIBRATED:
      //   gx = degrees(event.un.gyroscope.x);
      //   gy = degrees(event.un.gyroscope.y);
      //   gz = degrees(event.un.gyroscope.z);
      //   break;
      case SH2_GAME_ROTATION_VECTOR:
        quaternionToEuler(event.un.gameRotationVector.real,
                          event.un.gameRotationVector.i,
                          event.un.gameRotationVector.j,
                          event.un.gameRotationVector.k);
        zone = updateZone(yaw, zone);  // on every reading, not just when printing
        break;
    }
  }

  static uint32_t lastPrint = 0;
  if (millis() - lastPrint >= PRINT_INTERVAL_MS) {
    lastPrint = millis();
    if (eventCount == 0) {
      Serial.println("No data from the IMU since the last print");
    } else {
      // Serial.printf("Accel[m/s2] %6.2f %6.2f %6.2f | Gyro[deg/s] %7.1f %7.1f %7.1f | "
      //               "Roll %6.1f Pitch %6.1f\n",
      //               ax, ay, az, gx, gy, gz, roll, pitch);
      if (zone == ZONE_NONE) {
        Serial.printf("Yaw: %6.1f deg | Zone: NONE\n", yaw);
      } else {
        Serial.printf("Yaw: %6.1f deg | Zone: %d\n", yaw, zone);
      }
    }
    eventCount = 0;
  }
}