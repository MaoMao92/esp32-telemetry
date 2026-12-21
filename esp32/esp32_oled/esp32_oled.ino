/*
 * Star Citizen 遥测小屏 —— 经典 ESP32 + 0.9x" I2C OLED (SSD1306)
 *
 * 数据: PC 上 bridge.py 经 USB 串口每 50ms 发一帧 82 字节（协议见 README）
 * 屏幕: 128x64，中文界面，4 页轮播（飞行/护盾/量子/系统），警告时底部反白横幅
 *
 * 中文靠 U8g2 自带的文泉驿点阵字库 u8g2_font_wqy12_t_gb2312（12px，GB2312 全集，
 * 约 150KB flash，ESP32 装得下），用 drawUTF8() 画。英文数字也走同一套字，
 * 只有中间那个大数字用 logisoso24（这个字库只有 ASCII，不含汉字）。
 *
 * 依赖库（Arduino 库管理器搜名字装）:
 *   U8g2      by oliver
 *
 * 接线:
 *   OLED VCC -> 3V3      OLED GND -> GND
 *   OLED SDA -> GPIO21   OLED SCL -> GPIO22
 *
 * 屏幕高度: 你的是 128x64，OLED_HEIGHT 保持 64；万一换 0.91" 窄屏再改 32
 *   花屏/只显示上半屏/整体偏移 => 高度选错，或者你的屏其实是 SH1106（见文件末尾说明）
 */

#include <Arduino.h>
#include <Wire.h>
#include <U8g2lib.h>

// Arduino IDE 会自动把下面的函数原型插到所有 #include 之后、也就是 struct 定义之前，
// 所以这里先做前置声明，否则会报 "'PageData' has not been declared"。
struct PageData;
static void buildPage(uint8_t page, PageData &d, bool stale);
static void drawPage(const PageData &d, const char *banner);

// ---------------- 配置 ----------------
#define OLED_HEIGHT   64        // 128x64 = 64；128x32 窄屏改成 32
#define OLED_ADDR     0x3C      // 少数模块是 0x3D
#define SDA_PIN       21
#define SCL_PIN       22

#define DATA_BAUD     921600
#define STALE_MS      2000
#define PAGE_MS       2500      // 自动切页的最小停留时间（防止状态抖一下就翻页）
#define RENDER_MS     100       // 屏幕刷新 10Hz（I2C 400kHz 下全屏约 23ms，别更快）
#define STATUS_LED    2         // 多数 ESP32 DevKit 板载蓝灯；不需要就设 -1

#define FRAME_LEN     82

#if OLED_HEIGHT == 64
U8G2_SSD1306_128X64_NONAME_F_HW_I2C u8g2(U8G2_R0, U8X8_PIN_NONE);
#define BIG_FONT u8g2_font_logisoso24_tn
#else
U8G2_SSD1306_128X32_UNIVISION_F_HW_I2C u8g2(U8G2_R0, U8X8_PIN_NONE);
#define BIG_FONT u8g2_font_helvB14_tr
#endif

// 中文点阵字体：12px 高、全角 12 宽、ASCII 半角 6 宽
#define CN_FONT   u8g2_font_wqy12_t_gb2312

// ---------------- 遥测数据 ----------------
struct Telemetry {
  uint32_t seq;
  uint8_t  qtState;
  uint16_t flags;
  uint8_t  wpnReady, wpnTotal;
  float speed, altitude, radarAlt, heading;
  float shield, hull, qtSpool, qtCalib, qtEta, qtDist;
  float gLoad, heartRate, boost, fps, ping;
  float ffbGunfire, ffbShaker;
  bool  valid;
  uint32_t lastMs;
};

static Telemetry T = {};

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

// ---------------- CRC / 解包 ----------------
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

static uint8_t rx[FRAME_LEN];
static uint8_t rxIdx = 0;

