"""Command line tools.

  python -m paintscope.cli demo   [--out demo.psproj] [--pdf demo.pdf]   simulate + analyse + report a demo car
  python -m paintscope.cli report  project.psproj report.pdf [--company NAME]
  python -m paintscope.cli analyse project.psproj                        (re-)analyse and save in place
  python -m paintscope.cli ports                                         list serial ports
  python -m paintscope.cli monitor COM5 [--seconds 10]                   print what the scanner sends
"""
from __future__ import annotations

import argparse
import sys
import time

from .analysis import Thresholds
from .processing import Calibration
from .project import Project, Vehicle
from .report import build_report
from .simulator import VehicleScanSim


def cmd_demo(a):
    sim = VehicleScanSim(seed=3)
    pr = Project()
    pr.step_mm = a.step
    pr.vehicle = Vehicle(make="Demo", model="Simulated sedan", year="2019", vin="SIMULATED0000001", plate="DEMO-001",
                         color="Silver metallic", odometer_km="84 200", inspector="PaintScope simulator",
                         location="Test bench", notes="Simulated scan of the demo vehicle")
    air = [sim.calibration_air() for _ in range(40)]
    ref = [sim.calibration_metal() for _ in range(40)]
    import numpy as np
    pr.calibration = Calibration(air[0].freqs, np.mean([f.iq for f in air], 0), np.mean([f.iq for f in ref], 0))
    for panel in sim.panels:
        p = pr.panel(panel.name)
        p.spacing_mm = a.spacing
        y = 20.0
        while y <= panel.height - 20:
            pr.add_pass(panel.name, list(sim.scan_pass(panel, y)), y - 20.0)
            y += a.spacing
    t0 = time.time()
    pr.analyse(lambda k, n, t: print(f"\r  analysed {k}/{n} passes ({t})      ", end="", flush=True))
    print(f"\n  analysis took {time.time() - t0:.0f} s")
    for s in pr.summaries():
        print(f"  {s.name:18s} paint {s.paint_median_um:5.0f} um  filler {s.filler_area_cm2:5.0f} cm2  dents {s.dents} "
              f"({s.hidden_dents} hidden)  -> {s.verdict}")
        for f in s.findings:
            print(f"      {f.kind:13s} x={f.x_mm:5.0f} y={f.y_mm:5.0f}  {f.length_mm:4.0f} x {f.width_mm:4.0f} mm  {f.depth_um:6.0f} um")
    if a.out:
        pr.save(a.out)
        print("  saved", a.out)
    if a.pdf:
        build_report(pr, a.pdf, company=a.company)
        print("  report", a.pdf)


def cmd_report(a):
    pr = Project.load(a.project)
    if any(sp.result is None for p in pr.panels.values() for sp in p.passes):
        pr.analyse()
    build_report(pr, a.pdf, company=a.company)
    print("report written to", a.pdf)


def cmd_analyse(a):
    pr = Project.load(a.project)
    pr.reanalyse(lambda k, n, t: print(f"\r{k}/{n} {t}     ", end="", flush=True))
    pr.save(a.project)
    print("\nsaved", a.project)


def cmd_ports(a):
    from .device import list_ports
    for dev, label, ours in list_ports():
        print(("* " if ours else "  ") + label)


def cmd_monitor(a):
    from .device import SerialDevice
    n = {"scan": 0}

    def on(kind, obj):
        if kind == "scan":
            n["scan"] += 1
            if n["scan"] % 50 == 1:
                print(f"SCAN seq {obj.seq} pos {obj.pos_mm:.1f} mm n_avg {obj.n_avg} |iq| {abs(obj.iq).mean():.0f} "
                      f"flags {obj.flags:#x} clip {obj.clip}")
        else:
            print(kind, obj)

    d = SerialDevice(a.port, on)
    d.connect()
    d.send("START")
    time.sleep(a.seconds)
    d.send("STOP")
    time.sleep(0.3)
    d.close()
    print(f"{n['scan']} scan frames, {d.parser.crc_errors} CRC errors")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="paintscope")
    sp = ap.add_subparsers(dest="cmd", required=True)
    d = sp.add_parser("demo")
    d.add_argument("--out", default="demo.psproj")
    d.add_argument("--pdf", default="demo_report.pdf")
    d.add_argument("--spacing", type=float, default=25.0)
    d.add_argument("--step", type=float, default=2.0)
    d.add_argument("--company", default="")
    d.set_defaults(fn=cmd_demo)
    r = sp.add_parser("report")
    r.add_argument("project")
    r.add_argument("pdf")
    r.add_argument("--company", default="")
    r.set_defaults(fn=cmd_report)
    n = sp.add_parser("analyse")
    n.add_argument("project")
    n.set_defaults(fn=cmd_analyse)
    p = sp.add_parser("ports")
    p.set_defaults(fn=cmd_ports)
    m = sp.add_parser("monitor")
    m.add_argument("port")
    m.add_argument("--seconds", type=float, default=10)
    m.set_defaults(fn=cmd_monitor)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
