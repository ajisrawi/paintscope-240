// LSM6DSL IMU, AS5048B wheel encoder (separate board on the axle), battery and TRA temperature.
#include "sensors.h"
#include "board.h"
#include <math.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_adc/adc_cali.h"
#include "esp_adc/adc_cali_scheme.h"
#include "esp_timer.h"
#include "esp_log.h"

static const char *TAG = "sens";
static i2c_master_bus_handle_t s_bus;
static i2c_master_dev_handle_t s_imu, s_enc;
static adc_oneshot_unit_handle_t s_adc;
static adc_cali_handle_t s_cali;
static sensor_state_t s_st;
static SemaphoreHandle_t s_mux;
static int32_t s_enc_turns;
static int s_enc_last = -1;
static int32_t s_enc_zero;
static int64_t s_last_us;
static float s_last_pos;

static esp_err_t reg_write(i2c_master_dev_handle_t d, uint8_t r, uint8_t v)
{
    uint8_t b[2] = { r, v };
    return i2c_master_transmit(d, b, 2, 10);
}

static esp_err_t reg_read(i2c_master_dev_handle_t d, uint8_t r, uint8_t *v, size_t n)
{
    return i2c_master_transmit_receive(d, &r, 1, v, n, 10);
}

i2c_master_bus_handle_t sensors_bus(void) { return s_bus; }

esp_err_t sensors_init(void)
{
    s_mux = xSemaphoreCreateMutex();
    i2c_master_bus_config_t bc = {
        .i2c_port = I2C_NUM_0,
        .sda_io_num = PIN_I2C_SDA,
        .scl_io_num = PIN_I2C_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = false,   // 4.7k on board
    };
    ESP_ERROR_CHECK(i2c_new_master_bus(&bc, &s_bus));

    if (i2c_master_probe(s_bus, I2C_ADDR_IMU, 20) == ESP_OK) {
        i2c_device_config_t dc = { .dev_addr_length = I2C_ADDR_BIT_LEN_7, .device_address = I2C_ADDR_IMU, .scl_speed_hz = 400000 };
        i2c_master_bus_add_device(s_bus, &dc, &s_imu);
        uint8_t who = 0;
        reg_read(s_imu, 0x0F, &who, 1);
        reg_write(s_imu, 0x12, 0x44);   // CTRL3_C: BDU, IF_INC
        reg_write(s_imu, 0x10, 0x40);   // CTRL1_XL: 104 Hz, +-2 g
        reg_write(s_imu, 0x11, 0x40);   // CTRL2_G: 104 Hz, 250 dps
        s_st.imu_ok = (who == 0x6A);
        ESP_LOGI(TAG, "LSM6DSL WHO_AM_I 0x%02x", who);
    } else {
        ESP_LOGW(TAG, "IMU not found");
    }
    if (i2c_master_probe(s_bus, I2C_ADDR_ENCODER, 20) == ESP_OK) {
        i2c_device_config_t dc = { .dev_addr_length = I2C_ADDR_BIT_LEN_7, .device_address = I2C_ADDR_ENCODER, .scl_speed_hz = 400000 };
        i2c_master_bus_add_device(s_bus, &dc, &s_enc);
        s_st.encoder_ok = true;
        ESP_LOGI(TAG, "AS5048B wheel encoder found");
    } else {
        ESP_LOGW(TAG, "wheel encoder not found: position will be estimated from scan time");
    }

    adc_oneshot_unit_init_cfg_t uc = { .unit_id = ADC_UNIT_1 };
    ESP_ERROR_CHECK(adc_oneshot_new_unit(&uc, &s_adc));
    adc_oneshot_chan_cfg_t cc = { .atten = ADC_ATTEN_DB_12, .bitwidth = ADC_BITWIDTH_DEFAULT };
    adc_oneshot_config_channel(s_adc, ADC_CH_VBAT, &cc);
    adc_oneshot_config_channel(s_adc, ADC_CH_TRA_TEMP, &cc);
    adc_cali_curve_fitting_config_t cf = { .unit_id = ADC_UNIT_1, .atten = ADC_ATTEN_DB_12, .bitwidth = ADC_BITWIDTH_DEFAULT };
    if (adc_cali_create_scheme_curve_fitting(&cf, &s_cali) != ESP_OK) s_cali = NULL;

    gpio_config_t i = { .pin_bit_mask = BIT64(PIN_USB_PG_N), .mode = GPIO_MODE_INPUT };
    gpio_config(&i);
    s_last_us = esp_timer_get_time();
    return ESP_OK;
}

