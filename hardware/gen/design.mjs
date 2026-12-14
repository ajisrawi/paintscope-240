// Car paint / filler radar scanner ("PaintScope") - main board netlist.
// Single source of truth for the OpenSchematic design and OpenBoard layout (see build.mjs).
//
// Pins are given by pin NUMBER (string). Every visible pin of every symbol must appear in `pins`
// or in `nc` - build.mjs fails otherwise, so nothing is left floating by accident.
// Hidden (stacked) KiCad pins share the location of a visible pin and are connected by it.
//
// Units: schematic placement is automatic; `pcb` = [x mm, y mm, rot deg] and `side` set the layout.

const fpR = 'R_0402_1005Metric', fpC = 'C_0402_1005Metric', fpC6 = 'C_0603_1608Metric', fpC8 = 'C_0805_2012Metric';

/** Two-pin helpers. */
const R = (ref, value, a, b, page, extra = {}) => ({ ref, sym: 'OpenSch:R', value, fp: fpR, page, pins: { 1: a, 2: b }, ...extra });
const C = (ref, value, a, b, page, extra = {}) => ({ ref, sym: 'OpenSch:C', value, fp: /µ/.test(value) && parseFloat(value) >= 22 ? fpC8 : /µ/.test(value) && parseFloat(value) >= 4.7 ? fpC6 : fpC, page, pins: { 1: a, 2: b }, ...extra });

export const BOARD = { name: 'PaintScope-Main', width: 110, height: 60, layers: 4,
  // 0.4 mm-pitch parts: their signal nets get a 0.1 / 0.1 mm class (a 0.15 mm track cannot leave a 0.4 mm-pitch pad
  // with 0.13 mm to the neighbouring pad)
  finePitch: ['U8'],
  // pads of one net that the part joins internally (tact-switch contacts 1-1, 2-2): DRC open waived, no copper bridge
  bridgeNets: ['BTN_SCAN', 'BTN_MODE', 'EN', 'BOOT'],
  // no routing on In2 under the TRA exposed pad: its thermal vias are through holes the router does not see there
  routeKeepouts: [['In2.Cu', 57.9, 15.9, 62.1, 20.1]],
  // extra clearance for nets that otherwise land a hair short at fine-pitch connector pads
  netClearance: { VBUS: 0.15 } };

export const PAGES = ['POWER', 'RF_PLL', 'IF_ADC', 'MCU', 'USER_IO'];