// ---------------- 远程页面（上位机 studio.py 下发） ----------------
// 文本行协议，和 82 字节二进制帧共用一条串口，靠首字节区分：
//   'S' 'C' ...   二进制遥测帧（本地状态机用）
//   'P' '|' 标题 '|' 大字 '|' 单位 '|' 行1 '|' 行2 '\n'   远程页面（UTF-8）
// 收到远程页面后 1.5 秒内优先显示它（PC 关掉就自动回落到本地状态机）。
#define REMOTE_HOLD_MS 1500
struct RemotePage {
  bool     valid = false;
  uint32_t at = 0;
  char     title[26] = "";
  char     big[16]   = "";
  char     unit[10]  = "";
  char     l1[52]    = "";
  char     l2[52]    = "";
};
static RemotePage RP;

// ---------------- 点阵帧（上位机自由版式：PC 画好整屏，板子只管贴） ----------------
//   0xA5 0x5A + 1024 字节（SSD1306 原生显存：8 页 × 128 列，bit0 在页顶，1=亮）+ CRC16 低字节 高字节
// 这 1024 字节的排布与 u8g2 全缓冲一模一样，收到后直接 memcpy 进 buffer 再 sendBuffer，
// 不经过 drawXBMP —— drawXBMP 按 XBM 的“LSB 在左”解释数据，字节序对不上就是满屏乱码。
#define BMP_LEN 1024
static uint8_t  bmpBuf[BMP_LEN + 2];   // 末尾两字节放 CRC，收齐再校验
static uint16_t bmpIdx = 0;
static uint8_t  bmpState = 0;          // 0=空闲 1=收到0xA5 2=收集数据
static uint32_t bmpAt = 0;             // 最近一次收到完整点阵的时间
static bool     bmpValid = false;
static uint16_t bmpOk = 0, bmpBad = 0; // 收帧计数（回执给上位机看）

static char    txtBuf[200];
// 把一行 "a|b|c|d|e" 拆进 RemotePage
static uint8_t txtLen = 0;
static uint8_t txtState = 0;   // 0=空闲 1=收到'P' 2=收集中

// 把一行 "a|b|c|d|e" 拆进 RemotePage
static void applyRemote(char *line) {
  char *part[5];
  uint8_t n = 0;
  char *p = line;
  part[n++] = p;
  while (*p && n < 5) {
    if (*p == '|') { *p = 0; part[n++] = p + 1; }
    p++;
  }
  if (n < 5) return;              // 段数不够，丢弃这一帧
  strncpy(RP.title, part[0], sizeof(RP.title) - 1);
  strncpy(RP.big,   part[1], sizeof(RP.big)   - 1);
  strncpy(RP.unit,  part[2], sizeof(RP.unit)  - 1);
  strncpy(RP.l1,    part[3], sizeof(RP.l1)    - 1);
  strncpy(RP.l2,    part[4], sizeof(RP.l2)    - 1);
  RP.valid = true;
  RP.at    = millis();
}

static void feed(uint8_t b) {
  // 点阵帧：一旦进了收集状态就只认数据，出来再校验 CRC
  if (bmpState == 1) {
    if (b == 0x5A) { bmpState = 2; bmpIdx = 0; }
    else if (b != 0xA5) { bmpState = 0; }
    return;
  }
  if (bmpState == 2) {
    bmpBuf[bmpIdx++] = b;
    if (bmpIdx >= BMP_LEN + 2) {
      bmpState = 0;
      bmpIdx   = 0;
      uint16_t got = (uint16_t)bmpBuf[BMP_LEN] | ((uint16_t)bmpBuf[BMP_LEN + 1] << 8);
      if (crc16(bmpBuf, BMP_LEN) == got) {
        bmpValid = true;
        bmpAt    = millis();
        bmpOk++;
      } else {
        bmpBad++;
      }
    }
    return;
  }

  // 文本帧收集器（只在空闲时介入，二进制帧中间的 0x0A 不会被误判）
  if (txtState == 1) {
    if (b == '|') { txtState = 2; txtLen = 0; }
    else          { txtState = 0; }
    return;
  }
  if (txtState == 2) {
    if (b == '\n') {
      txtBuf[txtLen] = 0;
      applyRemote(txtBuf);
      txtState = 0;
    } else if (txtLen < sizeof(txtBuf) - 1) {
      txtBuf[txtLen++] = (char)b;
    } else {
      txtState = 0;               // 超长，丢弃
    }
    return;
  }

  if (rxIdx == 0) {
    if (b == 'S') { rx[0] = b; rxIdx = 1; return; }
    if (b == 'P') { txtState = 1; return; }
    if (b == 0xA5) { bmpState = 1; return; }
    return;
  }
  if (rxIdx == 1) {
    if (b == 'C') { rx[1] = b; rxIdx = 2; return; }
    rxIdx = (b == 'S') ? 1 : 0;
    if (rxIdx == 1) rx[0] = 'S';
    return;
  }
  rx[rxIdx++] = b;
  if (rxIdx < FRAME_LEN) return;
  rxIdx = 0;
  if (rx[2] != 1) return;
  if (crc16(rx, 80) != rd_u16(rx + 80)) return;
  applyFrame(rx);
}

