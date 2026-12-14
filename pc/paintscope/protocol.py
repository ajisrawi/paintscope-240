"""PaintScope USB link protocol (must match firmware/main/link.h)."""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field

import numpy as np

SYNC = b"\xA5\x5A"
T_SCAN, T_JSON, T_RAW = 1, 2, 3

# scan_hdr_t (packed, little endian)
HDR_FMT = "<IIfff3f3fffHHhhHHfff"
HDR_SIZE = struct.calcsize(HDR_FMT)

FLAG_SCANNING, FLAG_LOCKED, FLAG_ENCODER, FLAG_IMU, FLAG_USB = 1, 2, 4, 8, 16


def crc16(data: bytes, crc: int = 0xFFFF) -> int:
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


@dataclass
class ScanFrame:
    seq: int
    t_ms: int
    pos_mm: float
    speed_mm_s: float
    tilt_deg: float
    gyro_dps: tuple
    accel_g: tuple
    tra_temp_c: float
    vbat_v: float
    n_avg: int
    pd_mean: int
    clip: int
    flags: int
    sync_phase: int
    rf_start_hz: float
    bandwidth_hz: float
    ramp_time_s: float
    iq: np.ndarray = field(repr=False)            # complex128, averaged ADC codes

    @property
    def freqs(self) -> np.ndarray:
        n = len(self.iq)
        return self.rf_start_hz + np.arange(n) * self.bandwidth_hz / n

    @staticmethod
    def parse(payload: bytes) -> "ScanFrame":
        h = struct.unpack_from(HDR_FMT, payload, 0)
        (seq, t_ms, pos, spd, tilt, g0, g1, g2, a0, a1, a2, temp, vbat, n, n_avg, pd, clip, flags, phase,
         f0, bw, tr) = h
        sums = np.frombuffer(payload, dtype="<i4", count=2 * n, offset=HDR_SIZE).astype(np.float64)
        iq = (sums[:n] + 1j * sums[n:]) / max(n_avg, 1)
        return ScanFrame(seq, t_ms, pos, spd, tilt, (g0, g1, g2), (a0, a1, a2), temp, vbat, n_avg, pd, clip, flags,
                         phase, f0, bw, tr, iq)

    def pack(self) -> bytes:
        n = len(self.iq)
        s = np.round(self.iq * self.n_avg)
        hdr = struct.pack(HDR_FMT, self.seq, self.t_ms, self.pos_mm, self.speed_mm_s, self.tilt_deg, *self.gyro_dps,
                          *self.accel_g, self.tra_temp_c, self.vbat_v, n, self.n_avg, self.pd_mean, self.clip, self.flags,
                          self.sync_phase, self.rf_start_hz, self.bandwidth_hz, self.ramp_time_s)
        return hdr + s.real.astype("<i4").tobytes() + s.imag.astype("<i4").tobytes()


def encode(ftype: int, payload: bytes) -> bytes:
    body = bytes([ftype]) + payload
    crc = crc16(body)
    return SYNC + bytes([ftype]) + struct.pack("<H", len(payload)) + payload + struct.pack("<H", crc)


class FrameParser:
    """Incremental byte-stream parser; resynchronises on CRC errors."""

    def __init__(self):
        self.buf = bytearray()
        self.crc_errors = 0

    def feed(self, data: bytes):
        self.buf += data
        out = []
        while True:
            i = self.buf.find(SYNC)
            if i < 0:
                self.buf = self.buf[-1:]
                break
            if i:
                del self.buf[:i]
            if len(self.buf) < 5:
                break
            ftype = self.buf[2]
            ln = self.buf[3] | (self.buf[4] << 8)
            if len(self.buf) < 5 + ln + 2:
                break
            payload = bytes(self.buf[5:5 + ln])
            crc = self.buf[5 + ln] | (self.buf[6 + ln] << 8)
            if crc16(bytes([ftype]) + payload) != crc or ftype not in (T_SCAN, T_JSON, T_RAW):
                self.crc_errors += 1
                del self.buf[:2]
                continue
            del self.buf[:7 + ln]
            if ftype == T_SCAN:
                out.append(("scan", ScanFrame.parse(payload)))
            elif ftype == T_JSON:
                try:
                    out.append(("json", json.loads(payload.decode("utf-8", "replace"))))
                except json.JSONDecodeError:
                    out.append(("text", payload.decode("utf-8", "replace")))
            else:
                raw = np.frombuffer(payload, dtype="<i2").reshape(-1, 5)[:, 1:]
                out.append(("raw", raw))
        return out
