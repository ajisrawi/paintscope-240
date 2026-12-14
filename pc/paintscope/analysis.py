"""Scan-line (pass) and panel analysis: curvature correction, layered fits, hidden-dent detection,
filler / repaint classification and panel maps."""
from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field, asdict

import numpy as np
from scipy.signal import savgol_filter

from .processing import Calibration, PointResult, fit_point

WHEEL_HALF_BASE_MM = 32.0


@dataclass
class Thresholds:
    oem_max_um: float = 180.0          # total coating above this -> repaint suspected
    heavy_um: float = 300.0            # above this -> repaint with primer-surfacer / multiple coats
    filler_um: float = 150.0           # filler layer above this -> body filler (majoon)
    dent_um: float = 100.0             # metal depression deeper than this -> dent
    dent_min_width_mm: float = 6.0
    air_evidence: float = 3.0          # spectral evidence ratio to accept the air-gap (unfilled dent) hypothesis

    def to_dict(self):
        return asdict(self)


@dataclass
class Finding:
    kind: str           # 'dent' | 'filled_dent' | 'filler' | 'repaint' | 'heavy_repaint'
    panel: str
    x_mm: float
    y_mm: float
    length_mm: float
    width_mm: float
    depth_um: float     # dent depth or layer thickness
    note: str = ""

    def to_dict(self):
        return asdict(self)


@dataclass
class PassResult:
    y_mm: float
    x: np.ndarray                 # mm along the pass
    paint: np.ndarray             # um (top coating, chosen hypothesis)
    filler: np.ndarray            # um (high-permittivity / filler layer)
    coating: np.ndarray           # um total
    surface_dev: np.ndarray       # um, surface depression vs the wheel chord (unfilled dents), + = into the panel
    metal_dev: np.ndarray         # um, metal depression = surface_dev + filler
    loss_db: np.ndarray
    quality: np.ndarray
    air_gap: np.ndarray           # bool: unfilled-dent hypothesis chosen
    curvature_r_m: float          # fitted panel radius along the pass (m), inf = flat
    points: list = field(default_factory=list, repr=False)

    def to_dict(self):
        d = {k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in self.__dict__.items() if k != "points"}
        d["curvature_r_m"] = None if not np.isfinite(self.curvature_r_m) else self.curvature_r_m
        return d

    @staticmethod
    def from_dict(d):
        kw = {k: (np.array(v) if isinstance(v, list) else v) for k, v in d.items()}
        if kw.get("curvature_r_m") is None:
            kw["curvature_r_m"] = float("inf")
        return PassResult(**kw)


# ----------------------------------------------------------------------------------------------- helpers
def bin_frames(frames, cal: Calibration, step_mm=1.0):
    """Coherently average calibrated spectra of frames falling into the same position bin."""
    pos = np.array([fr.pos_mm for fr in frames])
    order = np.argsort(pos)
    pos = pos[order]
    if len(pos) == 0:
        return np.array([]), [], np.array([]), None
    edges = np.arange(pos[0], pos[-1] + step_mm, step_mm)
    idx = np.clip(np.searchsorted(edges, pos, side="right") - 1, 0, len(edges) - 1)
    f = frames[order[0]].freqs
    xs, gs, tilts = [], [], []
    for b in np.unique(idx):
        sel = order[idx == b]
        g = np.mean([cal.gamma(frames[i].iq) for i in sel], axis=0)
        xs.append(float(np.mean([frames[i].pos_mm for i in sel])))
        gs.append(g)
        tilts.append(float(np.mean([frames[i].tilt_deg for i in sel])))
    return np.array(xs), gs, np.array(tilts), f