static void applyFrame(const uint8_t *p) {
  T.seq        = rd_u32(p + 76);
  T.qtState    = p[3];
  T.flags      = rd_u16(p + 4) & (uint16_t)~F_STALE;
  T.wpnReady   = p[6];
  T.wpnTotal   = p[7];
  T.speed      = rd_f32(p + 8);
  T.altitude   = rd_f32(p + 12);
  T.radarAlt   = rd_f32(p + 16);
  T.heading    = rd_f32(p + 20);
  T.shield     = rd_f32(p + 24);
  T.hull       = rd_f32(p + 28);
  T.qtSpool    = rd_f32(p + 32);
  T.qtCalib    = rd_f32(p + 36);
  T.qtEta      = rd_f32(p + 40);
  T.qtDist     = rd_f32(p + 44);
  T.gLoad      = rd_f32(p + 48);
  T.heartRate  = rd_f32(p + 52);
  T.boost      = rd_f32(p + 56);
  T.fps        = rd_f32(p + 60);
  T.ping       = rd_f32(p + 64);
  T.ffbGunfire = rd_f32(p + 68);
  T.ffbShaker  = rd_f32(p + 72);
  T.valid  = true;
  T.lastMs = millis();
}

// ---------------- 格式化 ----------------
static void fmtDist(char *out, size_t n, float m) {
  if (m < 1000)       snprintf(out, n, "%.0fm", m);
  else if (m < 1e6)   snprintf(out, n, "%.1fkm", m / 1e3);
  else if (m < 1e9)   snprintf(out, n, "%.2fMm", m / 1e6);
  else                snprintf(out, n, "%.2fGm", m / 1e9);
}

static const char *modeName(uint16_t f) {
  if (f & F_MODE_NAV) return "NAV";
  if (f & F_MODE_SCM) return "SCM";
  if (f & F_MODE_STEALTH) return "STL";
  return "---";
}

static const char *qtName(uint8_t s) {
  switch (s) {
    case 0:  return "无";
    case 1:  return "关闭";
    case 2:  return "待机";
    case 3:  return "校准";
    case 4:  return "跃迁";
    case 5:  return "冷却";
    default: return "?";
  }
}

// ---------------- 页面 ----------------
struct PageData {
  const char *title;
  char big[16];
  char unit[8];
  char line1[48];
  char line2[48];
};

enum PageId { P_FLT = 0, P_SHD, P_QT, P_SYS, P_COUNT };

