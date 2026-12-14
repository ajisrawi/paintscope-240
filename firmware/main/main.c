// PaintScope 240 GHz FMCW paint / filler / hidden-dent scanner - main application.
//
// Pipeline (core 1): AD7380-4 via I2S DMA -> chirp framing + coherent averaging -> SCAN frames over USB.
// Housekeeping (core 0): wheel encoder + IMU at 200 Hz, buttons, OLED, buzzer, battery, PC commands.
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <math.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_heap_caps.h"
#include "driver/ledc.h"
#include "nvs_flash.h"
#include "board.h"
#include "adf4158.h"
#include "ad7380_capture.h"
#include "rf_power.h"
#include "chirp_dsp.h"
#include "sensors.h"
#include "oled.h"
#include "link.h"

#define FW_VERSION "1.0.0"
static const char *TAG = "main";

// ---- configuration (changeable from the PC) ----
static chirp_cfg_t s_chirp = {
    .rf_start_hz = 222.5e9,
    .rf_stop_hz = 267.5e9,
    .steps = 256,
    .step_time_s = 2e-6,
    .gap_time_s = 0,
    .ext_step_hz = 500e3,        // TXDATA step clock from LEDC: 256 steps -> 512 us chirp = 128 ADC samples
};
static chirp_plan_t s_plan;
static dsp_cfg_t s_dsp = { .period = 128, .skip = 6, .n_avg = 16 };

static volatile bool s_scanning;      // streaming SCAN frames to the PC
static volatile bool s_radar_on;
static volatile bool s_raw_request;
static volatile uint32_t s_frames_sent, s_frames_dropped;
static avg_chirp_t *s_last;           // latest averaged chirp (for the OLED live view)
static volatile bool s_last_valid;
static QueueHandle_t s_txq;
static TaskHandle_t s_cap_task;

// ------------------------------------------------------------------ buzzer / LED
static void buzzer_init(void)
{
    ledc_timer_config_t t = { .speed_mode = LEDC_LOW_SPEED_MODE, .duty_resolution = LEDC_TIMER_8_BIT,
                              .timer_num = LEDC_TIMER_1, .freq_hz = 4000, .clk_cfg = LEDC_AUTO_CLK };
    ledc_timer_config(&t);
    ledc_channel_config_t c = { .gpio_num = PIN_BUZZ, .speed_mode = LEDC_LOW_SPEED_MODE, .channel = LEDC_CHANNEL_1,
                                .timer_sel = LEDC_TIMER_1, .duty = 0 };
    ledc_channel_config(&c);
    gpio_set_direction(PIN_LED_STAT, GPIO_MODE_OUTPUT);
}

static void beep(int ms, int hz)
{
    ledc_set_freq(LEDC_LOW_SPEED_MODE, LEDC_TIMER_1, hz);
    ledc_set_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_1, 128);
    ledc_update_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_1);
    vTaskDelay(pdMS_TO_TICKS(ms));
    ledc_set_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_1, 0);
    ledc_update_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_1);
}

// ------------------------------------------------------------------ chirp step clock (TXDATA)
static esp_err_t step_clock_start(double hz)
{
    // APB 80 MHz and the I2S PLL_F160M both come from the same BBPLL, so the step clock is locked to the
    // ADC sample clock. 5-bit resolution keeps the divider an integer (80 MHz / 32 / 5 = 500 kHz).
    ledc_timer_config_t t = { .speed_mode = LEDC_LOW_SPEED_MODE, .duty_resolution = LEDC_TIMER_5_BIT,
                              .timer_num = LEDC_TIMER_0, .freq_hz = (uint32_t)hz, .clk_cfg = LEDC_USE_APB_CLK };
    esp_err_t e = ledc_timer_config(&t);
    if (e != ESP_OK) return e;
    ledc_channel_config_t c = { .gpio_num = PIN_PLL_TXDATA, .speed_mode = LEDC_LOW_SPEED_MODE, .channel = LEDC_CHANNEL_0,
                                .timer_sel = LEDC_TIMER_0, .duty = 16 };
    return ledc_channel_config(&c);
}

