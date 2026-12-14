# PaintScope-240: handheld paint, body-filler and hidden-dent scanner

This is a handheld 240 GHz FMCW radar for used-car inspection. You roll it across a body panel. For every 2 mm of travel it reports:

- **Total paint thickness** (factory coat about 80–180 µm; a repaint is thicker).
- **Primer-surfacer / body filler (majoon)**: the high-permittivity layer that a body shop puts under new paint.
- **Metal deformation**: dents, including dents that lighting hides, and dents under filler that you cannot see at all.

It connects to a PC over USB-C. The PC software shows live data, builds panel maps, and exports a PDF report for each car.

```
 panel ─► PTFE window ─► HDPE lens ─► TRA_240_097 (222.5–267.5 GHz, 45 GHz sweep)
                                          │ IF I/Q              ▲ VTUNE
                                          ▼                     │
                             ADA4940-2 diff. drivers      ADF4158 PLL (ext. step clock)
                                          ▼                     ▲
                             AD7380-4 (4 ch, 16 bit) ── I2S-TDM ─► ESP32-S3 ── USB ─► PC (PaintScope)
                                                                  ├ AS5048B wheel encoder
                                                                  ├ LSM6DSL IMU (pitch → panel curvature)
                                                                  └ OLED, buttons, buzzer, battery gauge
```

## 1. Measurement principle

- **The chirp.** The radar sweeps 222.5–267.5 GHz in 256 steps over 512 µs. The ADF4158 PLL is stepped by an LEDC clock that comes from the same PLL as the ADC clock. Because of that, chirp and samples cannot drift apart: each chirp is exactly 128 ADC samples.
- **What the PC fits.** It calibrates every averaged chirp against an *air* reference and a *flat metal* reference to get the reflection spectrum Γ(f) at the panel. It then fits a transmission-line model to that spectrum. The model is a stack of layers over a perfect conductor:

  | parameter | meaning |
  |---|---|
  | `lift` | surface-to-datum offset: a dent, or panel curvature |
  | `paint` | εr ≈ 3.0, tanδ ≈ 0.03 |
  | `filler` | surfacer εr ≈ 4.5 / body filler εr ≈ 3.8 |

  A time-gate operator is applied to both the measurement and the model, which removes lens and window multipath.
- **Datum.** Two wheel axles, 64 mm apart, ride on the paint and define the reference plane. The metal's apparent depth below this plane is the coating's optical thickness.
- **Repaint vs. hidden dent.** Thick paint and an air gap (a dent) can give the same optical depth. They have different spectral signatures, though: a dielectric adds a surface reflection and dispersion. Every point is fitted twice, once as "coating" and once as "thin paint + air". The ratio of the two fit residuals decides which one it is.
- **Panel curvature.** The IMU pitch along the pass gives the curvature κ. The expected sagitta between the wheels (a²κ/2) is used as the prior for `lift`, so a curved roof does not look like a dent.

Measured on the simulator (`python -m paintscope.cli demo`, 40 noise-realistic passes):

| case | true | reported |
|---|---|---|
| repaint | 250 µm | 240 µm (`ev` 0.01 → coating) |
| filler | 400 µm / 1400 µm | 400 / 1400 µm |
| unrepaired dent | 0.35 mm / 0.25 mm | 0.346 / 0.246 mm (`ev` 70–130 → air gap) |
| dent under 1.4 mm filler | 1.4 mm | 1.44–1.53 mm, reported as "hidden dent under filler" |
| panel radius | 3.0 m | 3.03 m |

These numbers show how well the algorithm works on simulated data. **They are not field accuracy.** Field accuracy depends on calibrating the material constants against reference panels (see §7).

## 2. Electronics (main board PaintScope-Main, 110 × 60 mm, 4 layers)

| Block | Part | Notes |
|---|---|---|
| Radar MMIC | **Silicon Radar TRA_240_097** (U8, bottom side, under the lens) | 222.5–267.5 GHz TX/RX, I/Q IF, divider /72 |
| PLL | **ADF4158CCPZ** (U9), 50 MHz TCXO (Y1) | R=2, 25 MHz PFD, prescaler 8/9, inverting active loop filter (ADA4807-1, U10) |
| Level shift | SN74LVC8T245 (U11) | no TRA input is driven before its supply is up |
| IF drivers | ADA4940-2 (U12) | differential, anti-alias 2nd order |
| ADC | **AD7380-4** (U13) | 4 ch × 16 bit, read by I2S0 TDM (5 slots, BCLK 20 MHz) |
| MCU | **ESP32-S3-WROOM-1-N16R8** (U14) | 16 MB flash, 8 MB octal PSRAM, native USB |
| IMU | LSM6DSL (U15) | I²C 0x6A |
| Encoder | AS5048B on the daughter board PaintScope-Encoder, 6 × 2.5 mm diametral magnet | I²C 0x40, 14 bit per wheel turn (14 mm wheel → 2.7 µm/count) |
| Display | SSD1306 0.96" 128 × 64 OLED module on J3 | I²C 0x3C |
| Charger | BQ24074 (U2), USB-C (J1) with USBLC6 ESD | 1 A charge, power-path: runs from USB while charging |
| Protection | DW01A + FS8205A (U3, Q1) | over-charge/discharge/current |
| Rails | TPS63000 buck-boost → 3.6 V; LT3045 ×2 → 3V3_RF / 3V3_PLL (ultra-low noise); AP2112K → 3V3_DIG | |
| **Battery** | **1 × 18650 Li-ion 3500 mAh** (Samsung INR18650-35E, LG MJ1 or similar), Keystone 1042 holder | 12.6 Wh |

