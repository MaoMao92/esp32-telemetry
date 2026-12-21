/*
 * Star Citizen 遥测外设固件 (ESP32 / ESP32-S3)
 *
 * 数据来源: PC 上运行的 bridge.py，经 USB 串口每 50ms 发一帧 82 字节定长包。
 * ESP32 侧不需要 gRPC / HTTP2 / Protobuf，只做"收包 + 校验 + 驱动外设"。
 *
 * 线协议 (小端, 共 82 字节):
 *   0   'S'                    33 保留
 *   1   'C'                     2  ver=1
 *   3   qt_state u8             4 flags u16
 *   6   wpn_ready u8            7 wpn_total u8
 *   8   speed       m/s    f32  12  altitude    m   (-1 = 无效/太空)
 *  16   radar_alt   m      f32  20  heading     deg f32
 *  24   shield      0..1   f32  28  hull        0..1 f32
 *  32   qt_spool    0..1   f32  36  qt_calib    0..1 f32
 *  40   qt_eta      s      f32  44  qt_dist     m   f32
 *  48   g_load      G      f32  52  heart_rate  bpm f32
 *  56   boost       0..1   f32  60  fps             f32
 *  64   ping        ms     f32  68  ffb_gunfire 0..1 f32
 *  72   ffb_shaker  0..1   f32  76  seq         u32
 *  80   crc16-ccitt (poly 0x1021, init 0xFFFF, 覆盖 0..79)
 *
 * flags: bit0 在载具  bit1 已着陆  bit2 起落架放下  bit3 VTOL 展开
 *        bit4 有护盾  bit5 量子跃迁中 bit6 boost 临界 bit7 boost 中
 *        bit8 导航模式 bit9 SCM  bit10 隐蔽  bit11 有武器
 *        bit12 有量子引擎 bit13 船体<25%  bit14 G>=7  bit15 数据过期
 */

#include <Arduino.h>

// ---------------- 配置 ----------------
#define DATA_BAUD   921600
#define RGB_PIN     48        // S3 开发板板载 WS2812；经典 ESP32 请接外部 LED 或改 0 关闭
#define USE_RGB     1
#define ECHO        0         // 1 = 把解析值打回串口（会和 PC 抢同一个口，调试时可临时开）
#define STALE_MS    2000

#define FRAME_LEN   82

struct Telemetry {
  uint32_t seq;
  uint8_t  qtState;
  uint16_t flags;
  uint8_t  wpnReady, wpnTotal;
  float speed, altitude, radarAlt, heading;
  float shield, hull, qtSpool, qtCalib, qtEta, qtDist;
  float gLoad, heartRate, boost, fps, ping;
  float ffbGunfire, ffbShaker;
  bool  valid;           // 收到过至少一帧
  uint32_t lastMs;       // 最近一次成功解包的时间
};

static Telemetry T = {};

// ---------------- 位标志 ----------------
enum : uint16_t {
  F_IN_VEHICLE   = 1 << 0,
  F_LANDED       = 1 << 1,
  F_GEAR_OUT     = 1 << 2,
  F_VTOL_OUT     = 1 << 3,
  F_SHIELDS      = 1 << 4,
  F_QT_TRAVEL    = 1 << 5,
  F_BOOST_CRIT   = 1 << 6,
  F_BOOST_ON     = 1 << 7,
  F_MODE_NAV     = 1 << 8,
  F_MODE_SCM     = 1 << 9,
  F_MODE_STEALTH = 1 << 10,
  F_WEAPONS      = 1 << 11,
  F_QT_PRESENT   = 1 << 12,
  F_LOW_HULL     = 1 << 13,
  F_HIGH_G       = 1 << 14,
  F_STALE        = 1 << 15,
};

// ---------------- CRC ----------------
static uint16_t crc16(const uint8_t *p, size_t n, uint16_t crc = 0xFFFF) {
  for (size_t i = 0; i < n; i++) {
    crc ^= (uint16_t)p[i] << 8;
    for (int b = 0; b < 8; b++)
      crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
  }
  return crc;
}