static void step_clock_stop(void)
{
    ledc_stop(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_0, 0);
}

// ------------------------------------------------------------------ radar on / off
static esp_err_t radar_start(void)
{
    if (s_radar_on) return ESP_OK;
    esp_err_t e = adf4158_plan(&s_chirp, &s_plan);
    if (e != ESP_OK) { link_json("{\"error\":\"bad chirp configuration\"}"); return e; }
    int period = (int)lround(s_plan.ramp_time_s * ADC_SAMPLE_RATE_HZ) + (int)lround((s_plan.period_s - s_plan.ramp_time_s) * ADC_SAMPLE_RATE_HZ);
    if (period < 16 || period > CHIRP_MAX_SAMPLES) { link_json("{\"error\":\"chirp period %d samples out of range\"}", period); return ESP_ERR_INVALID_ARG; }
    s_dsp.period = (uint16_t)period;

    e = rf_power_on();
    if (e != ESP_OK) { link_json("{\"error\":\"radar rail failed (3V3_RF power-good)\"}"); return e; }
    ad7380_configure();
    adf4158_program(&s_plan);
    if (s_plan.ext_step_hz > 0) step_clock_start(s_plan.ext_step_hz);
    vTaskDelay(pdMS_TO_TICKS(2));
    rf_tx_enable(true);
    dsp_init(&s_dsp);
    ad7380_stream_start();
    s_radar_on = true;
    xTaskNotifyGive(s_cap_task);
    gpio_set_level(PIN_LED_STAT, 1);
    return ESP_OK;
}

static void radar_stop(void)
{
    if (!s_radar_on) return;
    s_radar_on = false;
    vTaskDelay(pdMS_TO_TICKS(20));     // capture task leaves the read loop
    ad7380_stream_stop();
    step_clock_stop();
    rf_tx_enable(false);
    adf4158_power_down();
    rf_power_off();
    gpio_set_level(PIN_LED_STAT, 0);
}

// ------------------------------------------------------------------ capture pipeline
typedef struct { scan_hdr_t h; int32_t iq[2 * CHIRP_MAX_SAMPLES]; } tx_item_t;
static tx_item_t *s_pool;
#define POOL_N 8
static QueueHandle_t s_freeq;

static void on_chirp(const avg_chirp_t *c, void *ctx)
{
    (void)ctx;
    memcpy(s_last, c, sizeof *c);
    s_last_valid = true;
    if (!s_scanning) return;
    tx_item_t *it;
    if (xQueueReceive(s_freeq, &it, 0) != pdTRUE) { s_frames_dropped++; return; }
    sensor_state_t st;
    sensors_get(&st);
    scan_hdr_t *h = &it->h;
    memset(h, 0, sizeof *h);
    h->seq = c->seq;
    h->t_ms = (uint32_t)(esp_timer_get_time() / 1000);
    h->pos_mm = st.pos_mm;
    h->speed_mm_s = st.speed_mm_s;
    h->tilt_deg = st.tilt_deg;
    memcpy(h->gyro_dps, st.gyro_dps, sizeof h->gyro_dps);
    memcpy(h->accel_g, st.accel_g, sizeof h->accel_g);
    h->tra_temp_c = st.tra_temp_c;
    h->vbat_v = st.vbat_v;
    h->n = c->n;
    h->n_avg = c->n_avg;
    h->pd_mean = c->pd_mean;
    h->clip = c->clip;
    h->flags = 1 | (dsp_locked() ? 2 : 0) | (st.encoder_ok ? 4 : 0) | (st.imu_ok ? 8 : 0) | (st.usb_power ? 16 : 0);
    h->sync_phase = c->sync_phase;
    h->rf_start_hz = (float)(s_plan.rf_start_hz + s_dsp.skip * (s_plan.bandwidth_hz / s_dsp.period));
    h->bandwidth_hz = (float)(s_plan.bandwidth_hz * c->n / s_dsp.period);
    h->ramp_time_s = (float)(s_plan.ramp_time_s * c->n / s_dsp.period);
    memcpy(it->iq, c->i_sum, sizeof(int32_t) * c->n);
    memcpy(it->iq + c->n, c->q_sum, sizeof(int32_t) * c->n);
    xQueueSend(s_txq, &it, 0);
}

