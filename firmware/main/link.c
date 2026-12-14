#include "link.h"
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "driver/usb_serial_jtag.h"

static SemaphoreHandle_t s_tx;

static uint16_t crc16(uint16_t crc, const uint8_t *p, size_t n)
{
    while (n--) {
        crc ^= (uint16_t)(*p++) << 8;
        for (int k = 0; k < 8; ++k) crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
    }
    return crc;
}

esp_err_t link_init(void)
{
    usb_serial_jtag_driver_config_t c = { .tx_buffer_size = 16384, .rx_buffer_size = 1024 };
    esp_err_t e = usb_serial_jtag_driver_install(&c);
    s_tx = xSemaphoreCreateMutex();
    return e;
}

static void put(const void *p, size_t n)
{
    const uint8_t *b = p;
    while (n) {
        int w = usb_serial_jtag_write_bytes(b, n, pdMS_TO_TICKS(50));
        if (w <= 0) return;           // host not reading: drop rather than block the radar pipeline
        b += w;
        n -= (size_t)w;
    }
}

esp_err_t link_send(uint8_t type, const void *a, size_t na, const void *b, size_t nb, const void *c, size_t nc)
{
    size_t len = na + nb + nc;
    if (len > 65535) return ESP_ERR_INVALID_SIZE;
    uint8_t h[5] = { 0xA5, 0x5A, type, (uint8_t)(len & 0xFF), (uint8_t)(len >> 8) };
    uint16_t crc = crc16(0xFFFF, &type, 1);
    crc = crc16(crc, a, na);
    if (nb) crc = crc16(crc, b, nb);
    if (nc) crc = crc16(crc, c, nc);
    uint8_t t[2] = { (uint8_t)(crc & 0xFF), (uint8_t)(crc >> 8) };
    xSemaphoreTake(s_tx, portMAX_DELAY);
    put(h, 5);
    put(a, na);
    if (nb) put(b, nb);
    if (nc) put(c, nc);
    put(t, 2);
    xSemaphoreGive(s_tx);
    return ESP_OK;
}

esp_err_t link_json(const char *fmt, ...)
{
    char buf[768];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    if (n < 0) return ESP_FAIL;
    if (n >= (int)sizeof buf) n = sizeof buf - 1;
    return link_send(LINK_T_JSON, buf, (size_t)n, NULL, 0, NULL, 0);
}

int link_read_line(char *buf, int max, uint32_t timeout_ms)
{
    static char acc[256];
    static int na;
    TickType_t end = xTaskGetTickCount() + pdMS_TO_TICKS(timeout_ms);
    while (1) {
        for (int k = 0; k < na; ++k) {
            if (acc[k] == '\n' || acc[k] == '\r') {
                int n = k < max - 1 ? k : max - 1;
                memcpy(buf, acc, n);
                buf[n] = 0;
                memmove(acc, acc + k + 1, na - k - 1);
                na -= k + 1;
                if (n == 0) { k = -1; continue; }   // skip empty lines
                return n;
            }
        }
        if (na >= (int)sizeof acc) na = 0;          // overlong garbage
        TickType_t now = xTaskGetTickCount();
        if (now >= end) return 0;
        int r = usb_serial_jtag_read_bytes(acc + na, sizeof acc - na, end - now);
        if (r > 0) na += r;
    }
}