static void buildPage(uint8_t page, PageData &d, bool stale) {
  char buf[24];
  switch (page) {
    case P_FLT:
      d.title = "飞行";
      snprintf(d.big, sizeof(d.big), "%.0f", T.speed * 3.6f);
      snprintf(d.unit, sizeof(d.unit), "km/h");
      if (T.altitude < 0) snprintf(d.line1, sizeof(d.line1), "高--- 雷%.0f", T.radarAlt);
      else                snprintf(d.line1, sizeof(d.line1), "高%.0f 雷%.0f", T.altitude, T.radarAlt);
      snprintf(d.line2, sizeof(d.line2), "航%.0f G%.1f 推%.0f",
               T.heading, T.gLoad, T.boost * 100);
      break;

    case P_SHD:
      d.title = "护盾";
      snprintf(d.big, sizeof(d.big), "%.0f", T.shield * 100);
      snprintf(d.unit, sizeof(d.unit), "%%");
      snprintf(d.line1, sizeof(d.line1), "船体%.0f%% 推%.0f%%",
               T.hull * 100, T.boost * 100);
      {
        const char *g = (T.flags & F_GEAR_OUT) ? "起落架" : ((T.flags & F_LANDED) ? "落地" : "飞行");
        snprintf(d.line2, sizeof(d.line2), "%s %s 心率%.0f", modeName(T.flags), g, T.heartRate);
      }
      break;

    case P_QT:
      d.title = "量子";
      snprintf(d.big, sizeof(d.big), "%.0f", T.qtSpool * 100);
      snprintf(d.unit, sizeof(d.unit), "%%");
      snprintf(d.line1, sizeof(d.line1), "校准%.0f%% 武器%u/%u",
               T.qtCalib * 100, T.wpnReady, T.wpnTotal);
      if (T.qtState == 4) {
        fmtDist(buf, sizeof(buf), T.qtDist);
        snprintf(d.line2, sizeof(d.line2), "ETA %.0fs %s", T.qtEta, buf);
      } else {
        snprintf(d.line2, sizeof(d.line2), "状态 %s",
                 (T.flags & F_QT_PRESENT) ? qtName(T.qtState) : "无");
      }
      break;

    default:
      d.title = "系统";
      snprintf(d.big, sizeof(d.big), "%.0f", T.fps);
      snprintf(d.unit, sizeof(d.unit), "fps");
      snprintf(d.line1, sizeof(d.line1), "帧率%.0f 延迟%.0fms", T.fps, T.ping);
      snprintf(d.line2, sizeof(d.line2), "心率%.0f 武器%u/%u",
               T.heartRate, T.wpnReady, T.wpnTotal);
      break;
  }
  if (stale) {
    d.title = "无数据";
    snprintf(d.big, sizeof(d.big), "--");
    snprintf(d.unit, sizeof(d.unit), "");
    snprintf(d.line1, sizeof(d.line1), "桥接未连上");
    snprintf(d.line2, sizeof(d.line2), "查游戏/端口");
  }
}

// 底部反白横幅：警告优先
static const char *pickBanner(bool stale) {
  if (stale) return "无数据";
  if (T.flags & F_LOW_HULL) return "船体告急";
  if (T.flags & F_HIGH_G)   return "G 超限";
  if (T.flags & F_BOOST_CRIT) return "燃料耗尽";
  return nullptr;
}

static void drawPage(const PageData &d, const char *banner) {
  u8g2.setDrawColor(1);
  u8g2.setFont(CN_FONT);            // 中文 12px：全角 12 宽、半角 6 宽

#if OLED_HEIGHT == 64
  // 布局（128x64 全部用满）：标题 1..12 / 大字 14..36 / 信息 38..49 / 信息 51..62
  u8g2.drawUTF8(0, 12, d.title);
  const char *st = (T.flags & F_QT_TRAVEL) ? "量子" : ((T.flags & F_WEAPONS) ? "武器" : "");
  if (st[0]) {
    int w = u8g2.getUTF8Width(st);
    u8g2.drawUTF8(127 - w, 12, st);
  }

  u8g2.setFont(BIG_FONT);
  int w = u8g2.getStrWidth(d.big);
  u8g2.drawStr(0, 36, d.big);       // logisoso24：基线上方 24 行
  u8g2.setFont(CN_FONT);
  u8g2.drawUTF8(w + 3, 36, d.unit);

  u8g2.drawUTF8(0, 49, d.line1);
  if (banner) {
    u8g2.drawBox(0, 50, 128, 14);   // 反白条只盖第二行，第一行信息保留
    u8g2.setDrawColor(0);
    u8g2.drawUTF8(1, 62, banner);
    u8g2.setDrawColor(1);
  } else {
    u8g2.drawUTF8(0, 62, d.line2);
  }
#else
  // 128x32：标题 + 右上大字 + 一行信息
  u8g2.drawUTF8(0, 11, d.title);
  u8g2.setFont(BIG_FONT);
  int w = u8g2.getStrWidth(d.big);
  u8g2.drawStr(127 - w, 14, d.big);
  u8g2.setFont(CN_FONT);
  if (banner) {
    u8g2.drawBox(0, 18, 128, 14);
    u8g2.setDrawColor(0);
    u8g2.drawUTF8(1, 30, banner);
    u8g2.setDrawColor(1);
  } else {
    u8g2.drawUTF8(0, 30, d.line1);
  }
#endif
}

