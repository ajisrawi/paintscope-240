#include "chirp_dsp.h"
#include <string.h>
#include <math.h>
#include <stdlib.h>
#include "esp_log.h"

static const char *TAG = "dsp";

#define FOLD_PERIODS 96

static dsp_cfg_t s_cfg;
static int32_t s_fold_c[CHIRP_MAX_SAMPLES], s_fold_d[CHIRP_MAX_SAMPLES];
static uint32_t s_fold_count;          // samples folded so far
static uint32_t s_pos;                 // sample counter modulo period (relative to stream start)
static int s_phase = -1;               // chirp boundary in [0, period)
static uint8_t s_method;
static avg_chirp_t s_acc;
static uint16_t s_avg_done;
static int64_t s_pd_acc;
static uint32_t s_pd_n;
static uint32_t s_seq;

void dsp_init(const dsp_cfg_t *cfg)
{
    s_cfg = *cfg;
    if (s_cfg.period > CHIRP_MAX_SAMPLES) s_cfg.period = CHIRP_MAX_SAMPLES;
    if (s_cfg.skip >= s_cfg.period) s_cfg.skip = 0;
    if (s_cfg.n_avg == 0) s_cfg.n_avg = 1;
    dsp_resync();
}

void dsp_resync(void)
{
    memset(s_fold_c, 0, sizeof s_fold_c);
    memset(s_fold_d, 0, sizeof s_fold_d);
    s_fold_count = 0;
    s_pos = 0;
    s_phase = -1;
    s_method = 0;
    memset(&s_acc, 0, sizeof s_acc);
    s_avg_done = 0;
    s_pd_acc = 0;
    s_pd_n = 0;
}

bool dsp_locked(void) { return s_phase >= 0; }

static void find_phase(void)
{
    const int P = s_cfg.period;
    // 1) MUXOUT ramp-complete pulse: folded sync channel has one clear maximum
    int32_t mx = INT32_MIN, mn = INT32_MAX; int imx = 0;
    int64_t mean = 0;
    for (int k = 0; k < P; ++k) {
        mean += s_fold_c[k];
        if (s_fold_c[k] > mx) { mx = s_fold_c[k]; imx = k; }
        if (s_fold_c[k] < mn) mn = s_fold_c[k];
    }
    mean /= P;
    // pulse must stand clearly above the baseline (> 1/8 of the MUXOUT swing, folded)
    if ((int64_t)mx - mean > (int64_t)FOLD_PERIODS * 1500) {
        s_phase = (imx + 1) % P;     // next chirp starts right after the ramp-complete pulse
        s_method = 1;
    } else {
        // 2) power detector: the TX output power changes with frequency; the biggest jump marks the reset
        int64_t best = -1; int ib = 0;
        for (int k = 0; k < P; ++k) {
            int64_t dlt = llabs((int64_t)s_fold_d[k] - s_fold_d[(k + P - 1) % P]);
            if (dlt > best) { best = dlt; ib = k; }
        }
        s_phase = ib;
        s_method = 2;
    }
    ESP_LOGI(TAG, "chirp sync phase %d (method %d, sync swing %ld)", s_phase, s_method, (long)(mx - mn) / FOLD_PERIODS);
}

void dsp_feed(const adc_frame_t *f, size_t n, void (*cb)(const avg_chirp_t *, void *), void *ctx)
{
    const uint32_t P = s_cfg.period;
    for (size_t k = 0; k < n; ++k) {
        const adc_frame_t *x = &f[k];
        if (s_phase < 0) {
            s_fold_c[s_pos] += x->c;
            s_fold_d[s_pos] += x->d;
            if (++s_pos >= P) s_pos = 0;
            if (++s_fold_count >= (uint32_t)FOLD_PERIODS * P) find_phase();
            continue;
        }
        // index within the chirp
        int idx = (int)s_pos - s_phase;
        if (idx < 0) idx += P;
        if (++s_pos >= P) s_pos = 0;

        if (idx >= s_cfg.skip) {
            int j = idx - s_cfg.skip;
            s_acc.i_sum[j] += x->a;
            s_acc.q_sum[j] += x->b;
            if (abs(x->a) > 32000 || abs(x->b) > 32000) s_acc.clip++;
            s_pd_acc += x->d;
            s_pd_n++;
        }
        if (idx == (int)P - 1) {                 // end of one chirp
            if (++s_avg_done >= s_cfg.n_avg) {
                s_acc.seq = s_seq++;
                s_acc.n = (uint16_t)(P - s_cfg.skip);
                s_acc.n_avg = s_avg_done;
                s_acc.pd_mean = s_pd_n ? (int16_t)(s_pd_acc / (int64_t)s_pd_n) : 0;
                s_acc.sync_phase = (uint16_t)s_phase;
                s_acc.sync_method = s_method;
                cb(&s_acc, ctx);
                memset(s_acc.i_sum, 0, sizeof(int32_t) * P);
                memset(s_acc.q_sum, 0, sizeof(int32_t) * P);
                s_acc.clip = 0;
                s_avg_done = 0;
                s_pd_acc = 0;
                s_pd_n = 0;
            }
        }
    }
}

// --- small radix-2 FFT for the live view ---
static void fft(float *re, float *im, int n)
{
    for (int i = 1, j = 0; i < n; ++i) {
        int bit = n >> 1;
        for (; j & bit; bit >>= 1) j ^= bit;
        j ^= bit;
        if (i < j) { float t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; }
    }
    for (int len = 2; len <= n; len <<= 1) {
        float ang = -2.0f * (float)M_PI / len, wr = cosf(ang), wi = sinf(ang);
        for (int i = 0; i < n; i += len) {
            float cr = 1, ci = 0;
            for (int k = 0; k < len / 2; ++k) {
                int a = i + k, b = a + len / 2;
                float tr = re[b] * cr - im[b] * ci, ti = re[b] * ci + im[b] * cr;
                re[b] = re[a] - tr; im[b] = im[a] - ti;
                re[a] += tr; im[a] += ti;
                float ncr = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = ncr;
            }
        }
    }
}

float dsp_peak_bin(const avg_chirp_t *c, int min_bin, float *mag)
{
    enum { N = 1024 };
    static float re[N], im[N], m[N / 2];
    memset(re, 0, sizeof re);
    memset(im, 0, sizeof im);
    int n = c->n < N ? c->n : N;
    for (int k = 0; k < n; ++k) {
        float w = 0.5f - 0.5f * cosf(2.0f * (float)M_PI * k / (n - 1));
        re[k] = w * c->i_sum[k] / (float)c->n_avg;
        im[k] = w * c->q_sum[k] / (float)c->n_avg;
    }
    fft(re, im, N);
    int best = min_bin;
    for (int k = 0; k < N / 2; ++k) m[k] = sqrtf(re[k] * re[k] + im[k] * im[k]);
    for (int k = min_bin; k < N / 2 - 1; ++k) if (m[k] > m[best]) best = k;
    float d = 0;
    if (best > 0 && best < N / 2 - 1) {
        float a = m[best - 1], b = m[best], cc = m[best + 1], den = a - 2 * b + cc;
        if (fabsf(den) > 1e-9f) d = 0.5f * (a - cc) / den;
    }
    if (mag) *mag = m[best];
    return (best + d) * (float)c->n / N;   // in units of "natural" bins (cycles per chirp)
}