static void capture_task(void *arg)
{
    adc_frame_t *buf = heap_caps_malloc(sizeof(adc_frame_t) * ADC_FRAMES_PER_DMA, MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA);
    while (1) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        while (s_radar_on) {
            size_t n = ad7380_read(buf, ADC_FRAMES_PER_DMA, 20);
            if (!n) continue;
            if (s_raw_request) {
                s_raw_request = false;
                link_send(LINK_T_RAW, buf, n * sizeof(adc_frame_t), NULL, 0, NULL, 0);
            }
            dsp_feed(buf, n, on_chirp, NULL);
        }
    }
}

static void tx_task(void *arg)
{
    tx_item_t *it;
    while (1) {
        if (xQueueReceive(s_txq, &it, portMAX_DELAY) == pdTRUE) {
            link_send(LINK_T_SCAN, &it->h, sizeof it->h, it->iq, sizeof(int32_t) * 2 * it->h.n, NULL, 0);
            s_frames_sent++;
            xQueueSend(s_freeq, &it, 0);
        }
    }
}

// ------------------------------------------------------------------ PC commands
static void send_info(void)
{
    sensor_state_t st;
    sensors_get(&st);
    link_json("{\"info\":{\"device\":\"PaintScope-240\",\"fw\":\"" FW_VERSION "\",\"protocol\":%d,"
              "\"rf_start_ghz\":%.4f,\"rf_stop_ghz\":%.4f,\"bandwidth_ghz\":%.4f,\"ramp_us\":%.2f,\"period_samples\":%u,"
              "\"skip\":%u,\"n_avg\":%u,\"adc_sps\":%d,\"wheel_mm\":%.2f,\"wheel_base_mm\":%.1f,"
              "\"encoder\":%s,\"imu\":%s,\"oled\":%s,\"vbat\":%.2f,\"usb_power\":%s,\"radar_on\":%s,\"locked\":%s}}",
              LINK_PROTOCOL_VERSION, s_plan.rf_start_hz / 1e9, s_plan.rf_stop_hz / 1e9, s_plan.bandwidth_hz / 1e9,
              s_plan.ramp_time_s * 1e6, s_dsp.period, s_dsp.skip, s_dsp.n_avg, ADC_SAMPLE_RATE_HZ, WHEEL_DIAMETER_MM,
              WHEEL_BASE_MM, st.encoder_ok ? "true" : "false", st.imu_ok ? "true" : "false", oled_present() ? "true" : "false",
              st.vbat_v, st.usb_power ? "true" : "false", s_radar_on ? "true" : "false", dsp_locked() ? "true" : "false");
}

static void set_scanning(bool on)
{
    if (on) {
        if (radar_start() != ESP_OK) return;
        sensors_zero_position();
        s_scanning = true;
        link_json("{\"event\":\"scan_start\"}");
        beep(40, 3000);
    } else {
        s_scanning = false;
        link_json("{\"event\":\"scan_stop\",\"frames\":%lu,\"dropped\":%lu}", (unsigned long)s_frames_sent, (unsigned long)s_frames_dropped);
        beep(40, 2000);
    }
}