def curvature_lift_prior(x_mm, tilt_deg):
    """Expected surface offset under the antenna from panel curvature measured by the IMU.
    kappa = -d(pitch)/dx (convex > 0); sagitta of the wheel chord = a^2 kappa / 2; surface sits above the
    chord on a convex panel -> lift = -sagitta."""
    if len(x_mm) < 9:
        return np.zeros_like(x_mm), float("inf")
    th = np.unwrap(np.radians(tilt_deg))
    h = np.median(np.diff(x_mm)) if len(x_mm) > 1 else 1.0
    win = int(max(9, (120.0 / max(h, 1e-3)) // 2 * 2 + 1))
    win = min(win, len(x_mm) - (1 - len(x_mm) % 2))
    if win < 5:
        return np.zeros_like(x_mm), float("inf")
    dth = savgol_filter(th, win, 2, deriv=1, delta=h)          # rad / mm
    kappa = -dth                                               # 1/mm
    sag_mm = WHEEL_HALF_BASE_MM ** 2 * kappa / 2
    k_mean = float(np.median(kappa))
    r_m = float("inf") if abs(k_mean) < 1e-7 else 1e-3 / k_mean
    return -sag_mm * 1e-3, r_m


def _fit_chunk(args):
    f, gs, xs, priors = args
    out, prev = [], None
    for g, x, p in zip(gs, xs, priors):
        r = fit_point(f, g, x, prev=prev, lift_prior=p)
        out.append(r)
        prev = r if r.quality > 0.5 else None
    return out


_POOL = None
_POOL_N = 0


def _pool(workers):
    global _POOL, _POOL_N
    if _POOL is None or _POOL_N != workers:
        if _POOL is not None:
            _POOL.shutdown(cancel_futures=True)
        _POOL = ProcessPoolExecutor(workers)
        _POOL_N = workers
    return _POOL


def fit_many(f, gs, xs, priors, workers=None, progress=None):
    n = len(gs)
    workers = workers or max(1, min(8, (os.cpu_count() or 2) - 1))
    if n < 64 or workers == 1:
        res = []
        for i in range(0, n, 32):
            res += _fit_chunk((f, gs[i:i + 32], xs[i:i + 32], priors[i:i + 32]))
            if progress:
                progress(min(n, i + 32), n)
        return res
    chunk = max(16, n // (workers * 4))
    jobs = [(f, gs[i:i + chunk], xs[i:i + chunk], priors[i:i + chunk]) for i in range(0, n, chunk)]
    res = []
    for k, part in enumerate(_pool(workers).map(_fit_chunk, jobs)):
        res += part
        if progress:
            progress(min(n, (k + 1) * chunk), n)
    return res


# ----------------------------------------------------------------------------------------------- pass
def analyse_pass(frames, cal: Calibration, y_mm=0.0, step_mm=1.0, th: Thresholds | None = None,
                 workers=None, progress=None) -> PassResult:
    th = th or Thresholds()
    xs, gs, tilts, f = bin_frames(frames, cal, step_mm)
    priors, r_m = curvature_lift_prior(xs, tilts)
    pts: list[PointResult] = fit_many(f, gs, xs, priors, workers, progress)
    n = len(pts)
    paint = np.empty(n); filler = np.empty(n); lift = np.empty(n); air = np.zeros(n, bool)
    for i, p in enumerate(pts):
        if p.air_gap_evidence > th.air_evidence and abs(p.alt_lift_um - priors[i] * 1e6) > 30:
            air[i] = True
            paint[i], filler[i], lift[i] = p.alt_paint_um, 0.0, p.alt_lift_um
        else:
            paint[i], filler[i], lift[i] = p.paint_um, p.filler_um, p.lift_um
    # a high-permittivity layer thinner than the filler threshold is primer-surfacer (or an unresolvable split of
    # a thin coating): it belongs to the coating, not to the metal geometry
    thin = filler < th.filler_um
    paint = np.where(thin, paint + filler, paint)
    filler = np.where(thin, 0.0, filler)
    # 3-point (wheel chord) surface deviation. A dent narrower than the wheel base reads at full depth when
    # the antenna is over it; when a wheel drops into it the head reads a negative "ghost" (ignored below).
    # Dents wider than the wheel base read shallower (they look like curvature): see docs, limitations.
    surface = lift - priors * 1e6
    surface = np.where(np.abs(surface) < 15, 0.0, surface)
    return PassResult(y_mm, xs, paint, filler, paint + filler, surface, surface + filler,
                      np.array([p.loss_db for p in pts]), np.array([p.quality for p in pts]), air, r_m, pts)


def _regions(mask):
    out, start = [], None
    for i, m in enumerate(np.append(mask, False)):
        if m and start is None:
            start = i
        elif not m and start is not None:
            out.append((start, i - 1))
            start = None
    return out


def pass_findings(pr: PassResult, panel: str, th: Thresholds):
    f = []
    x = pr.x
    for a, b in _regions(pr.metal_dev > th.dent_um):
        L = x[b] - x[a] if b > a else 1.0
        if L < th.dent_min_width_mm:
            continue
        seg = slice(a, b + 1)
        k = a + int(np.argmax(pr.metal_dev[seg]))
        filled = np.max(pr.filler[seg]) > th.filler_um
        f.append(Finding("filled_dent" if filled else "dent", panel, float(x[k]), pr.y_mm, float(L), 0.0,
                         float(pr.metal_dev[k]),
                         "metal deformation hidden under body filler" if filled else
                         "unrepaired dent (may be invisible under reflections)"))
    for a, b in _regions(pr.filler > th.filler_um):
        L = x[b] - x[a] if b > a else 1.0
        if L < 4:
            continue
        seg = slice(a, b + 1)
        f.append(Finding("filler", panel, float(np.mean(x[seg])), pr.y_mm, float(L), 0.0, float(np.max(pr.filler[seg])),
                         "body filler (polyester putty / majoon) under the paint"))
    for a, b in _regions(pr.paint > th.oem_max_um):
        L = x[b] - x[a] if b > a else 1.0
        if L < 20:
            continue
        seg = slice(a, b + 1)
        mx = float(np.percentile(pr.paint[seg], 90))
        f.append(Finding("heavy_repaint" if mx > th.heavy_um else "repaint", panel, float(np.mean(x[seg])), pr.y_mm,
                         float(L), 0.0, mx, "paint thicker than factory finish"))
    return f


FAMILY = {"repaint": "paint", "heavy_repaint": "paint", "dent": "dent", "filled_dent": "filled_dent", "filler": "filler"}


def merge_findings(findings, gap_mm=25.0, heavy_um=None):
    """Join findings of the same family on neighbouring passes into 2-D areas (repaint + heavy repaint are one
    family: a repaint is one area with a thicker spot, not several findings)."""
    merged = []
    for fd in sorted(findings, key=lambda q: (FAMILY.get(q.kind, q.kind), q.x_mm)):
        for m in merged:
            if (FAMILY.get(m.kind, m.kind) == FAMILY.get(fd.kind, fd.kind) and m.panel == fd.panel
                    and abs(m.x_mm - fd.x_mm) < (m.length_mm + fd.length_mm) / 2 + gap_mm
                    and fd.y_mm - fd.width_mm / 2 - gap_mm * 2 <= m.y_mm + m.width_mm / 2
                    and fd.y_mm + fd.width_mm / 2 + gap_mm * 2 >= m.y_mm - m.width_mm / 2):
                y0 = min(m.y_mm - m.width_mm / 2, fd.y_mm - fd.width_mm / 2)
                y1 = max(m.y_mm + m.width_mm / 2, fd.y_mm + fd.width_mm / 2)
                x0 = min(m.x_mm - m.length_mm / 2, fd.x_mm - fd.length_mm / 2)
                x1 = max(m.x_mm + m.length_mm / 2, fd.x_mm + fd.length_mm / 2)
                if fd.depth_um > m.depth_um:
                    m.depth_um = fd.depth_um
                if fd.kind == "heavy_repaint":
                    m.kind, m.note = fd.kind, fd.note
                m.x_mm, m.length_mm = (x0 + x1) / 2, x1 - x0
                m.y_mm, m.width_mm = (y0 + y1) / 2, y1 - y0
                break
        else:
            merged.append(Finding(**fd.to_dict()))
    if len(merged) < len(findings) and len(merged) > 1:
        again = merge_findings(merged, gap_mm, heavy_um)          # areas that grew may now touch
        if len(again) < len(merged):
            return again
    return merged


@dataclass
class PanelSummary:
    name: str
    passes: int
    area_cm2: float
    paint_median_um: float
    paint_p95_um: float
    repaint_fraction: float
    filler_area_cm2: float
    filler_max_um: float
    dents: int
    hidden_dents: int
    verdict: str
    findings: list


def panel_summary(name, passes: list[PassResult], th: Thresholds, pass_spacing_mm: float) -> PanelSummary:
    if not passes:
        return PanelSummary(name, 0, 0, 0, 0, 0, 0, 0, 0, 0, "not scanned", [])
    paint = np.concatenate([p.paint[p.quality > 0.3] for p in passes] or [np.array([0.0])])
    filler = np.concatenate([p.filler for p in passes])
    step = np.median(np.concatenate([np.diff(p.x) for p in passes if len(p.x) > 1] or [np.array([1.0])]))
    area = sum(len(p.x) for p in passes) * step * pass_spacing_mm / 100.0
    fill_area = float(np.sum(filler > th.filler_um) * step * pass_spacing_mm / 100.0)
    findings = []
    for p in passes:
        findings += pass_findings(p, name, th)
    findings = merge_findings(findings, gap_mm=max(25.0, pass_spacing_mm))
    dents = [f for f in findings if f.kind in ("dent", "filled_dent")]
    hidden = [f for f in dents if f.kind == "filled_dent"]
    rep = float(np.mean(paint > th.oem_max_um)) if len(paint) else 0.0
    med = float(np.median(paint)) if len(paint) else 0.0
    parts = []
    if fill_area > 0.5 or hidden:
        parts.append("ACCIDENT REPAIR: body filler detected")
    if rep > 0.25 or med > th.oem_max_um:
        parts.append("REPAINTED" + (" (heavy / surfacer)" if np.percentile(paint, 75) > th.heavy_um else ""))
    elif rep > 0.03:
        parts.append("partial repaint / blending")
    if len(dents) - len(hidden):
        parts.append(f"{len(dents) - len(hidden)} unrepaired dent(s)")
    verdict = "; ".join(parts) if parts else "original paint, no hidden damage found"
    return PanelSummary(name, len(passes), float(area), med, float(np.percentile(paint, 95)) if len(paint) else 0.0, rep,
                        fill_area, float(np.max(filler)) if len(filler) else 0.0, len(dents), len(hidden), verdict, findings)


def panel_grid(passes: list[PassResult], attr: str, dx=2.0):
    """2-D map (rows = passes sorted by y, cols = x) for heat-map display."""
    if not passes:
        return None, None, None
    ps = sorted(passes, key=lambda p: p.y_mm)
    x0 = min(p.x.min() for p in ps if len(p.x))
    x1 = max(p.x.max() for p in ps if len(p.x))
    xg = np.arange(x0, x1 + dx, dx)
    img = np.full((len(ps), len(xg)), np.nan)
    for i, p in enumerate(ps):
        if len(p.x) > 1:
            v = getattr(p, attr)
            img[i] = np.interp(xg, p.x, v, left=np.nan, right=np.nan)
    return xg, np.array([p.y_mm for p in ps]), img
