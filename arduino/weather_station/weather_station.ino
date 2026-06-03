/*
 * 气象站智能采集固件 v2.0
 * 改进：JSON输出 + 卡尔曼滤波 + 双向指令
 * 设备：Arduino Mega 2560 + MAX485 + 普锐森社超声波气象站
 */

#include <ModbusMaster.h>

#define RS485_CTRL_PIN  38
#define SLAVE_ADDR      0x01

ModbusMaster weatherStation;

// ---------- 卡尔曼滤波器 ----------
struct Kalman1D {
  float x;   // 估计值
  float p;   // 估计误差协方差
  float q;   // 过程噪声
  float r;   // 测量噪声
};

Kalman1D kf_temp  = {25.0, 1.0, 0.001, 0.15};
Kalman1D kf_humi  = {60.0, 1.0, 0.001, 0.15};
Kalman1D kf_press = {101.0, 1.0, 0.001, 0.1};

float kalmanUpdate(Kalman1D &kf, float measurement) {
  kf.p += kf.q;
  float k = kf.p / (kf.p + kf.r);
  kf.x += k * (measurement - kf.x);
  kf.p *= (1.0 - k);
  return kf.x;
}

// ---------- 采样间隔控制 ----------
unsigned long sampleInterval = 3000;
unsigned long lastSample = 0;

// ---------- 寄存器地址 ----------
enum WeatherRegs {
  REG_WIND_SPEED = 0x01F4, REG_WIND_FORCE = 0x01F5,
  REG_WIND_DIR_8 = 0x01F6, REG_WIND_DIR_360 = 0x01F7,
  REG_HUMIDITY = 0x01F8, REG_TEMPERATURE = 0x01F9,
  REG_NOISE = 0x01FA, REG_PM2_5 = 0x01FB, REG_PM10 = 0x01FC,
  REG_AIR_PRESSURE = 0x01FD, REG_LUX_HIGH = 0x01FE,
  REG_LUX_LOW = 0x01FF, REG_LUX_HUNDRED = 0x0200,
  REG_RAINFALL = 0x0201, REG_COMPASS = 0x0202,
  REG_SOLAR_RADIATION = 0x0203
};

void preTransmission() {
  digitalWrite(RS485_CTRL_PIN, HIGH);
  delay(1);
}

void postTransmission() {
  delay(1);
  digitalWrite(RS485_CTRL_PIN, LOW);
}

uint16_t readRegister(uint16_t reg) {
  uint8_t result = weatherStation.readHoldingRegisters(reg, 1);
  if (result == weatherStation.ku8MBSuccess)
    return weatherStation.getResponseBuffer(0);
  return 0xFFFF;
}

// ---------- 串口指令解析 ----------
String serialBuffer = "";

void processCommand(String cmd) {
  cmd.trim();
  // 修改采样间隔:  {"cmd":"interval","val":5000}
  if (cmd.indexOf("\"interval\"") >= 0) {
    int valIdx = cmd.indexOf("\"val\":");
    if (valIdx >= 0) {
      long newVal = cmd.substring(valIdx + 6).toInt();
      if (newVal >= 1000 && newVal <= 60000) {
        sampleInterval = newVal;
        Serial.print("{\"ack\":\"interval\",\"val\":");
        Serial.print(sampleInterval);
        Serial.println("}");
      }
    }
  }
  // 软复位:  {"cmd":"reset"}
  else if (cmd.indexOf("\"reset\"") >= 0) {
    Serial.println("{\"ack\":\"reset\"}");
    delay(100);
    asm volatile ("jmp 0");
  }
}

void checkSerialCommand() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n') {
      processCommand(serialBuffer);
      serialBuffer = "";
    } else {
      serialBuffer += c;
    }
  }
}

// ---------- 初始化 ----------
void setup() {
  Serial.begin(115200);
  Serial1.begin(4800);
  pinMode(RS485_CTRL_PIN, OUTPUT);
  digitalWrite(RS485_CTRL_PIN, LOW);

  weatherStation.preTransmission(preTransmission);
  weatherStation.postTransmission(postTransmission);
  weatherStation.begin(SLAVE_ADDR, Serial1);

  delay(2000);
}

// ---------- 输出单值JSON字段 ----------
void printField(const char *name, float val, int decimals, bool first) {
  if (!first) Serial.print(",");
  Serial.print("\"");
  Serial.print(name);
  Serial.print("\":");
  Serial.print(val, decimals);
}

// ---------- 主循环 ----------
void loop() {
  checkSerialCommand();

  if (millis() - lastSample < sampleInterval) return;
  lastSample = millis();

  // 读取全部传感器
  uint16_t windSpd = readRegister(REG_WIND_SPEED);
  uint16_t windForce = readRegister(REG_WIND_FORCE);
  uint16_t windDir360 = readRegister(REG_WIND_DIR_360);
  uint16_t humiRaw = readRegister(REG_HUMIDITY);
  uint16_t tempRaw = readRegister(REG_TEMPERATURE);
  uint16_t noiseRaw = readRegister(REG_NOISE);
  uint16_t pm25 = readRegister(REG_PM2_5);
  uint16_t pm10 = readRegister(REG_PM10);
  uint16_t pressRaw = readRegister(REG_AIR_PRESSURE);
  uint16_t luxHigh = readRegister(REG_LUX_HIGH);
  uint16_t luxLow = readRegister(REG_LUX_LOW);
  uint16_t rainRaw = readRegister(REG_RAINFALL);
  uint16_t solar = readRegister(REG_SOLAR_RADIATION);

  // 数据处理
  float windSpeed = (windSpd != 0xFFFF) ? windSpd / 100.0f : -1;
  float temperature = (tempRaw != 0xFFFF) ? (int16_t)tempRaw / 10.0f : -99;
  float humidity = (humiRaw != 0xFFFF) ? humiRaw / 10.0f : -1;
  float pressure = (pressRaw != 0xFFFF) ? pressRaw / 10.0f : -1;
  float noise = (noiseRaw != 0xFFFF) ? noiseRaw / 10.0f : -1;
  float rainfall = (rainRaw != 0xFFFF) ? rainRaw / 10.0f : -1;
  uint32_t lux = ((uint32_t)luxHigh << 16) | luxLow;

  // 卡尔曼滤波（温度、湿度、气压）
  if (temperature > -50 && temperature < 80)
    temperature = kalmanUpdate(kf_temp, temperature);
  if (humidity >= 0 && humidity <= 100)
    humidity = kalmanUpdate(kf_humi, humidity);
  if (pressure > 80 && pressure < 120)
    pressure = kalmanUpdate(kf_press, pressure);

  // 输出紧凑JSON（一行）
  Serial.print("{\"ts\":");
  Serial.print(millis());
  printField("temp", temperature, 1, false);
  printField("humi", humidity, 1, false);
  printField("press", pressure, 1, false);
  printField("wind_speed", windSpeed, 2, false);
  printField("wind_dir", (float)(windDir360 != 0xFFFF ? windDir360 : -1), 0, false);
  printField("wind_force", (float)(windForce != 0xFFFF ? windForce : -1), 0, false);
  printField("noise", noise, 1, false);
  printField("pm25", (float)(pm25 != 0xFFFF ? pm25 : -1), 0, false);
  printField("pm10", (float)(pm10 != 0xFFFF ? pm10 : -1), 0, false);
  printField("lux", (float)lux, 0, false);
  printField("rainfall", rainfall, 1, false);
  printField("solar", (float)(solar != 0xFFFF ? solar : -1), 0, false);
  Serial.println("}");
}
