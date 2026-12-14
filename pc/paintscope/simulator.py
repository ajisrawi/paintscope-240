"""Physics-based simulation of the PaintScope head scanning a vehicle.

Generates the same SCAN frames the firmware sends (averaged IF codes per chirp sample), including
transceiver response, window echo/leakage, 3-point wheel datum geometry, ADC noise and averaging.
Used for the demo mode of the GUI, for testing the processing chain and for the bundled sample report."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .physics import C0, MATERIALS, stack_gamma
from .protocol import ScanFrame, FLAG_SCANNING, FLAG_LOCKED, FLAG_ENCODER, FLAG_IMU

F0, BW, N_SAMP, N_PERIOD, SKIP = 222.5e9, 45e9, 122, 128, 6
WHEEL_HALF_BASE_MM = 32.0
STANDOFF_M = 0.021            # lens to datum


def chirp_freqs():
    f_start = F0 + SKIP * BW / N_PERIOD
    return f_start + np.arange(N_SAMP) * (BW / N_PERIOD), f_start, BW * N_SAMP / N_PERIOD


@dataclass
class Defect:
    kind: str                  # 'repaint' | 'filler' | 'dent' | 'filled_dent' | 'surfacer'
    x0: float                  # centre (mm, panel coordinates)
    y0: float
    w: float                   # size (mm)
    h: float
    value: float               # thickness or depth (m)

    def weight(self, x, y):
        if self.kind in ("dent", "filled_dent"):
            r2 = ((x - self.x0) / (self.w / 2)) ** 2 + ((y - self.y0) / (self.h / 2)) ** 2
            return np.where(r2 < 1, (1 - r2) ** 2, 0.0)             # smooth bowl
        # repair areas: plateau with feathered (sanded) edges
        ex = np.clip((self.w / 2 - np.abs(x - self.x0)) / 15.0, 0, 1)
        ey = np.clip((self.h / 2 - np.abs(y - self.y0)) / 15.0, 0, 1)
        return ex * ey


@dataclass
class SimPanel:
    name: str
    width: float               # mm (scan direction)
    height: float              # mm (across passes)
    oem_paint: float = 115e-6
    paint_ripple: float = 6e-6
    radius_mm: float = 3000.0  # panel curvature along the scan direction
    defects: list = field(default_factory=list)

    def at(self, x, y):
        """Return (paint, surfacer, filler, metal depression, surface depression) in metres."""
        x = np.asarray(x, float)
        paint = self.oem_paint + self.paint_ripple * np.sin(x / 37.0) * np.cos(y / 53.0)
        surf = np.zeros_like(x)
        fill = np.zeros_like(x)
        metal = np.zeros_like(x)
        surface = np.zeros_like(x)
        for d in self.defects:
            w = d.weight(x, y)
            if d.kind == "repaint":
                paint = paint + d.value * w
            elif d.kind == "surfacer":
                surf = surf + d.value * w
            elif d.kind == "filler":
                fill = fill + d.value * w
            elif d.kind == "dent":
                metal = metal + d.value * w
                surface = surface + d.value * w
            elif d.kind == "filled_dent":
                metal = metal + d.value * w
                fill = fill + d.value * w
        return paint, surf, fill, metal, surface


def demo_vehicle():
    return [
        SimPanel("Hood", 900, 600, defects=[Defect("dent", 520, 300, 40, 40, 0.35e-3)]),
        SimPanel("Front left door", 800, 500, oem_paint=118e-6, defects=[
            Defect("repaint", 400, 250, 700, 440, 120e-6),
            Defect("surfacer", 330, 230, 260, 220, 90e-6),
            Defect("filled_dent", 330, 230, 150, 120, 1.4e-3)]),
        SimPanel("Rear right door", 800, 500, oem_paint=110e-6, defects=[Defect("dent", 250, 200, 30, 30, 0.25e-3)]),
        SimPanel("Roof", 1100, 900, oem_paint=120e-6),
    ]


class HeadModel:
    """Transceiver + lens + window as seen at the ADC."""

    def __init__(self, seed=1):
        rng = np.random.default_rng(seed)
        self.f, self.f_start, self.bw = chirp_freqs()
        fn = (self.f - self.f.mean()) / self.bw
        # IF/RF response: gain slope, ripple, I/Q phase curvature
        self.H = 9000 * (1 + 0.25 * fn + 0.08 * np.cos(2 * np.pi * fn * 3.1 + 0.4)) * np.exp(1j * (2.1 + 0.7 * fn ** 2))
        # window (PTFE, 8 mm before datum) + internal leakage
        k = 2 * np.pi * self.f / C0
        self.A = 0.18 * np.exp(-2j * k * (STANDOFF_M - 0.008)) + 0.05 * np.exp(-2j * k * 0.004) * np.exp(1j * 0.3)
        self.G = 0.62 * np.exp(-2j * k * STANDOFF_M)
        self.rng = rng
        self.noise_codes = 40.0           # per chirp, per sample (ADC + IF noise)

    def response(self, gamma, n_avg=16):
        s = self.H * (self.A + self.G * gamma)
        noise = (self.rng.normal(size=s.shape) + 1j * self.rng.normal(size=s.shape)) * self.noise_codes / np.sqrt(n_avg)
        return s + noise


class VehicleScanSim:
    def __init__(self, panels=None, seed=1, n_avg=16):
        self.panels = panels or demo_vehicle()
        self.head = HeadModel(seed)
        self.n_avg = n_avg
        self.seq = 0
        self.rng = np.random.default_rng(seed + 7)

    def _frame(self, gamma, pos_mm, t_ms, tilt=0.0):
        iq = self.head.response(gamma, self.n_avg)
        fr = ScanFrame(self.seq, int(t_ms), float(pos_mm), 60.0, tilt, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 38.0, 3.85,
                       self.n_avg, 1200, 0, FLAG_SCANNING | FLAG_LOCKED | FLAG_ENCODER | FLAG_IMU, 17,
                       self.head.f_start, self.head.bw, 488e-6, iq)
        self.seq += 1
        return fr

    def calibration_air(self):
        return self._frame(np.zeros_like(self.head.f, dtype=complex), 0, 0)

    def calibration_metal(self):
        return self._frame(-np.ones_like(self.head.f, dtype=complex), 0, 0)

    def gamma_at(self, panel: SimPanel, x, y):
        paint, surf, fill, metal, surface = panel.at(np.array([x - WHEEL_HALF_BASE_MM, x, x + WHEEL_HALF_BASE_MM]), y)
        # wheels ride on the coating surface: datum = chord through the two wheel contacts
        sag_curv = (WHEEL_HALF_BASE_MM * 1e-3) ** 2 / (2 * panel.radius_mm * 1e-3)        # convex panel
        # convex panel: the surface under the antenna bulges towards the head by the sagitta
        lift = surface[1] - 0.5 * (surface[0] + surface[2]) - sag_curv + 3e-6 * self.rng.normal()
        layers = [(MATERIALS["paint"], paint[1]), (MATERIALS["surfacer"], surf[1]), (MATERIALS["filler"], fill[1])]
        return stack_gamma(self.head.f, layers, lift)

    def scan_pass(self, panel: SimPanel, y_mm, step_mm=0.6, speed_mm_s=60.0):
        x = 40.0
        t = 0.0
        while x < panel.width - 40.0:
            g = self.gamma_at(panel, x, y_mm)
            # head pitch follows the panel tangent (convex: nose tips down as it advances) + IMU noise
            tilt = -np.degrees((x - panel.width / 2) / panel.radius_mm) + 0.03 * self.rng.normal()
            yield self._frame(g, x - 40.0, t * 1000, tilt)
            x += step_mm * (1 + 0.1 * self.rng.normal())
            t += step_mm / speed_mm_s
