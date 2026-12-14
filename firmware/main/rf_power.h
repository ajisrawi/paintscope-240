#pragma once
#include <stdbool.h>
#include "esp_err.h"

// TRA_240_097 power sequencing: rail first (3V3_RF via LT3045), then translator enable, then
// VCO/divider, then PLL lock, then RX/TX. No TRA input is driven before VCC is up (translator Ioff).
esp_err_t rf_power_init(void);
esp_err_t rf_power_on(void);
void rf_power_off(void);
bool rf_is_on(void);
void rf_tx_enable(bool on);
