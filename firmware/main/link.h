#pragma once
// PC link over the ESP32-S3 native USB (USB-Serial-JTAG CDC). Shows up as a COM port, no driver needed.
//
// Device -> PC frames (little endian):
//   0xA5 0x5A | type u8 | len u16 | payload[len] | crc16-CCITT(type..payload) u16
//   type 0x01 SCAN  : scan_hdr_t followed by n x int32 I sums, n x int32 Q sums
//   type 0x02 JSON  : UTF-8 JSON text (status, info, acknowledgements, errors)
//   type 0x03 RAW   : raw ADC frames (int16 a,b,c,d x count) for diagnostics
// PC -> device: ASCII command lines terminated by '\n' (see main.c: PING, INFO, START, STOP, AVG n, ...).
#include <stdint.h>
#include <stddef.h>
#include "esp_err.h"

#define LINK_T_SCAN 0x01
#define LINK_T_JSON 0x02
#define LINK_T_RAW  0x03
#define LINK_PROTOCOL_VERSION 1

typedef struct __attribute__((packed)) {
    uint32_t seq;
    uint32_t t_ms;
    float pos_mm;
    float speed_mm_s;
    float tilt_deg;
    float gyro_dps[3];
    float accel_g[3];
    float tra_temp_c;
    float vbat_v;
    uint16_t n;          // samples per chirp
    uint16_t n_avg;      // chirps summed (divide sums by this)
    int16_t pd_mean;
    int16_t clip;
    uint16_t flags;      // bit0 scanning, bit1 sync locked, bit2 encoder ok, bit3 imu ok, bit4 usb power
    uint16_t sync_phase;
    float rf_start_hz;
    float bandwidth_hz;
    float ramp_time_s;
} scan_hdr_t;

esp_err_t link_init(void);
esp_err_t link_send(uint8_t type, const void *a, size_t na, const void *b, size_t nb, const void *c, size_t nc);
esp_err_t link_json(const char *fmt, ...);
// Reads one command line (without newline). Returns length, 0 on timeout.
int link_read_line(char *buf, int max, uint32_t timeout_ms);
