#include "rf_power.h"
#include "board.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"

static const char *TAG = "rf";
static bool s_on;

static void enables_low(void)
{
    gpio_set_level(PIN_TXEN, 0);
    gpio_set_level(PIN_RXEN, 0);
    gpio_set_level(PIN_VCOEN, 0);
    gpio_set_level(PIN_DIVEN, 0);
    gpio_set_level(PIN_RCP, 0);
}

esp_err_t rf_power_init(void)
{
    gpio_config_t o = {
        .pin_bit_mask = BIT64(PIN_TXEN) | BIT64(PIN_RXEN) | BIT64(PIN_VCOEN) | BIT64(PIN_DIVEN) | BIT64(PIN_RCP) |
                        BIT64(PIN_RF_OE_N) | BIT64(PIN_RF_EN),
        .mode = GPIO_MODE_OUTPUT,
    };
    ESP_ERROR_CHECK(gpio_config(&o));
    gpio_config_t i = { .pin_bit_mask = BIT64(PIN_RF_PG), .mode = GPIO_MODE_INPUT };
    ESP_ERROR_CHECK(gpio_config(&i));
    gpio_set_level(PIN_RF_OE_N, 1);
    gpio_set_level(PIN_RF_EN, 0);
    enables_low();
    s_on = false;
    return ESP_OK;
}

esp_err_t rf_power_on(void)
{
    if (s_on) return ESP_OK;
    enables_low();
    gpio_set_level(PIN_RF_OE_N, 1);
    gpio_set_level(PIN_RF_EN, 1);
    int t = 0;
    while (!gpio_get_level(PIN_RF_PG) && t < 100) { vTaskDelay(pdMS_TO_TICKS(1)); t++; }
    if (!gpio_get_level(PIN_RF_PG)) {
        ESP_LOGE(TAG, "3V3_RF power-good timeout");
        gpio_set_level(PIN_RF_EN, 0);
        return ESP_ERR_TIMEOUT;
    }
    vTaskDelay(pdMS_TO_TICKS(5));
    gpio_set_level(PIN_RF_OE_N, 0);          // translator drives the (low) enables now that VCCB is up
    vTaskDelay(pdMS_TO_TICKS(1));
    gpio_set_level(PIN_RCP, 1);              // 45 GHz wide-tuning mode
    gpio_set_level(PIN_VCOEN, 1);
    gpio_set_level(PIN_DIVEN, 1);            // divider output feeds the ADF4158
    gpio_set_level(PIN_RXEN, 1);
    vTaskDelay(pdMS_TO_TICKS(2));
    s_on = true;
    ESP_LOGI(TAG, "radar rail on after %d ms", t);
    return ESP_OK;
}

void rf_tx_enable(bool on)
{
    if (s_on) gpio_set_level(PIN_TXEN, on);
}

void rf_power_off(void)
{
    enables_low();
    vTaskDelay(pdMS_TO_TICKS(1));
    gpio_set_level(PIN_RF_OE_N, 1);
    gpio_set_level(PIN_RF_EN, 0);
    s_on = false;
}

bool rf_is_on(void) { return s_on; }