The full BOM, with values for every passive, is in `hardware/out/PaintScope-Main/PaintScope-Main-bom.csv`. The GPIO map is in `firmware/main/board.h`.

### Power budget

| Load | mW |
|---|---|
| TRA_240_097 (TX + RX on) | ~1000 |
| ADF4158 + TCXO + VCO buffer | 150 |
| AD7380-4 + ADA4940-2 | 120 |
| ESP32-S3 (240 MHz, USB) | 350 |
| OLED, IMU, encoder, LEDs | 60 |
| Converter losses (~85 %) | 300 |
| **Total while scanning** | **≈ 2.0–2.2 W** |

That gives about 5 h of continuous scanning, or a full working day of inspections, because the radar powers down between passes (`RADAR OFF` after 60 s idle). A full charge from USB takes about 4 h.

## 3. Mechanics (`mechanical/`)

- **Shape.** A mouse-like glider, 124 × 74 × 62 mm. The graphite base (PA12 or ABS) carries the wheels, the lens tube and the PCB standoffs. The light-grey domed top cover has the OLED window, SCAN (orange) and MODE buttons, and light pipes. The rear wall has the USB-C opening and the left side has the power switch. TPU grip pads sit on both flanks.
- **Wheels.** Four 14 mm wheels with 6 mm rubber tyres, on axles 64 mm apart on either side of the antenna. They define the measurement datum. The rear axle is split into two stubs; the right stub carries the encoder magnet, which faces the encoder board on a bracket printed into the base.
- **RF path.** The 22 mm HDPE plano-convex lens sits in the tube above a 0.5 mm PTFE window recessed into the floor. The PTFE window reflection is the fixed internal reference echo. The floor has recesses for PTFE glide tape so the paint is never scratched.
- **Files.** `out/paintscope_enclosure.blend`, one STL per printed part, and renders (assembled, exploded, bottom). The model is parametric: change the numbers at the top of `enclosure.py` and run it again.

## 4. Firmware (`firmware/`, ESP-IDF 5.5, builds clean)

- **Tasks.** `capture` runs on core 1: I2S DMA → chirp sync → coherent average of 16 chirps. `tx` sends frames over USB. `cmd` handles commands. `ui` drives the OLED, buttons and buzzer.
- **Sync.** The ADF4158 ramp-complete pulse comes back on MUXOUT. It is sampled as ADC channel C and folded over 96 periods to find the chirp start. If that fails, the firmware falls back to the largest jump in the power-detector channel.
- **Link.** USB-Serial-JTAG, so no driver is needed on Windows 10/11.
  - Frame format: `A5 5A | type | len16 | payload | CRC16-CCITT`.
  - SCAN frames carry: header (seq, encoder position, speed, tilt, battery, temperature, flags) + 122 complex samples.
- **Commands.** `PING`, `INFO`, `START`, `STOP`, `RADAR ON|OFF`, `AVG n`, `CHIRP f0 f1 steps stepkHz`, `SKIP n`, `RESYNC`, `RAW`, `ZERO`, `BEEP`.
- **Button.** SCAN starts and stops a pass without touching the PC.

## 5. PC software (`pc/`, Python 3.10+)

```
pip install -r pc/requirements.txt
python pc/run_paintscope.py                      # desktop app (choose "Simulator" to try it without hardware)
python -m paintscope.cli demo                    # (from pc/) simulate a car, analyse, write .psproj + PDF
python -m paintscope.cli report car.psproj out.pdf --company "Your Company"
python -m paintscope.cli monitor COM5            # bring-up: print what the scanner sends
```

Workflow:

1. Connect.
2. Calibrate: hold the scanner in **air**, then put it on the **metal reference plate**.
3. Enter the vehicle details.
4. Choose a panel and scan passes **25 mm apart**. The scanner beeps at the end of each pass.
5. Press **F5** to analyse.
6. Check the panel maps.
7. Export the PDF.

Projects are saved as `.psproj` files (a zip with the raw frames and the results), so you can analyse them again later with new thresholds or calibration.

**Report contents:**

- Vehicle data and an overall verdict.
- A colour-coded car diagram with the median paint thickness of each panel.
- A per-panel table and a findings list with position, size and depth.
- For each panel, maps of paint, filler and metal deformation, plus the worst pass profile.
- A method and limitations section.

**Default thresholds** (editable in the GUI):

