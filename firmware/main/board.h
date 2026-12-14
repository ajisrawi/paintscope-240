// PaintScope main board (PaintScope-Main rev A) - ESP32-S3-WROOM-1-N16R8 pin map.
// Must match hardware/gen/design.mjs (U14).
#pragma once
#include "driver/gpio.h"

// TRA_240_097 enables, through SN74LVC8T245 (A side = 3V3_DIG, B side = 3V3_RF, OE active low)
#define PIN_TXEN        GPIO_NUM_4
#define PIN_RXEN        GPIO_NUM_5
#define PIN_VCOEN       GPIO_NUM_6
#define PIN_DIVEN       GPIO_NUM_7
#define PIN_RCP         GPIO_NUM_15   // high = 45 GHz (wide) tuning mode
#define PIN_RF_OE_N     GPIO_NUM_16   // translator output enable, 10k pull-up -> disabled at reset
#define PIN_RF_EN       GPIO_NUM_17   // LT3045 3V3_RF enable, 100k pull-down
#define PIN_RF_PG       GPIO_NUM_18   // LT3045 power good (open drain, 10k pull-up)

// AD7380-4 (1-wire SDOA): I2S0 TDM RX master; WS = CS, BCLK = SCLK, DIN = SDOA. SDI bit-banged for config.
#define PIN_ADC_CS      GPIO_NUM_10
#define PIN_ADC_SDI     GPIO_NUM_11
#define PIN_ADC_SCLK    GPIO_NUM_12
#define PIN_ADC_SDOA    GPIO_NUM_13

// ADF4158 3-wire interface
#define PIN_PLL_CLK     GPIO_NUM_14
#define PIN_PLL_DATA    GPIO_NUM_21
#define PIN_PLL_LE      GPIO_NUM_47
#define PIN_PLL_MUX     GPIO_NUM_48   // MUXOUT (ramp complete), also sampled by ADC channel C
#define PIN_PLL_TXDATA  GPIO_NUM_38

// user I/O
#define PIN_BTN_SCAN    GPIO_NUM_39   // active low, 10k pull-up + 100n
#define PIN_BTN_MODE    GPIO_NUM_0    // active low, also BOOT strap
#define PIN_BUZZ        GPIO_NUM_45   // NPN low-side driver (strap: low at boot)
#define PIN_LED_STAT    GPIO_NUM_46   // green LED to GND via 1k
#define PIN_USB_PG_N    GPIO_NUM_3    // BQ24074 PGOOD# (low = USB power present)
#define PIN_I2C_SDA     GPIO_NUM_40
#define PIN_I2C_SCL     GPIO_NUM_41
#define PIN_IMU_INT1    GPIO_NUM_42

// analog (ADC1)
#define ADC_CH_VBAT     ADC_CHANNEL_1  // GPIO2, VBAT / 2 (470k/470k)
#define ADC_CH_TRA_TEMP ADC_CHANNEL_0  // GPIO1, TRA temperature sensor output (via 10k/10n)

// I2C addresses
#define I2C_ADDR_IMU     0x6A          // LSM6DSL, SA0 = GND
#define I2C_ADDR_ENCODER 0x40          // AS5048B on the wheel encoder board, A1 = A2 = GND
#define I2C_ADDR_OLED    0x3C          // SSD1306 module

// mechanics (enclosure model, see mechanical/enclosure.py)
#define WHEEL_DIAMETER_MM   14.0f      // encoder wheel
#define WHEEL_BASE_MM       64.0f      // front-to-rear wheel contact distance (datum baseline)
