"""Normal-incidence reflection of a multilayer coating on sheet metal (transmission-line model).

Reference plane = the datum plane defined by the scanner's wheels/skids, i.e. the paint surface.
Time convention exp(+j w t); lossy media have n = n' - j n''.

Material values at 220-270 GHz are literature-level estimates. They MUST be refined with the
calibration panels described in docs/SYSTEM_SPEC.md (measure OEM paint, repaint, primer-surfacer and
polyester filler samples of known thickness and update MATERIALS)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

C0 = 299_792_458.0


@dataclass(frozen=True)
class Material:
    name: str
    eps_r: float
    tan_d: float

    @property
    def n(self) -> complex:
        return np.sqrt(self.eps_r * (1 - 1j * self.tan_d))


MATERIALS = {
    "paint": Material("paint system (clear + base + OEM primer)", 3.0, 0.030),
    "surfacer": Material("primer-surfacer (white/grey 2K filler primer)", 4.5, 0.040),
    "filler": Material("polyester body filler (majoon)", 3.8, 0.050),
    "air": Material("air", 1.0, 0.0),
}


def stack_gamma(f: np.ndarray, layers: list[tuple[Material, float]], lift_off: float = 0.0) -> np.ndarray:
    """Complex reflection coefficient at the datum plane.

    layers: top (air side) first, as (material, thickness in metres); the last layer sits on metal (PEC).
    lift_off: distance from the datum plane down to the coating surface (m), > 0 = surface below datum
    (e.g. inside an unfilled dent)."""
    f = np.asarray(f, dtype=float)
    k0 = 2 * np.pi * f / C0
    z_in = np.zeros_like(f, dtype=complex)            # normalised to Z0; PEC = 0
    for mat, t in reversed(layers):
        if t <= 0:
            continue
        n = mat.n
        zi = 1.0 / n
        tb = np.tan(k0 * n * t)
        z_in = zi * (z_in + 1j * zi * tb) / (zi + 1j * z_in * tb)
    gamma = (z_in - 1) / (z_in + 1)
    return gamma * np.exp(-2j * k0 * lift_off)


def optical_depth(layers: list[tuple[Material, float]], lift_off: float = 0.0) -> float:
    """First-order apparent metal depth below the datum (m): lift-off + sum(n' t)."""
    return lift_off + sum(m.n.real * t for m, t in layers)


def two_way_loss_db(layers: list[tuple[Material, float]], f: float = 245e9) -> float:
    k0 = 2 * np.pi * f / C0
    np_loss = sum(-2 * k0 * m.n.imag * t for m, t in layers)
    return float(20 * np.log10(np.e) * np_loss)