static int read_encoder(void)
{
    uint8_t b[2];
    if (!s_enc || reg_read(s_enc, 0xFE, b, 2) != ESP_OK) return -1;
    return ((int)b[0] << 6) | (b[1] & 0x3F);     // 14-bit angle
}

void sensors_poll(void)
{
    sensor_state_t st;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    st = s_st;
    xSemaphoreGive(s_mux);

    int64_t now = esp_timer_get_time();
    if (s_enc) {
        int a = read_encoder();
        if (a >= 0) {
            if (s_enc_last >= 0) {
                int d = a - s_enc_last;
                if (d > 8192) s_enc_turns--;
                else if (d < -8192) s_enc_turns++;
            }
            s_enc_last = a;
            int32_t counts = s_enc_turns * 16384 + a - s_enc_zero;
            st.pos_mm = counts / 16384.0f * (float)M_PI * WHEEL_DIAMETER_MM;
            st.encoder_ok = true;
        } else {
            st.encoder_ok = false;
        }
    }
    if (s_imu) {
        uint8_t b[12];
        if (reg_read(s_imu, 0x22, b, 12) == ESP_OK) {
            for (int k = 0; k < 3; ++k) {
                int16_t g = (int16_t)(b[2 * k] | (b[2 * k + 1] << 8));
                int16_t x = (int16_t)(b[6 + 2 * k] | (b[6 + 2 * k + 1] << 8));
                st.gyro_dps[k] = g * 0.00875f;   // 8.75 mdps/LSB at 250 dps
                st.accel_g[k] = x * 0.000061f;   // 0.061 mg/LSB at 2 g
            }
            st.tilt_deg = atan2f(st.accel_g[0], st.accel_g[2]) * 57.2958f;   // pitch about the axle: board x = scan direction
            st.imu_ok = true;
        }
    }
    float dt = (now - s_last_us) * 1e-6f;
    if (dt > 0.02f) {
        float v = (st.pos_mm - s_last_pos) / dt;
        st.speed_mm_s = 0.7f * st.speed_mm_s + 0.3f * v;
        s_last_pos = st.pos_mm;
        s_last_us = now;
    }
    xSemaphoreTake(s_mux, portMAX_DELAY);
    s_st = st;
    xSemaphoreGive(s_mux);
}

void sensors_slow_poll(void)
{
    int raw = 0, mv = 0;
    float vb = 0, tc = 0;
    if (adc_oneshot_read(s_adc, ADC_CH_VBAT, &raw) == ESP_OK) {
        if (s_cali) adc_cali_raw_to_voltage(s_cali, raw, &mv); else mv = raw * 3100 / 4095;
        vb = mv * 2.0f / 1000.0f;
    }
    if (adc_oneshot_read(s_adc, ADC_CH_TRA_TEMP, &raw) == ESP_OK) {
        if (s_cali) adc_cali_raw_to_voltage(s_cali, raw, &mv); else mv = raw * 3100 / 4095;
        // TRA_240_097 temperature sensor: linear output; calibrate offset/slope at bring-up (placeholder 10 mV/K, 0.75 V @ 25 C)
        tc = 25.0f + (mv - 750) / 10.0f;
    }
    xSemaphoreTake(s_mux, portMAX_DELAY);
    s_st.vbat_v = vb;
    s_st.tra_temp_c = tc;
    s_st.usb_power = gpio_get_level(PIN_USB_PG_N) == 0;
    xSemaphoreGive(s_mux);
}

void sensors_zero_position(void)
{
    xSemaphoreTake(s_mux, portMAX_DELAY);
    s_enc_zero = s_enc_turns * 16384 + (s_enc_last < 0 ? 0 : s_enc_last);
    s_st.pos_mm = 0;
    s_last_pos = 0;
    xSemaphoreGive(s_mux);
}

void sensors_get(sensor_state_t *out)
{
    xSemaphoreTake(s_mux, portMAX_DELAY);
    *out = s_st;
    xSemaphoreGive(s_mux);
}
