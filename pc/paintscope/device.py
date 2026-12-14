"""Device connections: the real scanner over USB (COM port) and a simulated scanner."""
from __future__ import annotations

import threading
import time

import serial
import serial.tools.list_ports

from .protocol import FrameParser, encode, T_SCAN, T_JSON
from .simulator import VehicleScanSim

ESPRESSIF_VID = 0x303A
SIM_PORT = "Simulator"


def list_ports():
    ports = []
    for p in serial.tools.list_ports.comports():
        tag = " (PaintScope)" if p.vid == ESPRESSIF_VID else ""
        ports.append((p.device, f"{p.device} - {p.description}{tag}", p.vid == ESPRESSIF_VID))
    ports.sort(key=lambda q: not q[2])
    return ports


class SerialDevice:
    def __init__(self, port, on_message):
        self.port = port
        self.on_message = on_message
        self.ser = None
        self.parser = FrameParser()
        self._stop = threading.Event()
        self._thread = None

    def connect(self):
        self.ser = serial.Serial(self.port, 2_000_000, timeout=0.05)   # baud is ignored by USB CDC
        self.ser.reset_input_buffer()
        self._stop.clear()
        self._thread = threading.Thread(target=self._rx, daemon=True)
        self._thread.start()
        self.send("INFO")

    def _rx(self):
        while not self._stop.is_set():
            try:
                data = self.ser.read(65536)
            except serial.SerialException as e:
                self.on_message("error", {"error": f"connection lost: {e}"})
                break
            if data:
                for kind, obj in self.parser.feed(data):
                    self.on_message(kind, obj)

    def send(self, line: str):
        if self.ser:
            self.ser.write((line.strip() + "\n").encode())

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)
        if self.ser:
            self.ser.close()
        self.ser = None


class SimDevice:
    """Behaves like the scanner: answers commands, streams SCAN frames while scanning.
    The GUI selects what is under the virtual head with set_target()."""

    def __init__(self, on_message, speedup=4.0):
        self.on_message = on_message
        self.sim = VehicleScanSim()
        self.speedup = speedup
        self.target = ("air",)
        self._scanning = threading.Event()
        self._thread = None
        self._alive = False

    def connect(self):
        self._alive = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self.send("INFO")

    def set_target(self, *target):
        self.target = target

    def panel_names(self):
        return [p.name for p in self.sim.panels]

    def send(self, line: str):
        cmd = line.strip().split()
        if not cmd:
            return
        c = cmd[0].upper()
        if c == "INFO":
            self.on_message("json", {"info": {"device": "PaintScope-240 (simulator)", "fw": "sim", "protocol": 1,
                                              "rf_start_ghz": 222.5, "rf_stop_ghz": 267.5, "bandwidth_ghz": 45.0,
                                              "ramp_us": 512.0, "period_samples": 128, "skip": 6, "n_avg": 16,
                                              "adc_sps": 250000, "encoder": True, "imu": True, "oled": True,
                                              "vbat": 3.92, "usb_power": True, "radar_on": True, "locked": True}})
        elif c == "START":
            self._scanning.set()
            self.on_message("json", {"event": "scan_start"})
        elif c == "STOP":
            self._scanning.clear()
            self.on_message("json", {"event": "scan_stop"})
        elif c == "PING":
            self.on_message("json", {"pong": True})
        else:
            self.on_message("json", {"ack": c})

    def _run(self):
        while self._alive:
            if not self._scanning.wait(0.1):
                continue
            tgt = self.target
            if tgt[0] in ("air", "metal"):
                fr_fn = self.sim.calibration_air if tgt[0] == "air" else self.sim.calibration_metal
                while self._scanning.is_set() and self._alive and self.target == tgt:
                    self.on_message("scan", fr_fn())
                    time.sleep(0.01)
            else:
                panel = next((p for p in self.sim.panels if p.name == tgt[1]), self.sim.panels[0])
                for fr in self.sim.scan_pass(panel, tgt[2]):
                    if not (self._scanning.is_set() and self._alive):
                        break
                    self.on_message("scan", fr)
                    time.sleep(0.01 / self.speedup)
                else:
                    self._scanning.clear()
                    self.on_message("json", {"event": "scan_stop", "reason": "end of panel"})

    def close(self):
        self._alive = False
        self._scanning.clear()
