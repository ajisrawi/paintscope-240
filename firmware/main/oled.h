#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "driver/i2c_master.h"

esp_err_t oled_init(i2c_master_bus_handle_t bus);
bool oled_present(void);
void oled_clear(void);
void oled_text(int col, int row, const char *s, bool big);    // col: pixels, row: 8-px page (0..7)
void oled_bar(int x, int row, int w, float frac);              // horizontal bar in one page
void oled_plot(int row0, int rows, const float *y, int n, float ymin, float ymax);
void oled_flush(void);