static void handle(char *line)
{
    char *cmd = strtok(line, " ");
    if (!cmd) return;
    for (char *p = cmd; *p; ++p) if (*p >= 'a' && *p <= 'z') *p -= 32;
    if (!strcmp(cmd, "PING")) link_json("{\"pong\":true}");
    else if (!strcmp(cmd, "INFO")) send_info();
    else if (!strcmp(cmd, "START")) set_scanning(true);
    else if (!strcmp(cmd, "STOP")) set_scanning(false);
    else if (!strcmp(cmd, "RADAR")) {
        char *a = strtok(NULL, " ");
        if (a && (!strcmp(a, "ON") || !strcmp(a, "on"))) radar_start(); else { s_scanning = false; radar_stop(); }
        send_info();
    } else if (!strcmp(cmd, "AVG")) {
        char *a = strtok(NULL, " ");
        int n = a ? atoi(a) : 0;
        if (n >= 1 && n <= 1024) { s_dsp.n_avg = (uint16_t)n; if (s_radar_on) dsp_init(&s_dsp); }
        send_info();
    } else if (!strcmp(cmd, "CHIRP")) {     // CHIRP <start GHz> <stop GHz> <steps> <step kHz>
        char *a = strtok(NULL, " "), *b = strtok(NULL, " "), *c = strtok(NULL, " "), *d = strtok(NULL, " ");
        if (a && b && c && d) {
            bool was = s_radar_on, scanning = s_scanning;
            s_scanning = false;
            radar_stop();
            s_chirp.rf_start_hz = atof(a) * 1e9;
            s_chirp.rf_stop_hz = atof(b) * 1e9;
            s_chirp.steps = (uint32_t)atoi(c);
            s_chirp.ext_step_hz = atof(d) * 1e3;
            if (was) radar_start();
            s_scanning = scanning;
        }
        send_info();
    } else if (!strcmp(cmd, "SKIP")) {
        char *a = strtok(NULL, " ");
        if (a) { s_dsp.skip = (uint16_t)atoi(a); if (s_radar_on) dsp_init(&s_dsp); }
        send_info();
    } else if (!strcmp(cmd, "RESYNC")) { dsp_resync(); link_json("{\"ack\":\"resync\"}"); }
    else if (!strcmp(cmd, "RAW")) { if (s_radar_on) s_raw_request = true; else link_json("{\"error\":\"radar off\"}"); }
    else if (!strcmp(cmd, "ZERO")) { sensors_zero_position(); link_json("{\"ack\":\"zero\"}"); }
    else if (!strcmp(cmd, "BEEP")) beep(80, 4000);
    else link_json("{\"error\":\"unknown command\"}");
}

static void cmd_task(void *arg)
{
    char line[160];
    while (1) {
        if (link_read_line(line, sizeof line, 1000) > 0) handle(line);
    }
}