// ---------------- 自动翻页：看玩家在干什么，不看时间 ----------------
// 优先级数字越小越"该看"：船体告急 > 量子校准/跃迁 > 链路异常 > 起落架/着陆 > 平时飞行
// 高优先级可以立刻抢屏，同/低优先级要等 PAGE_MS 的最短停留，避免数值抖动导致来回翻。
static uint8_t curPage = P_FLT;
static uint32_t pageSince = 0;
static uint8_t curPrio = 99;

static uint8_t pickAutoPage(bool stale, uint8_t &prio) {
  if (stale)                                  { prio = 1; return P_FLT; }
  if (T.hull < 0.25f)                         { prio = 0; return P_SHD; }
  if (T.qtState == 3 || T.qtState == 4)       { prio = 2; return P_QT;  }
  if (T.ping > 120.0f || T.fps < 40.0f)       { prio = 3; return P_SYS; }
  if ((T.flags & (F_GEAR_OUT | F_LANDED)) != 0) { prio = 4; return P_SHD; }
  prio = 9; return P_FLT;
}

static void render() {
  uint32_t now = millis();
  bool stale = !T.valid || (now - T.lastMs > STALE_MS);

  // 上位机送来的整屏点阵（自由版式）优先：PC 画什么屏上就是什么
  // 1024 字节就是显存原文，直接拷进 u8g2 的 buffer，省掉逐点转换（快，也不会串位）
  if (bmpValid && (now - bmpAt) < REMOTE_HOLD_MS) {
    memcpy(u8g2.getBufferPtr(), bmpBuf, BMP_LEN);
    u8g2.setBufferCurrTileRow(0);          // 必须从第 0 页开始送，否则整屏会上下滚一段
    u8g2.sendBuffer();
#if STATUS_LED >= 0
    digitalWrite(STATUS_LED, stale ? HIGH : LOW);
#endif
    return;
  }

  // 上位机（studio.py）刚发来的页面优先显示，PC 关掉 1.5 秒后自动回落到本地状态机
  if (RP.valid && (now - RP.at) < REMOTE_HOLD_MS) {
    PageData d;
    d.title = RP.title;
    strncpy(d.big,   RP.big,  sizeof(d.big)   - 1); d.big[sizeof(d.big) - 1]     = 0;
    strncpy(d.unit,  RP.unit, sizeof(d.unit)  - 1); d.unit[sizeof(d.unit) - 1]   = 0;
    strncpy(d.line1, RP.l1,   sizeof(d.line1) - 1); d.line1[sizeof(d.line1) - 1] = 0;
    strncpy(d.line2, RP.l2,   sizeof(d.line2) - 1); d.line2[sizeof(d.line2) - 1] = 0;
    u8g2.firstPage();
    do {
      drawPage(d, nullptr);
    } while (u8g2.nextPage());
#if STATUS_LED >= 0
    digitalWrite(STATUS_LED, stale ? HIGH : LOW);
#endif
    return;
  }

  // 警告闪烁：让横幅每 400ms 出现/消失一次
  const char *banner = pickBanner(stale);
  if (banner && !stale && ((now / 400) % 2 == 0)) banner = nullptr;

  uint8_t prio = 99;
  uint8_t want = pickAutoPage(stale, prio);
  if (want != curPage) {
    if (prio < curPrio || (now - pageSince) >= PAGE_MS) {
      curPage = want;
      pageSince = now;
    }
  }
  curPrio = prio;

  PageData d;
  buildPage(curPage, d, stale);

  u8g2.firstPage();
  do {
    drawPage(d, banner);
  } while (u8g2.nextPage());

#if STATUS_LED >= 0
  digitalWrite(STATUS_LED, (stale || (banner && (now / 200) % 2)) ? HIGH : LOW);
#endif
}

