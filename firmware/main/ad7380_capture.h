#pragma once
#include <stdint.h>
#include <stddef.h>
#include "esp_err.h"

// One AD7380-4 conversion set (simultaneous sample of the four channels), 16-bit two's complement.
typedef struct __attribute__((packed)) {
    int16_t pad;   // slot 0: CS high (no data)
    int16_t a;     // IF I
    int16_t b;     // IF Q
    int16_t c;     // chirp sync (MUXOUT ramp-complete, divided)
    int16_t d;     // TX power detector
} adc_frame_t;

#define ADC_SAMPLE_RATE_HZ  250000
#define ADC_FRAMES_PER_DMA  320

esp_err_t ad7380_configure(void);                 // bit-banged: hard reset, 1-wire SDOA, verify
esp_err_t ad7380_stream_start(void);              // I2S0 TDM RX master, WS = CS
esp_err_t ad7380_stream_stop(void);
// Blocks until a DMA buffer is ready; returns number of frames copied into dst.
size_t ad7380_read(adc_frame_t *dst, size_t max_frames, uint32_t timeout_ms);