export const parts = [
  // ───────────────────────────── POWER ─────────────────────────────
  { ref: 'J1', sym: 'Connector:USB_C_Receptacle_USB2.0_14P', value: 'USB-C', fp: 'USB_C_Receptacle_HRO_TYPE-C-31-M-12', mpn: 'HRO TYPE-C-31-M-12', page: 'POWER',
    pins: { A4: 'VBUS', A1: 'GND', A5: 'CC1', B5: 'CC2', A6: 'USB_DP', B6: 'USB_DP', A7: 'USB_DN', B7: 'USB_DN', SH: 'GND' }, pcb: [4.2, 46, 270] },
  R('R1', '5.1k', 'CC1', 'GND', 'POWER'),
  R('R2', '5.1k', 'CC2', 'GND', 'POWER'),
  { ref: 'U1', sym: 'Power_Protection:USBLC6-2SC6', value: 'USBLC6-2SC6', fp: 'SOT-23-6', mpn: 'ST USBLC6-2SC6', page: 'POWER',
    pins: { 1: 'USB_DP', 6: 'USB_DP', 3: 'USB_DN', 4: 'USB_DN', 2: 'GND', 5: 'VBUS' }, pcb: [10.5, 53, 0] },
  C('C1', '10µF', 'VBUS', 'GND', 'POWER'),
  { ref: 'U2', sym: 'Battery_Management:BQ24074RGT', value: 'BQ24074RGTR', fp: 'VQFN-16-1EP_3x3mm_P0.5mm_EP1.6x1.6mm', mpn: 'TI BQ24074RGTR', page: 'POWER',
    pins: { 13: 'VBUS', 10: 'VSYS', 2: 'VBAT', 1: 'CHG_TS', 4: 'GND', 5: 'VSYS', 6: 'GND', 7: 'PGOOD_N', 8: 'GND', 9: 'CHG_N', 12: 'CHG_ILIM', 14: 'CHG_TMR', 15: 'CHG_ITERM', 16: 'CHG_ISET', 17: 'GND' }, pcb: [28, 33, 0] },
  R('R3', '10k', 'CHG_TS', 'GND', 'POWER', { note: 'emulates 25 °C NTC (TS function unused)' }),
  R('R4', '1.15k 1%', 'CHG_ILIM', 'GND', 'POWER', { note: 'IIN max = 1610/R = 1.4 A' }),
  R('R5', '48.7k', 'CHG_TMR', 'GND', 'POWER', { note: 'safety timer' }),
  R('R6', '3.0k', 'CHG_ITERM', 'GND', 'POWER', { note: 'ITERM = 0.03*R/RISET = 90 mA' }),
  R('R7', '1.0k 1%', 'CHG_ISET', 'GND', 'POWER', { note: 'ICHG = 890/R = 0.89 A' }),
  C('C2', '10µF', 'VSYS', 'GND', 'POWER'),
  C('C3', '4.7µF', 'VBAT', 'GND', 'POWER'),
  { ref: 'D1', sym: 'Device:LED', value: 'RED', fp: 'LED_0603_1608Metric', page: 'POWER', pins: { 1: 'CHG_N', 2: 'LED_CHG_A' } },
  R('R8', '2.2k', 'VSYS', 'LED_CHG_A', 'POWER'),
  R('R9', '10k', 'PGOOD_N', 'USB_PG_N', 'POWER'),
  R('R10', '10k', 'USB_PG_N', '3V3_DIG', 'POWER'),

  // battery + protection (DW01A + FS8205A on the negative side; GND = pack minus P-)
  { ref: 'BT1', sym: 'Device:Battery_Cell', value: '18650 Li-ion 3500mAh', fp: 'BatteryHolder_Keystone_1042_1x18650', mpn: 'Keystone 1042 + Samsung INR18650-35E', page: 'POWER',
    pins: { 1: 'VBAT', 2: 'BAT_N' }, pcb: [57, 48, 0] },
  { ref: 'U3', sym: 'Battery_Management:DW01A', value: 'DW01A', fp: 'SOT-23-6', mpn: 'Fortune DW01A', page: 'POWER',
    pins: { 5: 'DW_VCC', 6: 'BAT_N', 1: 'DW_OD', 3: 'DW_OC', 2: 'DW_CS' }, nc: ['4'], pcb: [105, 47, 90] },
  R('R11', '100', 'VBAT', 'DW_VCC', 'POWER'),
  C('C4', '100nF', 'DW_VCC', 'BAT_N', 'POWER'),
  R('R12', '1k', 'DW_CS', 'GND', 'POWER'),
  { ref: 'Q1', sym: 'CarRadar:FS8205A', value: 'FS8205A', fp: 'TSSOP-8_4.4x3mm_P0.65mm', mpn: 'Fortune FS8205A (dual N-MOSFET, common drain)', page: 'POWER',
    pins: { 1: 'FET_D', 8: 'FET_D', 2: 'BAT_N', 3: 'BAT_N', 4: 'DW_OD', 5: 'DW_OC', 6: 'GND', 7: 'GND' }, pcb: [105, 40, 90] },

  // power switch, buck-boost 3.9 V pre-regulator
  { ref: 'SW1', sym: 'Switch:SW_SPDT', value: 'POWER', fp: 'SW_SPDT_PCM12', mpn: 'C&K PCM12SMTR', page: 'POWER',
    pins: { 1: 'VSYS', 2: 'PWR_EN', 3: 'GND' }, pcb: [37, 2.2, 180] },
  { ref: 'U4', sym: 'Regulator_Switching:TPS63000', value: 'TPS63000DRC', fp: 'Texas_DRC0010J_ThermalVias', mpn: 'TI TPS63000DRCR', page: 'POWER',
    pins: { 5: 'VSYS', 8: 'BB_VINA', 6: 'PWR_EN', 7: 'VSYS', 4: 'BB_L1', 2: 'BB_L2', 1: 'VPRE', 10: 'BB_FB', 3: 'GND', 9: 'GND' }, pcb: [35, 24, 0] },
  R('R14', '100', 'VSYS', 'BB_VINA', 'POWER'),
  C('C5', '100nF', 'BB_VINA', 'GND', 'POWER'),
  { ref: 'L1', sym: 'OpenSch:L', value: '2.2µH', fp: 'L_Coilcraft_XAL4020-XXX', mpn: 'Coilcraft XAL4020-222MEC', page: 'POWER', pins: { 1: 'BB_L1', 2: 'BB_L2' }, pcb: [40, 24, 0] },
  R('R15', '680k 1%', 'VPRE', 'BB_FB', 'POWER', { note: 'VOUT = 0.5*(1+680/100) = 3.9 V' }),
  R('R16', '100k 1%', 'BB_FB', 'GND', 'POWER'),
  C('C6', '10µF', 'VSYS', 'GND', 'POWER'),
  C('C7', '22µF', 'VPRE', 'GND', 'POWER'),
  C('C8', '22µF', 'VPRE', 'GND', 'POWER'),

  // LT3045 #1: 3V3_RF (radar chip, loop filter op-amp, translator B side) - switched by MCU
  { ref: 'U5', sym: 'Regulator_Linear:LT3045xDD', value: 'LT3045EDD', fp: 'DFN-10-1EP_3x3mm_P0.5mm_EP1.65x2.38mm', mpn: 'ADI LT3045EDD#PBF', page: 'POWER',
    pins: { 1: 'VPRE', 3: 'RF_EN', 4: 'RF_PG', 5: 'GND', 6: 'RF_PGFB', 7: 'RF_SET', 8: 'GND', 9: '3V3_RF', 10: '3V3_RF' }, pcb: [48, 32, 0] },
  R('R17', '33.2k 1%', 'RF_SET', 'GND', 'POWER', { note: 'VOUT = 100 µA * R = 3.32 V' }),
  C('C10', '4.7µF', 'RF_SET', 'GND', 'POWER'),
  R('R18', '30.1k', '3V3_RF', 'RF_PGFB', 'POWER'),
  R('R19', '3.32k', 'RF_PGFB', 'GND', 'POWER', { note: 'PG when VOUT > 3.02 V' }),
  C('C11', '10µF', 'VPRE', 'GND', 'POWER'),
  C('C12', '10µF', '3V3_RF', 'GND', 'POWER'),
  R('R20', '100k', 'RF_EN', 'GND', 'POWER', { note: 'radar rail off until firmware enables it' }),
  R('R21', '10k', 'RF_PG', '3V3_DIG', 'POWER'),

  // LT3045 #2: 3V3_ANA (PLL, reference, IF amplifier, ADC, VCM) - always on
  { ref: 'U6', sym: 'Regulator_Linear:LT3045xDD', value: 'LT3045EDD', fp: 'DFN-10-1EP_3x3mm_P0.5mm_EP1.65x2.38mm', mpn: 'ADI LT3045EDD#PBF', page: 'POWER',
    pins: { 1: 'VPRE', 3: 'VPRE', 5: 'GND', 6: 'ANA_PGFB', 7: 'ANA_SET', 8: 'GND', 9: '3V3_ANA', 10: '3V3_ANA' }, nc: ['4'], pcb: [42, 32, 0] },
  R('R22', '33.2k 1%', 'ANA_SET', 'GND', 'POWER'),
  C('C13', '4.7µF', 'ANA_SET', 'GND', 'POWER'),
  R('R23', '30.1k', '3V3_ANA', 'ANA_PGFB', 'POWER'),
  R('R24', '3.32k', 'ANA_PGFB', 'GND', 'POWER'),
  C('C14', '10µF', 'VPRE', 'GND', 'POWER'),
  C('C15', '10µF', '3V3_ANA', 'GND', 'POWER'),

  // AP2112K: 3V3_DIG (ESP32-S3, IMU, OLED, encoder)
  { ref: 'U7', sym: 'Regulator_Linear:AP2112K-3.3', value: 'AP2112K-3.3', fp: 'SOT-23-5', mpn: 'Diodes AP2112K-3.3TRG1', page: 'POWER',
    pins: { 1: 'VPRE', 2: 'GND', 3: 'VPRE', 5: '3V3_DIG' }, nc: ['4'], pcb: [35, 30, 0] },
  C('C16', '1µF', 'VPRE', 'GND', 'POWER'),
  C('C17', '10µF', '3V3_DIG', 'GND', 'POWER'),

  // battery voltage sense (ESP32 ADC)
  R('R25', '470k 1%', 'VBAT', 'VBAT_SENSE', 'POWER'),
  R('R26', '470k 1%', 'VBAT_SENSE', 'GND', 'POWER'),
  C('C18', '100nF', 'VBAT_SENSE', 'GND', 'POWER'),

  // ───────────────────────────── RF / PLL ─────────────────────────────
  { ref: 'U8', sym: 'CarRadar:TRA_240_097', value: 'TRA_240_097', fp: 'QFN-40-1EP_5x5mm_P0.4mm_EP3.6x3.6mm_ThermalVias', mpn: 'indie Semiconductor TRA_240_097 (+ lens)', page: 'RF_PLL',
    pins: { 1: '3V3_RF', 10: '3V3_RF', 25: '3V3_RF', 30: '3V3_RF', 2: 'TRA_LOOUT', 3: 'GND', 4: 'TRA_DIVP', 5: 'TRA_DIVN', 6: 'IFQ_N_RAW', 7: 'IFQ_P_RAW', 8: 'IFI_P_RAW', 9: 'IFI_N_RAW',
      11: 'GND', 12: 'GND', 13: 'GND', 14: 'GND', 15: 'GND', 16: 'GND', 17: 'GND', 18: 'GND', 19: 'GND', 20: 'GND',
      21: 'RF_TXEN_B', 22: 'GND', 23: 'RF_RXEN_B', 24: 'RF_VCOEN_B', 26: 'RF_DIVEN_B', 27: 'TRA_TEMP', 28: 'TRA_PD', 29: 'TRA_TXPWR',
      31: 'GND', 32: 'GND', 33: 'GND', 35: 'GND', 36: 'TRA_INJ', 37: 'GND', 38: 'RF_RCP_B', 39: 'VT_FINE', 40: 'VT_CRS', 41: 'GND' }, nc: ['34'],
    side: 'back', pcb: [60, 18, 0] },
  C('C20', '100nF', '3V3_RF', 'GND', 'RF_PLL', { side: 'back' }),
  C('C21', '100nF', '3V3_RF', 'GND', 'RF_PLL', { side: 'back' }),
  C('C22', '100nF', '3V3_RF', 'GND', 'RF_PLL', { side: 'back' }),
  C('C23', '100nF', '3V3_RF', 'GND', 'RF_PLL', { side: 'back' }),
  C('C24', '10µF', '3V3_RF', 'GND', 'RF_PLL', { side: 'back' }),
  C('C26', '100pF C0G', 'TRA_LOOUT', 'TRA_LOOUT_T', 'RF_PLL', { side: 'back', pcb: [64.7, 20.55, 180] }),
  R('R30', '49.9', 'TRA_LOOUT_T', 'GND', 'RF_PLL', { side: 'back', note: 'LOout 50 Ω termination (unused)' }),
  C('C27', '100pF C0G', 'TRA_INJ', 'TRA_INJ_T', 'RF_PLL', { side: 'back' }),
  R('R31', '49.9', 'TRA_INJ_T', 'GND', 'RF_PLL', { side: 'back', note: 'INJin 50 Ω termination (unused)' }),
  R('R32', '0', 'TRA_TXPWR', 'GND', 'RF_PLL', { side: 'back', note: 'TXpwr = 0 V -> max TX power' }),
  R('R33', 'DNP 10k', 'TRA_TXPWR', '3V3_RF', 'RF_PLL', { side: 'back', note: 'fit + remove R32 to reduce TX power' }),
  C('C28', '100pF C0G', 'TRA_DIVP', 'PLL_RFINA', 'RF_PLL', { side: 'back', pcb: [64.7, 19.70, 180], note: 'DC block, divider output 3.09-3.72 GHz' }),
  C('C29', '100pF C0G', 'TRA_DIVN', 'PLL_RFINB', 'RF_PLL', { side: 'back', pcb: [64.7, 18.85, 180] }),
  R('R34', '100', 'PLL_RFINA', 'PLL_RFINB', 'RF_PLL', { note: '100 Ω differential termination at PLL' }),
  R('R35', '100', 'VTUNE', 'VT_FINE', 'RF_PLL', { side: 'back' }),
  C('C30', '1nF C0G', 'VT_FINE', 'GND', 'RF_PLL', { side: 'back' }),
  R('R36', '100', 'VTUNE', 'VT_CRS', 'RF_PLL', { side: 'back' }),
  C('C31', '1nF C0G', 'VT_CRS', 'GND', 'RF_PLL', { side: 'back' }),
  R('R37', '10k', 'TRA_TEMP', 'TEMP_ADC', 'RF_PLL', { side: 'back' }),
  C('C32', '10nF', 'TEMP_ADC', 'GND', 'RF_PLL'),
  R('R38', '10k', 'TRA_PD', 'PD_ADC', 'RF_PLL', { side: 'back' }),
  C('C33', '1nF', 'PD_ADC', 'GND', 'RF_PLL'),

  { ref: 'U9', sym: 'Timer_PLL:ADF4158', value: 'ADF4158CCPZ', fp: 'LFCSP-24-1EP_4x4mm_P0.5mm_EP2.5x2.5mm', mpn: 'ADI ADF4158CCPZ', page: 'RF_PLL',
    pins: { 1: 'GND', 2: 'GND', 4: 'PLL_RFINB', 5: 'PLL_RFINA', 6: '3V3_PLL', 9: 'PLL_REF', 10: 'GND', 11: 'GND', 12: 'PLL_TXDATA', 13: 'PLL_CE', 14: 'PLL_CLK', 15: 'PLL_DATA', 16: 'PLL_LE', 17: 'PLL_MUX',
      18: '3V3_PLL', 19: '3V3_PLL', 22: '3V3_PLL', 23: 'PLL_RSET', 24: 'PLL_CP', 25: 'GND' }, nc: ['20', '21'], pcb: [50, 18, 0] },
  { ref: 'FB1', sym: 'OpenSch:FB', value: 'BLM18PG221SN1', fp: 'L_0603_1608Metric', mpn: 'Murata BLM18PG221SN1D', page: 'RF_PLL', pins: { 1: '3V3_ANA', 2: '3V3_PLL' } },
  C('C34', '10µF', '3V3_PLL', 'GND', 'RF_PLL'),
  C('C35', '100nF', '3V3_PLL', 'GND', 'RF_PLL'),
  C('C36', '100nF', '3V3_PLL', 'GND', 'RF_PLL'),
  C('C37', '100nF', '3V3_PLL', 'GND', 'RF_PLL'),
  C('C38', '100nF', '3V3_PLL', 'GND', 'RF_PLL'),
  R('R39', '5.1k 1%', 'PLL_RSET', 'GND', 'RF_PLL', { note: 'charge-pump current reference' }),
  R('R40', '10k', 'PLL_CE', '3V3_PLL', 'RF_PLL'),
  { ref: 'Y1', sym: 'Oscillator:ASE-xxxMHz', value: '50 MHz', fp: 'Oscillator_SMD_Abracon_ASE-4Pin_3.2x2.5mm', mpn: 'Abracon ASE-50.000MHZ-LC-T', page: 'RF_PLL',
    pins: { 1: '3V3_PLL', 2: 'GND', 3: 'OSC_OUT', 4: '3V3_PLL' }, pcb: [49, 26, 0] },
  C('C39', '100nF', '3V3_PLL', 'GND', 'RF_PLL'),
  R('R41', '33', 'OSC_OUT', 'OSC_R', 'RF_PLL'),
  C('C40', '100nF', 'OSC_R', 'PLL_REF', 'RF_PLL'),
  R('R42', '10k', 'PLL_MUX', 'SYNC_ADC', 'RF_PLL', { note: 'MUXOUT ramp status -> ADC channel C (chirp sync)' }),
  R('R43', '6.8k', 'SYNC_ADC', 'GND', 'RF_PLL'),
  C('C41', '100pF', 'SYNC_ADC', 'GND', 'RF_PLL'),

  // active loop filter (inverting integrator; set ADF4158 PD polarity = negative)
  { ref: 'U10', sym: 'Amplifier_Operational:ADA4807-1', value: 'ADA4807-1', fp: 'SOT-23-6', mpn: 'ADI ADA4807-1ARJZ', page: 'RF_PLL',
    pins: { 6: '3V3_RF', 2: 'GND', 3: 'LF_BIAS', 4: 'PLL_CP', 1: 'LF_OUT', 5: '3V3_RF' }, pcb: [56, 26, 0] },
  R('R44', '10k', '3V3_RF', 'LF_BIAS', 'RF_PLL'),
  R('R45', '10k', 'LF_BIAS', 'GND', 'RF_PLL'),
  C('C42', '1µF', 'LF_BIAS', 'GND', 'RF_PLL'),
  C('C43', '1nF C0G', 'LF_OUT', 'PLL_CP', 'RF_PLL', { note: 'C1 (tune with ADIsimPLL)' }),
  R('R46', '1.0k', 'LF_OUT', 'LF_RZ', 'RF_PLL', { note: 'R2' }),
  C('C44', '22nF C0G', 'LF_RZ', 'PLL_CP', 'RF_PLL', { note: 'C2' }),
  R('R47', '100', 'LF_OUT', 'VTUNE', 'RF_PLL', { note: 'R3 post filter' }),
  C('C45', '470pF C0G', 'VTUNE', 'GND', 'RF_PLL', { note: 'C3 post filter' }),
  C('C46', '100nF', '3V3_RF', 'GND', 'RF_PLL'),

  // enable translator: outputs follow 3V3_RF, high-Z (Ioff) while the radar rail is off -> TRA power sequencing
  { ref: 'U11', sym: 'Logic_LevelTranslator:SN74LVC8T245', value: 'SN74LVC8T245PW', fp: 'TSSOP-24_4.4x7.8mm_P0.65mm', mpn: 'TI SN74LVC8T245PWR', page: 'RF_PLL',
    pins: { 1: '3V3_DIG', 2: '3V3_DIG', 3: 'TXEN', 4: 'RXEN', 5: 'VCOEN', 6: 'DIVEN', 7: 'RCP', 8: 'GND', 9: 'GND', 10: 'GND', 11: 'GND',
      17: 'RF_RCP_B', 18: 'RF_DIVEN_B', 19: 'RF_VCOEN_B', 20: 'RF_RXEN_B', 21: 'RF_TXEN_B', 22: 'RF_OE_N', 23: '3V3_RF' }, nc: ['14', '15', '16'], pcb: [43, 11, 90] },
  R('R48', '10k', 'RF_OE_N', '3V3_DIG', 'RF_PLL', { note: 'outputs disabled until firmware drives OE low' }),
  C('C47', '100nF', '3V3_DIG', 'GND', 'RF_PLL'),
  C('C48', '100nF', '3V3_RF', 'GND', 'RF_PLL'),

  { ref: 'TP1', sym: 'Connector:TestPoint', value: 'VTUNE', fp: 'TestPoint_Pad_D1.0mm', page: 'RF_PLL', pins: { 1: 'VTUNE' } },
  { ref: 'TP2', sym: 'Connector:TestPoint', value: 'MUXOUT', fp: 'TestPoint_Pad_D1.0mm', page: 'RF_PLL', pins: { 1: 'PLL_MUX' } },
  { ref: 'TP3', sym: 'Connector:TestPoint', value: '3V3_RF', fp: 'TestPoint_Pad_D1.0mm', page: 'RF_PLL', pins: { 1: '3V3_RF' } },

  // ───────────────────────────── IF / ADC ─────────────────────────────
  // ADA4940-2: dual fully-differential amplifier, gain 2, 241 kHz anti-alias pole (Rf || Cf)
  { ref: 'U12', unit: 0, sym: 'Amplifier_Difference:ADA4940-2', value: 'ADA4940-2', fp: 'LFCSP-24-1EP_4x4mm_P0.5mm_EP2.5x2.5mm', mpn: 'ADI ADA4940-2ACPZ', page: 'IF_ADC',
    pins: { 24: 'IFI_INP', 1: 'IFI_INN', 2: 'IFI_FBP', 23: 'IFI_FBN', 18: 'IFI_OP', 19: 'IFI_ON', 17: 'VCM', 20: '3V3_ANA' }, pcb: [70, 12, 0] },
  { ref: 'U12', unit: 1, sym: 'Amplifier_Difference:ADA4940-2', value: 'ADA4940-2', fp: 'LFCSP-24-1EP_4x4mm_P0.5mm_EP2.5x2.5mm', page: 'IF_ADC',
    pins: { 6: 'IFQ_INP', 7: 'IFQ_INN', 8: 'IFQ_FBP', 5: 'IFQ_FBN', 12: 'IFQ_OP', 13: 'IFQ_ON', 11: 'VCM', 14: '3V3_ANA' } },
  // units 2/3 are the supply pins (KiCad names them "+FB2/-FB2"; datasheet: 3,4,9,10 = +VS; 15,16,21,22 = -VS)
  { ref: 'U12', unit: 2, sym: 'Amplifier_Difference:ADA4940-2', value: 'ADA4940-2', fp: 'LFCSP-24-1EP_4x4mm_P0.5mm_EP2.5x2.5mm', page: 'IF_ADC', pins: { 3: '3V3_ANA', 21: 'GND', 25: 'GND' } },
  { ref: 'U12', unit: 3, sym: 'Amplifier_Difference:ADA4940-2', value: 'ADA4940-2', fp: 'LFCSP-24-1EP_4x4mm_P0.5mm_EP2.5x2.5mm', page: 'IF_ADC', pins: { 9: '3V3_ANA', 15: 'GND' } },
  C('C50', '1µF', 'IFI_P_RAW', 'IFI_PC', 'IF_ADC', { side: 'back', pcb: [64.7, 16.30, 180], near: 'U8', note: 'AC coupling, HPF 160 Hz; on the TRA side next to its IF pins' }),
  C('C51', '1µF', 'IFI_N_RAW', 'IFI_NC', 'IF_ADC', { side: 'back', pcb: [64.7, 15.45, 180], near: 'U8' }),
  R('R50', '1k', 'IFI_PC', 'IFI_INP', 'IF_ADC', { note: 'Rg (TRA IF load > 500 Ω)' }),
  R('R51', '1k', 'IFI_NC', 'IFI_INN', 'IF_ADC'),
  R('R52', '2k', 'IFI_FBP', 'IFI_INN', 'IF_ADC', { note: 'Rf' }),
  C('C52', '330pF C0G', 'IFI_FBP', 'IFI_INN', 'IF_ADC', { note: 'Cf: pole 241 kHz' }),
  R('R53', '2k', 'IFI_FBN', 'IFI_INP', 'IF_ADC'),
  C('C53', '330pF C0G', 'IFI_FBN', 'IFI_INP', 'IF_ADC'),
  R('R54', '33', 'IFI_OP', 'ADC_AINA_P', 'IF_ADC'),
  R('R55', '33', 'IFI_ON', 'ADC_AINA_N', 'IF_ADC'),
  C('C54', '2.2nF C0G', 'ADC_AINA_P', 'ADC_AINA_N', 'IF_ADC'),
  C('C55', '1µF', 'IFQ_P_RAW', 'IFQ_PC', 'IF_ADC', { side: 'back', pcb: [64.7, 17.15, 180], near: 'U8' }),
  C('C56', '1µF', 'IFQ_N_RAW', 'IFQ_NC', 'IF_ADC', { side: 'back', pcb: [64.7, 18.00, 180], near: 'U8' }),
  R('R56', '1k', 'IFQ_PC', 'IFQ_INP', 'IF_ADC'),
  R('R57', '1k', 'IFQ_NC', 'IFQ_INN', 'IF_ADC'),
  R('R58', '2k', 'IFQ_FBP', 'IFQ_INN', 'IF_ADC'),
  C('C57', '330pF C0G', 'IFQ_FBP', 'IFQ_INN', 'IF_ADC'),
  R('R59', '2k', 'IFQ_FBN', 'IFQ_INP', 'IF_ADC'),
  C('C58', '330pF C0G', 'IFQ_FBN', 'IFQ_INP', 'IF_ADC'),
  R('R60', '33', 'IFQ_OP', 'ADC_AINB_P', 'IF_ADC'),
  R('R61', '33', 'IFQ_ON', 'ADC_AINB_N', 'IF_ADC'),
  C('C59', '2.2nF C0G', 'ADC_AINB_P', 'ADC_AINB_N', 'IF_ADC'),
  C('C60', '100nF', '3V3_ANA', 'GND', 'IF_ADC'),
  C('C61', '100nF', '3V3_ANA', 'GND', 'IF_ADC'),
  C('C62', '10µF', '3V3_ANA', 'GND', 'IF_ADC'),
  R('R62', '16.5k 0.1%', '3V3_ANA', 'VCM', 'IF_ADC', { note: 'VCM = 1.245 V' }),
  R('R63', '10k 0.1%', 'VCM', 'GND', 'IF_ADC'),
  C('C63', '10µF', 'VCM', 'GND', 'IF_ADC'),
  C('C64', '100nF', 'VCM', 'GND', 'IF_ADC'),

  // AD7380-4: 4-ch simultaneous 16-bit SAR, 1-wire SDOA mode, 250 kSPS. A=I, B=Q, C=chirp sync, D=TX power detector
  { ref: 'U13', sym: 'Analog_ADC:AD7380-4', value: 'AD7380-4', fp: 'LFCSP-24-1EP_4x4mm_P0.5mm_EP0.5x0.5mm', mpn: 'ADI AD7380-4BCPZ', page: 'IF_ADC',
    pins: { 1: 'GND', 2: '3V3_DIG', 3: 'ADC_REGCAP', 4: '3V3_ANA', 13: 'ADC_AINA_P', 12: 'ADC_AINA_N', 11: 'ADC_AINB_P', 10: 'ADC_AINB_N', 9: 'SYNC_ADC', 8: 'VCM', 7: 'PD_ADC', 6: 'VCM',
      17: 'ADC_REF', 18: 'ADC_CS', 19: 'ADC_SDOA', 21: 'ADC_SDI', 22: 'ADC_SCLK' }, nc: ['15', '20', '23', '24'], pcb: [80, 18, 0] },
  C('C65', '1µF', 'ADC_REGCAP', 'GND', 'IF_ADC'),
  C('C66', '1µF', 'ADC_REF', 'GND', 'IF_ADC', { note: 'internal 2.5 V reference' }),
  C('C67', '100nF', '3V3_ANA', 'GND', 'IF_ADC'),
  C('C68', '10µF', '3V3_ANA', 'GND', 'IF_ADC'),
  C('C69', '100nF', '3V3_DIG', 'GND', 'IF_ADC'),
  { ref: 'TP4', sym: 'Connector:TestPoint', value: 'IF_I', fp: 'TestPoint_Pad_D1.0mm', page: 'IF_ADC', pins: { 1: 'ADC_AINA_P' } },

  // ───────────────────────────── MCU ─────────────────────────────
  { ref: 'U14', sym: 'RF_Module:ESP32-S3-WROOM-1', value: 'ESP32-S3-WROOM-1-N16R8', fp: 'ESP32-S3-WROOM-1', mpn: 'Espressif ESP32-S3-WROOM-1-N16R8', page: 'MCU',
    pins: { 1: 'GND', 2: '3V3_DIG', 3: 'ESP_EN', 4: 'TXEN', 5: 'RXEN', 6: 'VCOEN', 7: 'DIVEN', 8: 'RCP', 9: 'RF_OE_N', 10: 'RF_EN', 11: 'RF_PG',
      13: 'USB_DN', 14: 'USB_DP', 15: 'USB_PG_N', 16: 'LED_STAT', 18: 'ADC_CS', 19: 'ADC_SDI', 20: 'ADC_SCLK', 21: 'ADC_SDOA',
      22: 'PLL_CLK', 23: 'PLL_DATA', 24: 'PLL_LE', 25: 'PLL_MUX', 26: 'BUZZ', 27: 'BTN_MODE', 31: 'PLL_TXDATA', 32: 'BTN_SCAN',
      33: 'I2C_SDA', 34: 'I2C_SCL', 35: 'IMU_INT1', 36: 'U0RXD', 37: 'U0TXD', 38: 'VBAT_SENSE', 39: 'TEMP_ADC' },
    nc: ['12', '17', '28', '29', '30'], pcb: [14.5, 13.5, 90] },
  C('C70', '10µF', '3V3_DIG', 'GND', 'MCU'),
  C('C71', '100nF', '3V3_DIG', 'GND', 'MCU'),
  R('R70', '10k', 'ESP_EN', '3V3_DIG', 'MCU'),
  C('C72', '1µF', 'ESP_EN', 'GND', 'MCU'),
  { ref: 'SW4', sym: 'Switch:SW_Push', value: 'RESET', fp: 'SW_SPST_TL3342', mpn: 'E-Switch TL3342F160QG', page: 'MCU', pins: { 1: 'ESP_EN', 2: 'GND' }, pcb: [34, 9, 0] },
  { ref: 'J5', sym: 'OpenSch:CONN_1x4', value: 'UART/DEBUG', fp: 'PinHeader_1x04_P2.54mm_Vertical', page: 'MCU', pins: { 1: 'GND', 2: 'U0TXD', 3: 'U0RXD', 4: 'ESP_EN' }, pcb: [17, 26.2, 90] },

  // ───────────────────────────── USER I/O ─────────────────────────────
  { ref: 'SW2', sym: 'Switch:SW_Push', value: 'SCAN', fp: 'SW_SPST_TL3342', mpn: 'E-Switch TL3342F160QG', page: 'USER_IO', pins: { 1: 'BTN_SCAN', 2: 'GND' }, pcb: [105, 22, 90] },
  R('R72', '10k', 'BTN_SCAN', '3V3_DIG', 'USER_IO'),
  C('C73', '100nF', 'BTN_SCAN', 'GND', 'USER_IO'),
  { ref: 'SW3', sym: 'Switch:SW_Push', value: 'MODE/BOOT', fp: 'SW_SPST_TL3342', mpn: 'E-Switch TL3342F160QG', page: 'USER_IO', pins: { 1: 'BTN_MODE', 2: 'GND' }, pcb: [105, 10, 90] },
  R('R71', '10k', 'BTN_MODE', '3V3_DIG', 'USER_IO'),
  { ref: 'J3', sym: 'OpenSch:CONN_1x4', value: 'OLED SSD1306 128x64', fp: 'PinHeader_1x04_P2.54mm_Vertical', mpn: '0.96" I2C OLED module', page: 'USER_IO',
    pins: { 1: 'GND', 2: '3V3_DIG', 3: 'I2C_SCL', 4: 'I2C_SDA' }, pcb: [88, 33, 90] },
  { ref: 'J4', sym: 'OpenSch:CONN_1x4', value: 'ENCODER', fp: 'JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal', mpn: 'JST SM04B-SRSS-TB', page: 'USER_IO',
    pins: { 1: 'GND', 2: '3V3_DIG', 3: 'I2C_SDA', 4: 'I2C_SCL' }, pcb: [9, 30.5, 0] },
  R('R73', '4.7k', 'I2C_SDA', '3V3_DIG', 'USER_IO'),
  R('R74', '4.7k', 'I2C_SCL', '3V3_DIG', 'USER_IO'),
  { ref: 'U15', sym: 'Sensor_Motion:LSM6DSL', value: 'LSM6DSL', fp: 'LGA-14_3x2.5mm_P0.5mm_LayoutBorder3x4y', mpn: 'ST LSM6DSLTR', page: 'USER_IO',
    pins: { 1: 'GND', 2: 'GND', 3: 'GND', 4: 'IMU_INT1', 5: '3V3_DIG', 6: 'GND', 8: '3V3_DIG', 12: '3V3_DIG', 13: 'I2C_SCL', 14: 'I2C_SDA' }, nc: ['9', '10', '11'], pcb: [66, 30, 0] },
  C('C75', '100nF', '3V3_DIG', 'GND', 'USER_IO'),
  C('C76', '100nF', '3V3_DIG', 'GND', 'USER_IO'),
  { ref: 'BZ1', sym: 'Device:Buzzer', value: 'CMT-8504', fp: 'MagneticBuzzer_CUI_CMT-8504-100-SMT', mpn: 'CUI CMT-8504-100-SMT', page: 'USER_IO', pins: { 1: '3V3_DIG', 2: 'BUZZ_N' }, pcb: [92, 9, 0] },
  { ref: 'D2', sym: 'Device:D', value: '1N4148W', fp: 'D_SOD-123', page: 'USER_IO', pins: { 1: '3V3_DIG', 2: 'BUZZ_N' } },
  { ref: 'Q2', sym: 'Transistor_BJT:MMBT3904', value: 'MMBT3904', fp: 'SOT-23', page: 'USER_IO', pins: { 1: 'BUZZ_B', 2: 'GND', 3: 'BUZZ_N' } },
  R('R75', '1k', 'BUZZ', 'BUZZ_B', 'USER_IO'),
  R('R76', '10k', 'BUZZ_B', 'GND', 'USER_IO', { note: 'keeps GPIO45 strap low at boot' }),
  { ref: 'D3', sym: 'Device:LED', value: 'GREEN', fp: 'LED_0603_1608Metric', page: 'USER_IO', pins: { 1: 'GND', 2: 'LED_STAT_A' }, pcb: [101, 28, 0] },
  R('R77', '1k', 'LED_STAT', 'LED_STAT_A', 'USER_IO', { note: 'pulls GPIO46 strap low' }),
  { ref: 'D4', sym: 'Device:LED', value: 'BLUE', fp: 'LED_0603_1608Metric', page: 'USER_IO', pins: { 1: 'GND', 2: 'LED_PWR_A' }, pcb: [101, 3, 0] },
  R('R78', '2.2k', '3V3_DIG', 'LED_PWR_A', 'USER_IO'),
];

