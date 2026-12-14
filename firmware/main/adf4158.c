// ADF4158 FMCW synthesizer driver (register map per ADF4158 data sheet Rev. I).
#include "adf4158.h"
#include "board.h"
#include <math.h>
#include "esp_rom_sys.h"
#include "esp_log.h"

static const char *TAG = "adf4158";
static chirp_plan_t s_plan;

#define B(n) (1u << (n))

static void wr(uint32_t w)
{
    gpio_set_level(PIN_PLL_LE, 0);
    for (int i = 31; i >= 0; --i) {
        gpio_set_level(PIN_PLL_DATA, (w >> i) & 1);
        esp_rom_delay_us(1);
        gpio_set_level(PIN_PLL_CLK, 1);
        esp_rom_delay_us(1);
        gpio_set_level(PIN_PLL_CLK, 0);
    }
    esp_rom_delay_us(1);
    gpio_set_level(PIN_PLL_LE, 1);   // latch
    esp_rom_delay_us(2);
    gpio_set_level(PIN_PLL_LE, 0);
}

esp_err_t adf4158_init_gpio(void)
{
    gpio_config_t o = {
        .pin_bit_mask = BIT64(PIN_PLL_CLK) | BIT64(PIN_PLL_DATA) | BIT64(PIN_PLL_LE) | BIT64(PIN_PLL_TXDATA),
        .mode = GPIO_MODE_OUTPUT,
    };
    ESP_ERROR_CHECK(gpio_config(&o));
    gpio_config_t i = { .pin_bit_mask = BIT64(PIN_PLL_MUX), .mode = GPIO_MODE_INPUT };
    ESP_ERROR_CHECK(gpio_config(&i));
    gpio_set_level(PIN_PLL_CLK, 0);
    gpio_set_level(PIN_PLL_DATA, 0);
    gpio_set_level(PIN_PLL_LE, 0);
    gpio_set_level(PIN_PLL_TXDATA, 0);
    return ESP_OK;
}

