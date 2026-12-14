"""Inspection project: vehicle data, calibration, raw scan passes per panel and analysis results.

Saved as a .psproj file (zip): project.json + one .npz per pass with the raw averaged chirps, so a scan
can be re-processed later with updated material constants or thresholds."""
from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass, field, asdict
from datetime import datetime

import numpy as np

from .analysis import PassResult, Thresholds, analyse_pass, panel_summary
from .processing import Calibration
from .protocol import ScanFrame

PANELS = ["Hood", "Roof", "Trunk lid", "Front bumper", "Rear bumper",
          "Front left fender", "Front left door", "Rear left door", "Rear left quarter", "Left sill",
          "Front right fender", "Front right door", "Rear right door", "Rear right quarter", "Right sill"]


@dataclass
class Vehicle:
    make: str = ""
    model: str = ""
    year: str = ""
    vin: str = ""
    plate: str = ""
    color: str = ""
    odometer_km: str = ""
    inspector: str = ""
    location: str = ""
    notes: str = ""
    date: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M"))


@dataclass
class ScanPass:
    y_mm: float
    frames: list                       # list[ScanFrame]
    result: PassResult | None = None


@dataclass
class Panel:
    name: str
    spacing_mm: float = 25.0
    passes: list = field(default_factory=list)


def frames_to_npz(frames) -> bytes:
    buf = io.BytesIO()
    if not frames:
        np.savez_compressed(buf, empty=np.array([1]))
        return buf.getvalue()
    iq = np.stack([fr.iq for fr in frames])
    meta = np.array([[fr.seq, fr.t_ms, fr.pos_mm, fr.speed_mm_s, fr.tilt_deg, fr.tra_temp_c, fr.vbat_v, fr.n_avg,
                      fr.pd_mean, fr.clip, fr.flags, fr.sync_phase, fr.rf_start_hz, fr.bandwidth_hz, fr.ramp_time_s]
                     for fr in frames], dtype=float)
    np.savez_compressed(buf, iq=iq, meta=meta)
    return buf.getvalue()


def frames_from_npz(data: bytes):
    z = np.load(io.BytesIO(data))
    if "empty" in z:
        return []
    out = []
    for iq, m in zip(z["iq"], z["meta"]):
        out.append(ScanFrame(int(m[0]), int(m[1]), m[2], m[3], m[4], (0, 0, 0), (0, 0, 1), m[5], m[6], int(m[7]),
                             int(m[8]), int(m[9]), int(m[10]), int(m[11]), m[12], m[13], m[14], iq))
    return out


class Project:
    def __init__(self):
        self.vehicle = Vehicle()
        self.thresholds = Thresholds()
        self.calibration: Calibration | None = None
        self.panels: dict[str, Panel] = {}
        self.step_mm = 2.0

    def panel(self, name) -> Panel:
        if name not in self.panels:
            self.panels[name] = Panel(name)
        return self.panels[name]

    def add_pass(self, panel_name, frames, y_mm=None) -> ScanPass:
        p = self.panel(panel_name)
        if y_mm is None:
            y_mm = len(p.passes) * p.spacing_mm
        sp = ScanPass(float(y_mm), list(frames))
        p.passes.append(sp)
        return sp

    def analyse(self, progress=None):
        if self.calibration is None:
            raise RuntimeError("no calibration: record AIR and METAL reference first")
        todo = [(p, sp) for p in self.panels.values() for sp in p.passes if sp.result is None and sp.frames]
        for k, (p, sp) in enumerate(todo):
            sp.result = analyse_pass(sp.frames, self.calibration, sp.y_mm, self.step_mm, self.thresholds)
            if progress:
                progress(k + 1, len(todo), f"{p.name} pass {p.passes.index(sp) + 1}")

    def reanalyse(self, progress=None):
        for p in self.panels.values():
            for sp in p.passes:
                sp.result = None
        self.analyse(progress)

    def summaries(self):
        return [panel_summary(p.name, [sp.result for sp in p.passes if sp.result is not None], self.thresholds,
                              p.spacing_mm) for p in self.panels.values()]

    # ------------------------------------------------------------------ persistence
    def save(self, path):
        meta = {"format": "paintscope-project", "version": 1, "vehicle": asdict(self.vehicle),
                "thresholds": self.thresholds.to_dict(), "step_mm": self.step_mm,
                "calibration": self.calibration.to_dict() if self.calibration else None, "panels": []}
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for pi, p in enumerate(self.panels.values()):
                pm = {"name": p.name, "spacing_mm": p.spacing_mm, "passes": []}
                for si, sp in enumerate(p.passes):
                    fn = f"passes/{pi:02d}_{si:03d}.npz"
                    z.writestr(fn, frames_to_npz(sp.frames))
                    pm["passes"].append({"y_mm": sp.y_mm, "file": fn,
                                         "result": sp.result.to_dict() if sp.result else None})
                meta["panels"].append(pm)
            z.writestr("project.json", json.dumps(meta, indent=1))

    @staticmethod
    def load(path) -> "Project":
        pr = Project()
        with zipfile.ZipFile(path) as z:
            meta = json.loads(z.read("project.json"))
            pr.vehicle = Vehicle(**meta["vehicle"])
            pr.thresholds = Thresholds(**meta["thresholds"])
            pr.step_mm = meta.get("step_mm", 2.0)
            if meta.get("calibration"):
                pr.calibration = Calibration.from_dict(meta["calibration"])
            for pm in meta["panels"]:
                p = pr.panel(pm["name"])
                p.spacing_mm = pm["spacing_mm"]
                for sm in pm["passes"]:
                    sp = ScanPass(sm["y_mm"], frames_from_npz(z.read(sm["file"])))
                    if sm.get("result"):
                        sp.result = PassResult.from_dict(sm["result"])
                    p.passes.append(sp)
        return pr