| finding | threshold |
|---|---|
| repaint | > 180 µm |
| heavy repaint | > 300 µm |
| filler | > 150 µm |
| dent | > 100 µm deep and > 6 mm wide |

### PCB stack-up and routing (HDI)

| Layer | Use |
|---|---|
| F.Cu | components, signals, GND pour |
| In1.Cu | solid GND plane (reference for every signal layer) |
| In2.Cu | signals + 3V3_DIG pour; no copper under the TRA thermal-via field |
| B.Cu | TRA_240_097 + its IF/divider/LO capacitors, signals, GND pour |

| Via | Ø / drill | Span | Use |
|---|---|---|---|
| Through | 0.45 / 0.2 | F–B | general |
| Laser microvia (blind) | 0.25 / 0.1 | F–In1, In2–B | GND drops, escapes from the 0.4 mm-pitch QFNs |
| Buried | 0.45 / 0.2 | In1–In2 | layer changes without blocking the outer layers |

Why the first layouts failed, and what changed:
- The capacitors were placed at the first free spot near the TRA chip, not next to the pin they connect to. Some ended up on the wrong side of the board or of the chip, so the IF lines needed through-vias in the middle of the 0.4 mm-pitch escape.
- Fixes:
  - A pin-aware placer: each passive goes next to its pin, and decouplers go to their IC's least-used supply pin.
  - A fixed 0.85 mm capacitor fan on the right edge of the TRA, on the back side.
  - A GND plane on In1.
  - Microvias and buried vias.
  - FINE_PITCH escape traces (0.1 mm).
  - A 0.15 mm clearance class for VBUS.
  - A no-routing zone on In2 under the TRA thermal vias.

Results:
- **467/467 connections routed. DRC 0 violations.**
- Solder mask expansion is 0; the fab adds its own. With 0.05 mm, the mask web between 0.4–0.5 mm-pitch pads would be too thin.
- Dead pour islands are removed after routing (`hardware/gen/islands.mjs`). Pour-connectivity check: 0 opens.
- Each tact switch's two same-net contact pairs (BTN_SCAN, BTN_MODE) are joined inside the switch, so their "open" is waived and not bridged with copper.

Order as 4-layer HDI (1+2+1 with laser microvias, plus a buried via). JLCPCB and PCBWay both build this. It costs noticeably more per prototype than a plain 4-layer board.

## 6. Design outputs

| What | Where |
|---|---|
| Netlist / parts (source of truth) | `hardware/gen/design.mjs` |
| Schematic (OpenSchematic) + PDF | `hardware/out/PaintScope-Main/*.opensch.json`, `*-schematic.pdf` |
| PCB (OpenPCB) + layout PDF + STEP | `*.openboard.json`, `*-layout.pdf`, `*.step` |
| Gerbers, assembly files | `hardware/out/*/gerber`, `assembly/` |
| Encoder daughter board | `hardware/out/PaintScope-Encoder/` |
| Rebuild everything | `node hardware/gen/build.mjs` (needs OpenPCB in `Documents/PCB Router 2022`) |

## 7. Limitations and open items

1. **Not yet verified on hardware.** Bring-up order:
   - Rails, then the PLL lock (TP1 VTUNE, TP2 MUXOUT).
   - The ADC bit alignment (`ADC_BIT_SHIFT`, `ADC_BCLK_INV` in `ad7380_capture.c`).
   - Chirp sync, then calibration.
2. **Material constants are textbook values.** Scan reference panels with known thicknesses (measured with a magnetic-induction paint gauge): factory, repainted, and filler wedges from 0.2 to 3 mm. Then refit εr/tanδ in `physics.py`. Until that is done, treat absolute thickness as ±20 %.
3. **Coating layers.** Individual clear/base/primer coats cannot be separated at 240 GHz. The scanner reports total coating plus a high-permittivity (surfacer/filler) layer. A split between paint and surfacer below about 150 µm is ambiguous, so it is reported as total paint.
4. **Dents and pass spacing.**
   - Dents wider than the 64 mm wheel base read shallower than they are.
   - Dents narrower than the pass spacing can fall between passes. Use passes ≤ 25 mm apart, or ≤ ½ the smallest dent you care about.
5. **Panel materials.** Plastic bumpers, carbon parts and aluminium panels with conductive coatings need their own reference. Metallic and pearl basecoats raise the effective εr of the paint.
6. **TRA temperature scaling** in `sensors.c` is a placeholder until the device is characterised.
7. **Regulatory.** 240 GHz is outside the ISM bands. An instrument like this needs a test/industrial authorisation in your country, for example as a low-power short-range device or radiolocation equipment. Check before selling it. The output power is a few dBm into a lens aimed at the panel, so it is far below exposure limits.
8. **PCB.** The main board routes fully with DRC 0 (`hardware/out/PaintScope-Main/summary.json`). Before ordering:
   - Check the TRA footprint against the latest Silicon Radar package drawing.
   - Have the fab review the RF capacitor fan under the lens.