esp_err_t adf4158_plan(const chirp_cfg_t *c, chirp_plan_t *p)
{
    const double fpfd = ADF4158_PFD_HZ, mod = 33554432.0;   // 2^25
    double f0 = c->rf_start_hz / TRA_DIVIDE, f1 = c->rf_stop_hz / TRA_DIVIDE;
    if (f0 < 500e6 || f1 > 6.1e9 || c->steps < 2 || c->steps > 1048575) return ESP_ERR_INVALID_ARG;

    double n0 = f0 / fpfd;
    p->int_start = (uint32_t)floor(n0);
    p->frac_start = (uint32_t)llround((n0 - p->int_start) * mod);
    if (p->frac_start >= (uint32_t)mod) { p->int_start++; p->frac_start -= (uint32_t)mod; }
    if (p->int_start < 75) return ESP_ERR_INVALID_ARG;      // 8/9 prescaler minimum

    // deviation per step: fDEV = fPFD / 2^25 * DEV * 2^DEV_OFFSET
    double dev_total = (f1 - f0) / c->steps * mod / fpfd;
    uint32_t off = 0;
    while (dev_total / (double)(1u << off) > 32767.0 && off < 15) off++;
    p->dev_offset = off;
    p->dev = (uint32_t)lround(dev_total / (double)(1u << off));
    p->steps = c->steps;

    // step timer = CLK1 * CLK2 / fPFD, CLK2 = 1 (ramp divider mode)
    p->ext_step_hz = c->ext_step_hz;
    long clk1 = lround((c->ext_step_hz > 0 ? 1.0 / c->ext_step_hz : c->step_time_s) * fpfd);
    if (clk1 < 1) clk1 = 1;
    if (clk1 > 4095) return ESP_ERR_INVALID_ARG;
    p->clk1 = (uint32_t)clk1;
    double t_step = clk1 / fpfd;
    // ramp delay counted in PFD*CLK1 clocks
    long dw = c->ext_step_hz > 0 ? 0 : lround(c->gap_time_s / t_step);
    if (dw < 0) dw = 0;
    if (dw > 4095) dw = 4095;
    p->delay_word = (uint32_t)dw;

    double fstep = fpfd / mod * p->dev * (double)(1u << off);
    p->rf_start_hz = (p->int_start + p->frac_start / mod) * fpfd * TRA_DIVIDE;
    p->bandwidth_hz = fstep * p->steps * TRA_DIVIDE;
    p->rf_stop_hz = p->rf_start_hz + p->bandwidth_hz;
    p->ramp_time_s = t_step * p->steps;
    p->period_s = p->ramp_time_s + t_step * p->delay_word;

    uint32_t frac_msb = p->frac_start >> 13, frac_lsb = p->frac_start & 0x1FFF;
    // R7 delay: ramp delay on, delay clock = PFD*CLK1
    p->regs[0] = (p->delay_word ? B(17) | B(16) : 0) | ((p->delay_word & 0xFFF) << 3) | 7;
    // R6 step words (STEP SEL 0 and 1)
    p->regs[1] = ((p->steps & 0xFFFFF) << 3) | 6;
    p->regs[2] = B(23) | ((p->steps & 0xFFFFF) << 3) | 6;
    // R5 deviation words (DEV SEL 0 and 1)
    uint32_t r5 = (p->ext_step_hz > 0 ? B(29) : 0) | ((p->dev_offset & 0xF) << 19) | ((p->dev & 0xFFFF) << 3) | 5;
    p->regs[3] = r5;
    p->regs[4] = r5 | B(23);
    // R4: readback field = 11 (ramp complete on MUXOUT with R0 MUXOUT=1111), CLK DIV MODE = 11 ramp divider, CLK2 = 1
    p->regs[5] = (3u << 21) | (3u << 19) | (1u << 7) | 4;
    // R3: N SEL, continuous sawtooth (RM=00), LDP=1, PD polarity NEGATIVE (inverting active loop filter)
    p->regs[6] = B(15) | B(7) | 3;
    // R2: CP 2.5 mA (code 7 with 5.1k RSET), prescaler 8/9, R = 2, CLK1
    p->regs[7] = (7u << 24) | B(22) | (2u << 15) | ((p->clk1 & 0xFFF) << 3) | 2;
    // R1: LSB FRAC
    p->regs[8] = (frac_lsb << 15) | 1;
    // R0: ramp on, MUXOUT = 1111 (readback / ramp complete), INT, FRAC MSB
    p->r0_ramp_on = B(31) | (0xFu << 27) | ((p->int_start & 0xFFF) << 15) | (frac_msb << 3) | 0;
    return ESP_OK;
}

esp_err_t adf4158_program(const chirp_plan_t *p)
{
    s_plan = *p;
    for (int i = 0; i < 9; ++i) wr(p->regs[i]);       // data sheet order: R7, R6x2, R5x2, R4, R3, R2, R1
    wr(p->r0_ramp_on & ~B(31));                       // lock at start frequency first
    esp_rom_delay_us(500);
    // counter reset pulse then ramp on
    wr(p->regs[6] | B(3));
    wr(p->regs[6]);
    wr(p->r0_ramp_on);
    ESP_LOGI(TAG, "chirp %.3f-%.3f GHz, %u steps x %.2f us, period %.1f us (INT %u FRAC %u DEV %u<<%u)",
             p->rf_start_hz / 1e9, p->rf_stop_hz / 1e9, (unsigned)p->steps, p->ramp_time_s / p->steps * 1e6,
             p->period_s * 1e6, (unsigned)p->int_start, (unsigned)p->frac_start, (unsigned)p->dev, (unsigned)p->dev_offset);
    return ESP_OK;
}

void adf4158_ramp(bool on)
{
    wr(on ? s_plan.r0_ramp_on : (s_plan.r0_ramp_on & ~B(31)));
}

void adf4158_power_down(void)
{
    wr(s_plan.regs[6] | B(5) | B(4));  // power-down + CP three-state
}
