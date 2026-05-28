/*
 * SDP8xx 差压传感器 - Arduino I2C 读取 + 串口输出
 * 传感器: Sensirion SDP8xx
 * 启动时自动扫描 I2C 总线找到传感器地址
 * 输出格式: JSON 一行一条
 */

#include <Wire.h>

// ============ 配置 ============
#define SAMPLE_INTERVAL_MS 50

// ============ 全局变量 ============
uint8_t sensorAddr = 0;
TwoWire *sensorBus = nullptr;
float differentialPressure = 0.0;
float temperature = 0.0;
unsigned long lastSample = 0;
bool sensorFound = false;

// ============ 初始化 ============
void setup()
{
    Serial.begin(115200);
    unsigned long start = millis();
    while (!Serial && (millis() - start < 3000))
        ;

    // UNO R4 WiFi 有两个 I2C 总线:
    // Wire  = A4(SDA)/A5(SCL)
    // Wire1 = 专用 SDA/SCL 引脚 + Qwiic
    Wire.begin();
    Wire.setClock(100000);
    Wire1.begin();
    Wire1.setClock(100000);

    // 扫描两个总线
    Serial.println("{\"status\":\"scanning_i2c\"}");
    scanBus(Wire, "Wire");
    scanBus(Wire1, "Wire1");

    if (sensorFound)
    {
        startContinuousMeasurement();
        Serial.print("{\"status\":\"ready\",\"sensor\":\"SDP8xx\",\"addr\":\"0x");
        Serial.print(sensorAddr, HEX);
        Serial.println("\"}");
    }
    else
    {
        Serial.println("{\"status\":\"error\",\"msg\":\"no_sensor_found\"}");
    }
}

// ============ I2C 扫描 ============
void scanBus(TwoWire &bus, const char *name)
{
    for (uint8_t addr = 1; addr < 127; addr++)
    {
        bus.beginTransmission(addr);
        if (bus.endTransmission() == 0)
        {
            Serial.print("{\"i2c_device\":\"");
            Serial.print(name);
            Serial.print(":0x");
            Serial.print(addr, HEX);
            Serial.println("\"}");
            if ((addr >= 0x25 && addr <= 0x28) && !sensorFound)
            {
                sensorAddr = addr;
                sensorFound = true;
                sensorBus = &bus;
                Serial.print("{\"sensor_detected\":\"");
                Serial.print(name);
                Serial.print(":0x");
                Serial.print(sensorAddr, HEX);
                Serial.println("\"}");
            }
        }
    }
}

// ============ 主循环 ============
void loop()
{
    if (!sensorFound)
    {
        delay(1000);
        return;
    }

    if (millis() - lastSample >= SAMPLE_INTERVAL_MS)
    {
        lastSample = millis();
        if (readSDP8xx())
        {
            Serial.print("{\"dp\":");
            Serial.print(differentialPressure);
            Serial.print(",\"t\":");
            Serial.print(temperature);
            Serial.print(",\"ts\":");
            Serial.print(millis());
            Serial.println("}");
        }
    }
}

// ============ 启动连续测量 ============
TwoWire &bus() { return sensorBus ? *sensorBus : Wire; }

void sdpSoftReset()
{
    bus().beginTransmission(sensorAddr);
    bus().write(0x00);
    bus().write(0x06);
    bus().endTransmission();
    delay(20); // 等待传感器复位
}

void startContinuousMeasurement()
{
    sdpSoftReset();
    bus().beginTransmission(sensorAddr);
    bus().write(0x36);
    bus().write(0x11);
    bus().endTransmission();
    delay(12);
}

// ============ 读取 SDP8xx ============
bool readSDP8xx()
{
    bus().requestFrom((int)sensorAddr, 9, true);

    if (bus().available() < 9)
    {
        Serial.println("{\"error\":\"i2c_read_fail\"}");
        return false;
    }

    uint8_t buf[9];
    for (int i = 0; i < 9; i++)
        buf[i] = bus().read();

    if (!crc8(buf, 2, buf[2]))
    {
        Serial.println("{\"error\":\"crc_dp_fail\"}");
        return false;
    }
    if (!crc8(buf + 3, 2, buf[5]))
    {
        Serial.println("{\"error\":\"crc_temp_fail\"}");
        return false;
    }

    int16_t dp_raw = ((int16_t)buf[0] << 8) | buf[1];
    int16_t temp_raw = ((int16_t)buf[3] << 8) | buf[4];
    int16_t scale_raw = ((int16_t)buf[6] << 8) | buf[7];

    if (scale_raw == 0)
    {
        Serial.println("{\"error\":\"scale_zero\"}");
        return false;
    }

    differentialPressure = (float)dp_raw / (float)scale_raw;
    temperature = (float)temp_raw / 200.0;

    return true;
}

// ============ CRC-8 (Sensirion 多项式) ============
bool crc8(const uint8_t *data, uint8_t len, uint8_t expected)
{
    uint8_t crc = 0xFF;
    for (uint8_t i = 0; i < len; i++)
    {
        crc ^= data[i];
        for (uint8_t j = 0; j < 8; j++)
        {
            crc = (crc & 0x80) ? ((crc << 1) ^ 0x31) : (crc << 1);
        }
    }
    return crc == expected;
}