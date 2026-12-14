// AD7380-4 capture through the ESP32-S3 I2S peripheral in TDM mode.
//
// BCLK = 20 MHz (PLL_F160M / 8) drives SCLK, WS drives CS: one frame = 5 slots x 16 bit = 80 SCLK.
// WS is high for the first 16 SCLK (CS high: conversion runs, SDOA high-Z) and low for 64 SCLK in
// which the 1-wire SDOA output shifts out channels A, B, C, D (MSB first). Frame rate = 250 kSPS.
// SDI is held low while streaming, which the ADC reads as a "no-op / read conversion" command.
#include "ad7380_capture.h"
#include "board.h"
#include "driver/i2s_tdm.h"
#include "esp_rom_sys.h"
#include "esp_log.h"

static const char *TAG = "ad7380";
static i2s_chan_handle_t s_rx;

// Bring-up knobs: AD7380 shifts data on SCLK rising and holds it valid across both edges, so the
// default I2S rising-edge sampling with no bit shift captures the MSB first. Change if the scope says otherwise.
#ifndef ADC_BIT_SHIFT
#define ADC_BIT_SHIFT 0
#endif
#ifndef ADC_BCLK_INV
#define ADC_BCLK_INV 0
#endif

#define REG_WR(addr, data) (uint16_t)(0x8000u | ((addr) << 12) | ((data) & 0xFFF))
#define REG_RD(addr)       (uint16_t)((addr) << 12)

static uint16_t spi16(uint16_t out)
{
    uint16_t in = 0;
    gpio_set_level(PIN_ADC_CS, 0);
    esp_rom_delay_us(1);
    for (int i = 15; i >= 0; --i) {
        gpio_set_level(PIN_ADC_SDI, (out >> i) & 1);
        in = (uint16_t)((in << 1) | gpio_get_level(PIN_ADC_SDOA));  // bit valid before the rising edge
        gpio_set_level(PIN_ADC_SCLK, 1);                             // ADC shifts next SDOA bit
        esp_rom_delay_us(1);
        gpio_set_level(PIN_ADC_SCLK, 0);                             // ADC latches SDI
        esp_rom_delay_us(1);
    }
    gpio_set_level(PIN_ADC_SDI, 0);
    gpio_set_level(PIN_ADC_CS, 1);
    esp_rom_delay_us(2);
    return in;
}

esp_err_t ad7380_configure(void)
{
    gpio_config_t o = { .pin_bit_mask = BIT64(PIN_ADC_CS) | BIT64(PIN_ADC_SCLK) | BIT64(PIN_ADC_SDI), .mode = GPIO_MODE_OUTPUT };
    gpio_config(&o);
    gpio_config_t i = { .pin_bit_mask = BIT64(PIN_ADC_SDOA), .mode = GPIO_MODE_INPUT, .pull_down_en = 1 };
    gpio_config(&i);
    gpio_set_level(PIN_ADC_CS, 1);
    gpio_set_level(PIN_ADC_SCLK, 0);
    gpio_set_level(PIN_ADC_SDI, 0);
    esp_rom_delay_us(100);

    spi16(REG_WR(2, 0x0FF));          // CONFIG2: hard reset
    esp_rom_delay_us(2000);
    spi16(REG_WR(1, 0x000));          // CONFIG1: no oversampling, normal resolution, no CRC
    spi16(REG_WR(2, 0x100));          // CONFIG2: SDO = 01 -> 1-wire on SDOA
    spi16(REG_RD(2));                 // request readback of CONFIG2
    uint16_t v = spi16(0x0000);
    ESP_LOGI(TAG, "CONFIG2 readback 0x%04x", v);
    if ((v & 0x0300) != 0x0100) {
        ESP_LOGW(TAG, "AD7380 not responding as expected (got 0x%04x)", v);
        return ESP_ERR_INVALID_RESPONSE;
    }
    return ESP_OK;
}

esp_err_t ad7380_stream_start(void)
{
    if (s_rx) return ESP_OK;
    i2s_chan_config_t cc = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    cc.dma_desc_num = 12;
    cc.dma_frame_num = ADC_FRAMES_PER_DMA;          // 320 frames x 10 B = 3200 B per DMA buffer (1.28 ms)
    ESP_ERROR_CHECK(i2s_new_channel(&cc, NULL, &s_rx));

    i2s_tdm_config_t tc = {
        .clk_cfg = {
            .sample_rate_hz = ADC_SAMPLE_RATE_HZ,
            .clk_src = I2S_CLK_SRC_PLL_160M,
            .mclk_multiple = (i2s_mclk_multiple_t)320,    // MCLK 80 MHz -> BCLK 20 MHz (80 bits / frame)
        },
        .slot_cfg = {
            .data_bit_width = I2S_DATA_BIT_WIDTH_16BIT,
            .slot_bit_width = I2S_SLOT_BIT_WIDTH_16BIT,
            .slot_mode = I2S_SLOT_MODE_STEREO,
            .slot_mask = I2S_TDM_SLOT0 | I2S_TDM_SLOT1 | I2S_TDM_SLOT2 | I2S_TDM_SLOT3 | I2S_TDM_SLOT4,
            .ws_width = 16,
            .ws_pol = true,              // WS (= CS) high during slot 0
            .bit_shift = ADC_BIT_SHIFT,
            .left_align = false,
            .big_endian = false,
            .bit_order_lsb = false,
            .skip_mask = false,
            .total_slot = 5,
        },
        .gpio_cfg = {
            .mclk = I2S_GPIO_UNUSED,
            .bclk = PIN_ADC_SCLK,
            .ws = PIN_ADC_CS,
            .dout = I2S_GPIO_UNUSED,
            .din = PIN_ADC_SDOA,
            .invert_flags = { .mclk_inv = false, .bclk_inv = ADC_BCLK_INV, .ws_inv = false },
        },
    };
    ESP_ERROR_CHECK(i2s_channel_init_tdm_mode(s_rx, &tc));
    ESP_ERROR_CHECK(i2s_channel_enable(s_rx));
    ESP_LOGI(TAG, "streaming %d SPS", ADC_SAMPLE_RATE_HZ);
    return ESP_OK;
}

esp_err_t ad7380_stream_stop(void)
{
    if (!s_rx) return ESP_OK;
    i2s_channel_disable(s_rx);
    i2s_del_channel(s_rx);
    s_rx = NULL;
    // give the pins back to GPIO so the ADC can be reconfigured / parked
    gpio_set_direction(PIN_ADC_CS, GPIO_MODE_OUTPUT);
    gpio_set_level(PIN_ADC_CS, 1);
    return ESP_OK;
}

size_t ad7380_read(adc_frame_t *dst, size_t max_frames, uint32_t timeout_ms)
{
    if (!s_rx) return 0;
    size_t got = 0;
    if (i2s_channel_read(s_rx, dst, max_frames * sizeof(adc_frame_t), &got, timeout_ms) != ESP_OK) return 0;
    return got / sizeof(adc_frame_t);
}