// ------------------------------------------------------------------ UI
static void ui_task(void *arg)
{
    int64_t scan_down = 0, mode_down = 0;
    int page = 0, tick = 0;
    sensor_state_t st;
    while (1) {
        sensors_poll();
        if (++tick % 100 == 0) sensors_slow_poll();

        bool scan_btn = gpio_get_level(PIN_BTN_SCAN) == 0, mode_btn = gpio_get_level(PIN_BTN_MODE) == 0;
        int64_t now = esp_timer_get_time();
        if (scan_btn && !scan_down) scan_down = now;
        if (!scan_btn && scan_down) { if (now - scan_down > 30000) set_scanning(!s_scanning); scan_down = 0; }
        if (mode_btn && !mode_down) mode_down = now;
        if (!mode_btn && mode_down) {
            if (now - mode_down > 1500000) { s_scanning = false; radar_stop(); beep(200, 1500); }   // long press: radar off
            else if (now - mode_down > 30000) page = (page + 1) % 3;
            mode_down = 0;
        }

        if (tick % 40 == 0 && oled_present()) {       // 5 Hz display
            sensors_get(&st);
            char l[32];
            oled_clear();
            snprintf(l, sizeof l, "%s %s %.2fV", s_scanning ? "SCAN" : (s_radar_on ? "READY" : "IDLE"),
                     dsp_locked() ? "L" : "-", st.vbat_v);
            oled_text(0, 0, l, false);
            if (page == 0) {
                snprintf(l, sizeof l, "%6.1fmm", st.pos_mm);
                oled_text(0, 2, l, true);
                snprintf(l, sizeof l, "v %4.0f mm/s  tilt %3.0f", st.speed_mm_s, st.tilt_deg);
                oled_text(0, 5, l, false);
                snprintf(l, sizeof l, "frames %lu", (unsigned long)s_frames_sent);
                oled_text(0, 7, l, false);
            } else if (page == 1 && s_last_valid) {
                // live metal distance from the beat peak: R = c * k / (2 B) (k in cycles per chirp)
                float mag = 0, k = dsp_peak_bin(s_last, 2, &mag);
                float bw = (float)s_plan.bandwidth_hz * s_last->n / s_dsp.period;
                float r_mm = 299792458.0f * k / (2.0f * bw) * 1000.0f;
                snprintf(l, sizeof l, "%6.2fmm", r_mm);
                oled_text(0, 2, "metal range", false);
                oled_text(0, 3, l, true);
                snprintf(l, sizeof l, "amp %.0f clip %d", mag, s_last->clip);
                oled_text(0, 6, l, false);
            } else {
                snprintf(l, sizeof l, "TRA %.0fC  %s", st.tra_temp_c, st.usb_power ? "USB" : "BAT");
                oled_text(0, 2, l, false);
                snprintf(l, sizeof l, "enc %s imu %s", st.encoder_ok ? "ok" : "--", st.imu_ok ? "ok" : "--");
                oled_text(0, 3, l, false);
                snprintf(l, sizeof l, "%.1f-%.1fGHz", s_plan.rf_start_hz / 1e9, s_plan.rf_stop_hz / 1e9);
                oled_text(0, 4, l, false);
                snprintf(l, sizeof l, "avg %u drop %lu", s_dsp.n_avg, (unsigned long)s_frames_dropped);
                oled_text(0, 5, l, false);
                oled_text(0, 7, "fw " FW_VERSION, false);
            }
            oled_flush();
        }
        if (!s_scanning && s_radar_on) gpio_set_level(PIN_LED_STAT, (tick / 50) & 1);
        vTaskDelay(pdMS_TO_TICKS(5));
    }
}

void app_main(void)
{
    nvs_flash_init();
    rf_power_init();              // radar rail off, translator disabled
    adf4158_init_gpio();
    buzzer_init();
    gpio_config_t b = { .pin_bit_mask = BIT64(PIN_BTN_SCAN) | BIT64(PIN_BTN_MODE), .mode = GPIO_MODE_INPUT };
    gpio_config(&b);
    sensors_init();
    oled_init(sensors_bus());
    link_init();

    s_last = heap_caps_malloc(sizeof(avg_chirp_t), MALLOC_CAP_INTERNAL);
    s_pool = heap_caps_malloc(sizeof(tx_item_t) * POOL_N, MALLOC_CAP_SPIRAM);
    s_txq = xQueueCreate(POOL_N, sizeof(tx_item_t *));
    s_freeq = xQueueCreate(POOL_N, sizeof(tx_item_t *));
    for (int k = 0; k < POOL_N; ++k) { tx_item_t *p = &s_pool[k]; xQueueSend(s_freeq, &p, 0); }
    adf4158_plan(&s_chirp, &s_plan);

    xTaskCreatePinnedToCore(capture_task, "capture", 6144, NULL, 20, &s_cap_task, 1);
    xTaskCreatePinnedToCore(tx_task, "tx", 4096, NULL, 10, NULL, 0);
    xTaskCreatePinnedToCore(cmd_task, "cmd", 6144, NULL, 8, NULL, 0);
    xTaskCreatePinnedToCore(ui_task, "ui", 6144, NULL, 5, NULL, 0);
    beep(60, 4000);
    ESP_LOGI(TAG, "PaintScope fw %s ready", FW_VERSION);
}