static inline float rd_f32(const uint8_t *p) { float f; memcpy(&f, p, 4); return f; }
static inline uint16_t rd_u16(const uint8_t *p) { return (uint16_t)p[0] | ((uint16_t)p[1] << 8); }
static inline uint32_t rd_u32(const uint8_t *p) {
  return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

// ---------------- 解包 ----------------
static uint8_t  rx[FRAME_LEN];
static uint8_t  rxIdx = 0;

static void applyFrame(const uint8_t *p) {
  T.seq       = rd_u32(p + 76);
  T.qtState   = p[3];
  T.flags     = rd_u16(p + 4) & (uint16_t)~F_STALE;   // 新数据 => 清过期位
  T.wpnReady  = p[6];
  T.wpnTotal  = p[7];
  T.speed     = rd_f32(p + 8);
  T.altitude  = rd_f32(p + 12);
  T.radarAlt  = rd_f32(p + 16);
  T.heading   = rd_f32(p + 20);
  T.shield    = rd_f32(p + 24);
  T.hull      = rd_f32(p + 28);
  T.qtSpool   = rd_f32(p + 32);
  T.qtCalib   = rd_f32(p + 36);
  T.qtEta     = rd_f32(p + 40);
  T.qtDist    = rd_f32(p + 44);
  T.gLoad     = rd_f32(p + 48);
  T.heartRate = rd_f32(p + 52);
  T.boost     = rd_f32(p + 56);
  T.fps       = rd_f32(p + 60);
  T.ping      = rd_f32(p + 64);
  T.ffbGunfire = rd_f32(p + 68);
  T.ffbShaker  = rd_f32(p + 72);
  T.valid  = true;
  T.lastMs = millis();
}

static void feed(uint8_t b) {
  if (rxIdx == 0) { if (b == 'S') rx[0] = b, rxIdx = 1; return; }
  if (rxIdx == 1) {
    if (b == 'C') { rx[1] = b; rxIdx = 2; return; }
    rxIdx = (b == 'S') ? 1 : 0;   // 重新对齐
    if (rxIdx == 1) rx[0] = 'S';
    return;
  }
  rx[rxIdx++] = b;
  if (rxIdx < FRAME_LEN) return;
  rxIdx = 0;
  if (rx[2] != 1) return;                                  // 版本
  uint16_t want = rd_u16(rx + 80);
  if (crc16(rx, 80) != want) return;                        // 校验
  applyFrame(rx);
}

// ---------------- 外设渲染（每帧调用，20Hz） ----------------
#if USE_RGB && (defined(CONFIG_IDF_TARGET_ESP32S3) || defined(CONFIG_IDF_TARGET_ESP32C3) || defined(CONFIG_IDF_TARGET_ESP32S2))
  #define HAVE_NEOPIXEL 1
#else
  #define HAVE_NEOPIXEL 0
#endif

static void ledRGB(uint8_t r, uint8_t g, uint8_t b) {
#if HAVE_NEOPIXEL
  neopixelWrite(RGB_PIN, r, g, b);
#else
  (void)r; (void)g; (void)b;
#endif
}

// 0Hz..1Hz 的绿→黄→红渐变
static void shieldColor(float x, uint8_t *r, uint8_t *g) {
  x = constrain(x, 0.0f, 1.0f);
  if (x > 0.5f) { *r = (uint8_t)((1.0f - x) * 2 * 255); *g = 200; }
  else          { *r = 220; *g = (uint8_t)(x * 2 * 200); }
}

void onFrame(const Telemetry &t) {
  // ==== 1) 板载/外接 WS2812 状态灯：护盾色 + 量子充能闪 + 低血量快闪 ====
  uint8_t r = 0, g = 0, b = 0;
  if (t.flags & F_STALE) { r = 20; b = 60; }                 // 过期：暗蓝
  else {
    shieldColor(t.shield, &r, &g);
    if (t.flags & F_QT_PRESENT && t.qtState == 3) {           // 校准中：蓝光呼吸
      float k = 0.5f + 0.5f * sinf(millis() / 120.0f);
      b = (uint8_t)(120 * k);
    }
    if (t.flags & F_LOW_HULL) { if ((millis() / 150) % 2) { r = 0; g = 0; b = 0; } else { r = 255; g = 0; b = 0; } }
  }
  ledRGB(r, g, b);

  // ==== 2) 你的外设挂这里（示例见 README） ====
  // 机械速度表:   stepperMove(map(t.speed*3.6, 0, 1200, 0, 300));
  // 圆屏仪表:     drawSpeed(t.speed * 3.6f);
  // 告警灯板:     setAnnunciator(t.flags);
  // 触觉马达:     haptic(t.ffbGunfire, t.ffbShaker);
  // 量子进度条:   setLedBar(t.qtSpool);

#if ECHO
  static uint32_t last = 0;
  if (millis() - last > 500) {
    last = millis();
    Serial.printf("spd=%.1fkm/h alt=%.0f hdg=%.0f shld=%.2f hull=%.2f qt=%u/%.2f hr=%.0f fps=%.0f ping=%.1f ff=%.2f/%.2f flags=0x%04X seq=%u\n",
      t.speed * 3.6f, t.altitude, t.heading, t.shield, t.hull,
      t.qtState, t.qtSpool, t.heartRate, t.fps, t.ping, t.ffbGunfire, t.ffbShaker, t.flags, t.seq);
  }
#endif
}

void setup() {
  Serial.begin(DATA_BAUD);
  Serial.setRxBufferSize(2048);
  // 串口建立前先灭灯
  ledRGB(0, 0, 0);
}

static uint32_t lastRender = 0;

void loop() {
  while (Serial.available()) feed((uint8_t)Serial.read());

  // 渲染节流到 20Hz，避免每滴数据都刷新外设
  uint32_t now = millis();
  if (now - lastRender >= 50) {
    lastRender = now;
    if (T.valid) {
      if (now - T.lastMs > STALE_MS) T.flags |= F_STALE;
      onFrame(T);
    } else {
      ledRGB(0, 0, 0);
    }
  }
  delay(1);
}
