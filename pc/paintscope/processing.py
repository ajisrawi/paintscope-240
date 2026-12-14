"""Per-point processing: calibration, time gating and layered-model fitting.

Each averaged chirp sample k is the stepped-frequency response at f_k:
    s(f) = H(f) * [ A(f) + G(f) * Gamma(f) ]
H = transceiver/IF response, A = window echo + leakage, G = propagation to the datum plane,
Gamma = panel reflection at the datum. Two calibration scans remove H, A and G:
    AIR   : scanner held in free air            -> s_air = H*A
    METAL : scanner on a flat bare steel plate  -> s_ref = H*(A - G)          (Gamma = -1)
    Gamma(f) = -(s - s_air) / (s_ref - s_air)
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

import numpy as np
from scipy.optimize import least_squares

from .physics import C0, MATERIALS, stack_gamma

# Fit model: lift-off (surface below datum) + paint layer + filler layer, over metal.
PRIOR_LIFT_SIGMA = 25e-6      # skids ride on the paint: datum noise ~ +-25 um
MAX_PAINT = 1.2e-3
MAX_FILLER = 5e-3
GOOD_RMS = 4e-3          # fit residual considered at the noise floor (|Gamma| units, after gating)


@dataclass
class Calibration:
    f: np.ndarray
    air: np.ndarray
    ref: np.ndarray

    def gamma(self, s: np.ndarray) -> np.ndarray:
        den = self.ref - self.air
        den = np.where(np.abs(den) < 1e-9, 1e-9, den)
        return -(s - self.air) / den

    def to_dict(self):
        return {"f": self.f.tolist(), "air": [self.air.real.tolist(), self.air.imag.tolist()],
                "ref": [self.ref.real.tolist(), self.ref.imag.tolist()]}

    @staticmethod
    def from_dict(d):
        return Calibration(np.array(d["f"]), np.array(d["air"][0]) + 1j * np.array(d["air"][1]),
                           np.array(d["ref"][0]) + 1j * np.array(d["ref"][1]))


_GATE_CACHE: dict = {}


def gate_matrix(f: np.ndarray, half_width_m: float = 6e-3) -> np.ndarray:
    """Linear time-gating operator (n x n): IFFT -> keep echoes within +-half_width (one-way) of the datum
    -> FFT. Suppresses multiple reflections between lens/window and panel. The same operator is applied
    to measurement and model, so window/edge effects cancel in the fit."""
    key = (len(f), float(f[0]), float(f[-1]), half_width_m)
    if key in _GATE_CACHE:
        return _GATE_CACHE[key]
    n = len(f)
    df = (f[-1] - f[0]) / (n - 1)
    nfft = 1 << int(np.ceil(np.log2(n * 8)))
    d = np.fft.fftfreq(nfft, d=df) * C0 / 2
    gate = np.clip(1.0 - (np.abs(d) - half_width_m) / (0.5 * half_width_m), 0.0, 1.0)
    eye = np.eye(n, dtype=complex)
    m = np.fft.fft(np.fft.ifft(eye, nfft, axis=0) * gate[:, None], axis=0)[:n]
    _GATE_CACHE[key] = m
    return m


def time_gate(f: np.ndarray, g: np.ndarray, half_width_m: float = 6e-3) -> np.ndarray:
    return gate_matrix(f, half_width_m) @ g


def range_profile(f: np.ndarray, g: np.ndarray, nfft: int = 2048):
    """Magnitude vs one-way distance from the datum (mm), for display."""
    n = len(g)
    df = (f[-1] - f[0]) / (n - 1)
    td = np.fft.fftshift(np.fft.ifft(g * np.hanning(n), nfft)) * nfft / n * 2
    d = np.fft.fftshift(np.fft.fftfreq(nfft, d=df)) * C0 / 2 * 1e3
    return d, np.abs(td)


@dataclass
class PointResult:
    pos_mm: float
    paint_um: float          # coating thickness assuming surface at the datum
    filler_um: float
    lift_um: float           # fitted surface offset (dent / lift-off)
    metal_depth_um: float    # geometric metal depth below datum = lift + paint + filler
    optical_um: float        # apparent depth from phase = lift + sum(n t)
    loss_db: float           # measured round-trip amplitude change vs bare metal
    residual: float          # rms fit residual (|Gamma| units)
    air_gap_evidence: float  # >1: spectrum prefers a geometric (air) offset over a thicker coating
    quality: float           # 0..1 (signal level, clipping, residual)
    alt_lift_um: float = 0.0 # air-gap hypothesis: surface offset
    alt_paint_um: float = 0.0

    def to_dict(self):
        return asdict(self)


def _model(p, f, m=None):
    lift, tp, tfl = p
    g = stack_gamma(f, [(MATERIALS["paint"], tp), (MATERIALS["filler"], tfl)], lift)
    return g if m is None else m @ g


_M = None   # gate operator of the current fit (set in fit_point)


def _residuals(p, f, g, lift_sigma, lift_prior):
    r = _model(p, f, _M) - g
    w = 1.0 / np.sqrt(len(f))
    return np.concatenate([r.real * w, r.imag * w, [(p[0] - lift_prior) / lift_sigma * 0.1]])


def _fit(f, g, x0, lift_sigma, bounds, lift_prior=0.0):
    x0 = np.clip(np.asarray(x0, float), np.asarray(bounds[0]) + 1e-12, np.asarray(bounds[1]) - 1e-12)
    sol = least_squares(_residuals, x0, args=(f, g, lift_sigma, lift_prior), bounds=bounds, x_scale=[1e-4, 1e-4, 1e-4],
                        diff_step=1e-3, max_nfev=60, ftol=1e-5, xtol=1e-5, gtol=1e-7)
    rms = float(np.sqrt(np.mean(np.abs(_model(sol.x, f, _M) - g) ** 2)))
    return sol.x, rms, float(sol.cost)


_GRID_CACHE: dict = {}


def _grid(f, m, lift_prior, kind):
    """Pre-computed gated model spectra on a coarse parameter grid (for robust initial guesses)."""
    lift_prior = round(lift_prior / 10e-6) * 10e-6          # grid only seeds the fit: 10 um buckets
    key = (len(f), float(f[0]), float(f[-1]), id(m), round(lift_prior * 1e7), kind)
    if key in _GRID_CACHE:
        return _GRID_CACHE[key]
    if kind == "coat":
        tp = np.arange(0, 640e-6, 16e-6)
        tf = np.concatenate([[0], np.arange(60e-6, 600e-6, 30e-6), np.arange(600e-6, 4.2e-3, 80e-6)])
        P, Fl = np.meshgrid(tp, tf, indexing="ij")
        L = np.full_like(P, lift_prior)
    else:   # air-gap hypothesis: thin paint + geometric offset
        tl = np.arange(-0.3e-3, 3.0e-3, 8e-6) + lift_prior
        tp = np.arange(60e-6, 160e-6, 12e-6)
        L, P = np.meshgrid(tl, tp, indexing="ij")
        Fl = np.zeros_like(P)
    params = np.stack([L.ravel(), P.ravel(), Fl.ravel()], 1)
    k0 = 2 * np.pi * f / C0
    out = np.empty((len(params), len(f)), complex)
    for i0 in range(0, len(params), 512):
        pp = params[i0:i0 + 512]
        zin = np.zeros((len(pp), len(f)), complex)
        for col, mat in ((2, MATERIALS["filler"]), (1, MATERIALS["paint"])):
            n = mat.n
            zi = 1 / n
            tb = np.tan(k0[None, :] * n * pp[:, col:col + 1])
            zin = zi * (zin + 1j * zi * tb) / (zi + 1j * zin * tb)
        g = (zin - 1) / (zin + 1) * np.exp(-2j * k0[None, :] * pp[:, 0:1])
        out[i0:i0 + 512] = g @ m.T
    _GRID_CACHE[key] = (params, out)
    if len(_GRID_CACHE) > 16:
        _GRID_CACHE.pop(next(iter(_GRID_CACHE)))
    return params, out


def _grid_best(f, g, m, lift_prior, kind, top=3):
    params, spectra = _grid(f, m, lift_prior, kind)
    err = np.mean(np.abs(spectra - g[None, :]) ** 2, axis=1)
    idx = np.argsort(err)[:top]
    return [params[i] for i in idx]


def fit_point(f: np.ndarray, gamma: np.ndarray, pos_mm: float = 0.0, prev: PointResult | None = None,
              gate_mm: float = 6.0, lift_prior: float = 0.0) -> PointResult:
    """lift_prior (m): expected surface offset from the datum, e.g. -sagitta of a convex panel."""
    global _M
    _M = gate_matrix(f, gate_mm * 1e-3)
    g = _M @ gamma
    lo, hi = [-0.3e-3, 0.0, 0.0], [5e-3, MAX_PAINT, MAX_FILLER]
    starts = _grid_best(f, g, _M, lift_prior, "coat", top=3)
    if prev is not None:
        starts.insert(0, np.array([lift_prior, prev.paint_um * 1e-6, prev.filler_um * 1e-6]))
    best = None
    for k, x0 in enumerate(starts):
        x, rms, cost = _fit(f, g, x0, PRIOR_LIFT_SIGMA, (lo, hi), lift_prior)
        if best is None or cost < best[2]:
            best = (x, rms, cost)
        if best[1] < GOOD_RMS and k >= (1 if prev is not None else 0):
            break                                   # already at the noise floor
    x, rms, _ = best
    # alternative hypothesis: thin paint, the rest of the apparent depth is air (unfilled dent / lift-off).
    # Only needed when the coating fit is poor or reports more than a factory coating.
    if rms > GOOD_RMS or x[1] + x[2] > 160e-6 or abs(x[0] - lift_prior) > 20e-6:
        alt = None
        for x0 in _grid_best(f, g, _M, lift_prior, "air", top=1):
            xa_, rms_a_, _ = _fit(f, g, x0, 5e-3, (lo, [5e-3, 160e-6, 1e-9]), lift_prior)
            if alt is None or rms_a_ < alt[1]:
                alt = (xa_, rms_a_)
        xa, rms_a = alt
    else:
        xa, rms_a = x.copy(), rms
    evidence = float((rms + 1e-4) / (rms_a + 1e-4))
    lift, tp, tfl = x
    ref_amp = np.mean(np.abs(_M @ -np.ones(len(f))))
    amp = np.mean(np.abs(g)) / ref_amp
    loss_db = float(20 * np.log10(np.clip(amp, 1e-6, None)))
    quality = float(np.clip(1.0 - rms / ref_amp * 4, 0, 1) * np.clip(amp / 0.3, 0, 1))
    opt = lift + MATERIALS["paint"].n.real * tp + MATERIALS["filler"].n.real * tfl
    return PointResult(pos_mm, tp * 1e6, tfl * 1e6, lift * 1e6, (lift + tp + tfl) * 1e6, opt * 1e6, loss_db, rms,
                       evidence, quality, xa[0] * 1e6, xa[1] * 1e6)