/** Mounting holes (board only). */
export const holes = [[3.2, 30], [106.8, 30], [3.2, 57], [106.8, 57]];

/** Areas kept free of parts: [side, x0, y0, x1, y1]. Radar chip thermal vias (top), lens (bottom), ESP32 antenna (both). */
export const keepouts = [['front', 56.5, 14.5, 63.5, 21.5], ['back', 56.3, 14.3, 63.7, 21.7], ['front', 0, 3, 7.5, 24], ['back', 0, 3, 7.5, 24]];

/** Encoder daughter board (mounted beside the rear wheel axle, diametric magnet on the axle end). */
export const ENCODER = {
  board: { name: 'PaintScope-Encoder', width: 16, height: 14, layers: 2 },
  parts: [
    { ref: 'U1', sym: 'Sensor_Magnetic:AS5048B', value: 'AS5048B-HTSP', fp: 'TSSOP-14_4.4x5mm_P0.65mm', mpn: 'ams AS5048B-HTSP', page: 'ENCODER',
      pins: { 1: 'I2C_SDA', 2: 'I2C_SCL', 3: 'GND', 4: 'GND', 5: 'GND', 11: '3V3', 12: '3V3', 13: 'GND' }, nc: ['6', '7', '8', '9', '10', '14'], pcb: [8, 7, 0] },
    { ref: 'C1', sym: 'OpenSch:C', value: '100nF', fp: fpC, page: 'ENCODER', pins: { 1: '3V3', 2: 'GND' } },
    { ref: 'C2', sym: 'OpenSch:C', value: '1µF', fp: fpC, page: 'ENCODER', pins: { 1: '3V3', 2: 'GND' } },
    { ref: 'J1', sym: 'OpenSch:CONN_1x4', value: 'MAIN', fp: 'JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal', mpn: 'JST SM04B-SRSS-TB', page: 'ENCODER',
      pins: { 1: 'GND', 2: '3V3', 3: 'I2C_SDA', 4: 'I2C_SCL' }, pcb: [8, 1.8, 180] },
  ],
  holes: [[2, 11.5], [14, 11.5]],
};
