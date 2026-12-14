#pragma once
#include <stdint.h>
#include <stdbool.h>
#include "esp_err.h"
#include "driver/i2c_master.h"

typedef struct {
    float pos_mm;          // distance travelled along the scan line (wheel encoder)
    float speed_mm_s;
    float gyro_dps[3];
    float accel_g[3];
    float tilt_deg;        // pitch along the scan direction (panel curvature from d(pitch)/d(pos))
    bool encoder_ok, imu_ok;
    float vbat_v;
    float tra_temp_c;
    bool usb_power;
} sensor_state_t;

esp_err_t sensors_init(void);
i2c_master_bus_handle_t sensors_bus(void);
void sensors_poll(void);              // call at ~200 Hz
void sensors_zero_position(void);
void sensors_get(sensor_state_t *out);
void sensors_slow_poll(void);         // battery / temperature, ~2 Hz
