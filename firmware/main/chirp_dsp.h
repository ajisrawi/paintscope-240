#pragma once
#include <stdint.h>
#include <stdbool.h>
#include "ad7380_capture.h"

#define CHIRP_MAX_SAMPLES 512

// Chirp framing + coherent averaging. The chirp step clock (TXDATA) and the ADC clock come from the
// same ESP32 PLL, so the chirp period is an exact integer number of ADC samples (period). The chirp
// boundary phase is found once by folding the sync channel (MUXOUT ramp-complete) and, as a fallback,
// the TX power-detector channel, over many periods.
typedef struct {
    uint16_t period;      // ADC samples per chirp period
    uint16_t skip;        // samples discarded after the frequency reset (PLL settling)
    uint16_t n_avg;       // chirps averaged per output frame
} dsp_cfg_t;

typedef struct {
    uint32_t seq;
    uint16_t n;           // samples per chirp delivered (period - skip)
    uint16_t n_avg;
    int32_t i_sum[CHIRP_MAX_SAMPLES];
    int32_t q_sum[CHIRP_MAX_SAMPLES];
    int16_t pd_mean;      // TX power detector (mean over the chirp)
    int16_t clip;         // samples near full scale in this frame
    uint16_t sync_phase;  // detected chirp boundary (sample index modulo period)
    uint8_t sync_method;  // 0 = not locked, 1 = MUXOUT pulse, 2 = power-detector step
} avg_chirp_t;

void dsp_init(const dsp_cfg_t *cfg);
void dsp_resync(void);
bool dsp_locked(void);
// Consume n ADC frames; invokes cb for every completed averaged chirp.
void dsp_feed(const adc_frame_t *f, size_t n, void (*cb)(const avg_chirp_t *, void *), void *ctx);

// Quick on-device range estimate from an averaged chirp: returns the strongest beat bin (with
// parabolic interpolation) beyond min_bin, and its magnitude. Used for the OLED live view only;
// the PC software does the full layered-model fit.
float dsp_peak_bin(const avg_chirp_t *c, int min_bin, float *mag);