// ---------------- 生命周期 ----------------
void setup() {
  // 接收缓冲必须在 begin 之前设：整屏点阵一帧 1028 字节，刷新屏幕时会有 20 多毫秒
  // 不读串口，缓冲小了会溢出丢字节，导致这一帧 CRC 校验不过
  Serial.setRxBufferSize(8192);
  Serial.begin(DATA_BAUD);

#if STATUS_LED >= 0
  pinMode(STATUS_LED, OUTPUT);
  digitalWrite(STATUS_LED, LOW);
#endif

  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setClock(400000);

  u8g2.setI2CAddress(OLED_ADDR << 1);
  u8g2.begin();
  u8g2.setBusClock(400000);

  // 开机闪一下，确认屏幕真的在工作（顺便验证中文字库能画出来）
  for (int i = 0; i < 2; i++) {
    u8g2.clearBuffer();
    u8g2.setFont(CN_FONT);
    int w = u8g2.getUTF8Width("星际遥测");
    u8g2.drawUTF8((128 - w) / 2, OLED_HEIGHT / 2 + 5, "星际遥测");
    u8g2.sendBuffer();
    delay(220);
    u8g2.clearBuffer();
    u8g2.sendBuffer();
    delay(120);
  }
}

static uint32_t lastRender = 0;

void loop() {
  while (Serial.available()) feed((uint8_t)Serial.read());

  uint32_t now = millis();
  if (now - lastRender >= RENDER_MS) {
    lastRender = now;
    render();
  }

  // 每 2 秒回一句收帧统计，上位机右下角会显示：#B 成功 失败 点阵是否在用
  static uint32_t echoAt = 0;
  if (now - echoAt >= 2000) {
    echoAt = now;
    Serial.printf("#B %u %u %u\n", (unsigned)bmpOk, (unsigned)bmpBad,
                  (bmpValid && (now - bmpAt) < REMOTE_HOLD_MS) ? 1u : 0u);
  }
  delay(1);
}

/*
 * 屏幕型号不对怎么办：
 *   花屏、只亮上半屏、图像被切成两半 -> OLED_HEIGHT 选错（64 <-> 32）
 *   整屏偏移 2px、右侧缺 2px               -> 你的驱动是 SH1106，把上面的
 *                                            U8G2_SSD1306_... 换成 U8G2_SH1106_128X64_NONAME_F_HW_I2C
 *   全黑但 I2C 能扫到地址                   -> 试 OLED_ADDR 0x3D
 *   编译报 logisoso24_tn 未定义             -> 把 BIG_FONT 换成 u8g2_font_logisoso20_tn
 *   编译报 wqy12_t_gb2312 未定义            -> U8g2 版本太老，换成 CN_FONT u8g2_font_wqy12_t_chinese1
 *   中文显示成方块/乱码                     -> 文件没按 UTF-8 保存（Arduino IDE 默认是），
 *                                            或者把 u8g2_font_wqy12_t_gb2312 换成 _gb2312a / _gb2312b
 *   flash 不够（分区太小）                  -> GB2312 字库约 150KB，选 Tools > Partition Scheme
 *                                            带 "Default 4MB with spiffs" 或 "Huge APP"
 *   字挤在一起/互相压                   -> wqy12 的 ascent 是 12，若你的 U8g2 版本更高一点，
 *                                            把 drawPage 里 49/62 往下各调 1-2 像素
 */
