"""PaintScope desktop application (PyQt5)."""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

import numpy as np
from PyQt5 import QtCore, QtGui, QtWidgets
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle

from . import __version__
from .analysis import panel_grid, panel_summary
from .device import SIM_PORT, SerialDevice, SimDevice, list_ports
from .processing import Calibration, _grid_best, gate_matrix, range_profile
from .project import PANELS, Project, Vehicle
from .report import build_report, verdict_color


class Bridge(QtCore.QObject):
    message = QtCore.pyqtSignal(str, object)


class Worker(QtCore.QThread):
    progress = QtCore.pyqtSignal(int, int, str)
    done = QtCore.pyqtSignal(object)
    failed = QtCore.pyqtSignal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(lambda a, b, t="": self.progress.emit(a, b, t)))
        except Exception:
            self.failed.emit(traceback.format_exc())


class Canvas(FigureCanvasQTAgg):
    def __init__(self, rows=1, cols=1, h=4):
        self.fig = Figure(figsize=(6, h), tight_layout=True)
        super().__init__(self.fig)
        self.axes = [self.fig.add_subplot(rows, cols, i + 1) for i in range(rows * cols)]


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"PaintScope {__version__} - paint, filler & hidden dent scanner")
        self.resize(1400, 860)
        self.project = Project()
        self.path: Path | None = None
        self.dev = None
        self.bridge = Bridge()
        self.bridge.message.connect(self.on_message)
        self.recording = None          # None | 'air' | 'metal' | 'pass'
        self.rec_frames = []
        self.live_x, self.live_paint, self.live_filler = [], [], []
        self.last_frame = None
        self.info = {}
        self._build()
        self.refresh_ports()
        self.refresh_panels()
        self.timer = QtCore.QTimer(self, interval=150, timeout=self.redraw_live)
        self.timer.start()

    # ------------------------------------------------------------------ UI
    def _build(self):
        tb = self.addToolBar("device")
        tb.setMovable(False)
        self.port = QtWidgets.QComboBox(minimumWidth=320)
        tb.addWidget(QtWidgets.QLabel(" Scanner: "))
        tb.addWidget(self.port)
        tb.addAction("⟳", self.refresh_ports)
        self.btn_conn = QtWidgets.QPushButton("Connect", clicked=self.toggle_connect)
        tb.addWidget(self.btn_conn)
        tb.addSeparator()
        self.status_dev = QtWidgets.QLabel("not connected")
        tb.addWidget(self.status_dev)

        m = self.menuBar().addMenu("&File")
        m.addAction("&New inspection", self.new_project, QtGui.QKeySequence.New)
        m.addAction("&Open…", self.open_project, QtGui.QKeySequence.Open)
        m.addAction("&Save", self.save_project, QtGui.QKeySequence.Save)
        m.addAction("Save &as…", lambda: self.save_project(True))
        m.addSeparator()
        m.addAction("Export &PDF report…", self.export_pdf, "Ctrl+P")
        m.addSeparator()
        m.addAction("&Quit", self.close)
        a = self.menuBar().addMenu("&Analysis")
        a.addAction("Analyse new passes", lambda: self.analyse(False), "F5")
        a.addAction("Re-analyse everything", lambda: self.analyse(True))
        h = self.menuBar().addMenu("&Help")
        h.addAction("About", lambda: QtWidgets.QMessageBox.about(self, "PaintScope",
                    f"PaintScope PC {__version__}\n240 GHz FMCW paint / body-filler / hidden-dent scanner."))

        # left: vehicle + panels + calibration
        left = QtWidgets.QWidget()
        lv = QtWidgets.QVBoxLayout(left)
        gb = QtWidgets.QGroupBox("Vehicle")
        fl = QtWidgets.QFormLayout(gb)
        self.vfields = {}
        for key, label in [("make", "Make"), ("model", "Model"), ("year", "Year"), ("vin", "VIN"), ("plate", "Plate"),
                           ("color", "Colour"), ("odometer_km", "Odometer km"), ("inspector", "Inspector"),
                           ("location", "Location")]:
            e = QtWidgets.QLineEdit()
            e.editingFinished.connect(self.store_vehicle)
            fl.addRow(label, e)
            self.vfields[key] = e
        lv.addWidget(gb)

        gc = QtWidgets.QGroupBox("Calibration (once per session)")
        cl = QtWidgets.QGridLayout(gc)
        self.btn_air = QtWidgets.QPushButton("1. Hold in AIR → record", clicked=lambda: self.record_cal("air"))
        self.btn_metal = QtWidgets.QPushButton("2. On METAL plate → record", clicked=lambda: self.record_cal("metal"))
        self.cal_state = QtWidgets.QLabel("not calibrated")
        cl.addWidget(self.btn_air, 0, 0)
        cl.addWidget(self.btn_metal, 0, 1)
        cl.addWidget(self.cal_state, 1, 0, 1, 2)
        lv.addWidget(gc)

        gp = QtWidgets.QGroupBox("Panels")
        pl = QtWidgets.QVBoxLayout(gp)
        self.panel_list = QtWidgets.QListWidget()
        self.panel_list.currentTextChanged.connect(self.panel_changed)
        pl.addWidget(self.panel_list)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Pass spacing"))
        self.spacing = QtWidgets.QSpinBox(suffix=" mm", minimum=10, maximum=300, value=25)
        self.spacing.valueChanged.connect(self.spacing_changed)
        row.addWidget(self.spacing)
        pl.addLayout(row)
        self.btn_pass = QtWidgets.QPushButton("▶ Start pass", clicked=self.toggle_pass)
        self.btn_pass.setStyleSheet("font-weight:bold; padding:8px")
        pl.addWidget(self.btn_pass)
        self.btn_undo = QtWidgets.QPushButton("Delete last pass", clicked=self.delete_last_pass)
        pl.addWidget(self.btn_undo)
        self.pass_info = QtWidgets.QLabel("")
        pl.addWidget(self.pass_info)
        lv.addWidget(gp, 1)
        dock = QtWidgets.QDockWidget("Inspection", self)
        dock.setWidget(left)
        dock.setFeatures(QtWidgets.QDockWidget.NoDockWidgetFeatures)
        self.addDockWidget(QtCore.Qt.LeftDockWidgetArea, dock)

        # centre tabs
        self.tabs = QtWidgets.QTabWidget()
        self.setCentralWidget(self.tabs)
        live = QtWidgets.QWidget()
        ll = QtWidgets.QVBoxLayout(live)
        self.live_canvas = Canvas(2, 1, 6)
        ll.addWidget(self.live_canvas)
        self.live_label = QtWidgets.QLabel("")
        self.live_label.setStyleSheet("font-size:15px")
        ll.addWidget(self.live_label)
        self.tabs.addTab(live, "Live")

        pm = QtWidgets.QWidget()
        pv = QtWidgets.QVBoxLayout(pm)
        self.map_canvas = Canvas(3, 1, 8)
        pv.addWidget(NavigationToolbar2QT(self.map_canvas, self))
        pv.addWidget(self.map_canvas, 3)
        self.find_table = QtWidgets.QTableWidget(0, 5)
        self.find_table.setHorizontalHeaderLabels(["Type", "x (mm)", "y (mm)", "Size (mm)", "Depth / thickness"])
        self.find_table.horizontalHeader().setStretchLastSection(True)
        pv.addWidget(self.find_table, 1)
        self.tabs.addTab(pm, "Panel map")

        rp = QtWidgets.QWidget()
        rv = QtWidgets.QVBoxLayout(rp)
        self.sum_table = QtWidgets.QTableWidget(0, 7)
        self.sum_table.setHorizontalHeaderLabels(["Panel", "Passes", "Paint median µm", "Paint p95 µm", "Filler cm²",
                                                  "Dents (hidden)", "Verdict"])
        self.sum_table.horizontalHeader().setStretchLastSection(True)
        rv.addWidget(self.sum_table)
        th = QtWidgets.QGroupBox("Thresholds")
        tl = QtWidgets.QFormLayout(th)
        self.th_fields = {}
        for key, label, mx in [("oem_max_um", "Factory paint max (µm)", 1000), ("heavy_um", "Heavy repaint (µm)", 2000),
                               ("filler_um", "Filler min (µm)", 3000), ("dent_um", "Dent min depth (µm)", 3000),
                               ("dent_min_width_mm", "Dent min width (mm)", 200)]:
            s = QtWidgets.QDoubleSpinBox(maximum=mx, decimals=0)
            s.setValue(getattr(self.project.thresholds, key))
            s.valueChanged.connect(self.store_thresholds)
            tl.addRow(label, s)
            self.th_fields[key] = s
        rv.addWidget(th)
        row = QtWidgets.QHBoxLayout()
        self.company = QtWidgets.QLineEdit(placeholderText="Company name for the report header")
        row.addWidget(self.company)
        row.addWidget(QtWidgets.QPushButton("Analyse", clicked=lambda: self.analyse(False)))
        row.addWidget(QtWidgets.QPushButton("Export PDF report…", clicked=self.export_pdf))
        rv.addLayout(row)
        self.tabs.addTab(rp, "Summary && report")
        self.tabs.currentChanged.connect(lambda i: self.refresh_views())
        self.statusBar().showMessage("Connect the scanner (or choose Simulator), calibrate, then scan panels pass by pass.")

    # ------------------------------------------------------------------ device
    def refresh_ports(self):
        cur = self.port.currentData()
        self.port.clear()
        for dev, label, _ in list_ports():
            self.port.addItem(label, dev)
        self.port.addItem("Simulator (demo vehicle)", SIM_PORT)
        if cur:
            i = self.port.findData(cur)
            if i >= 0:
                self.port.setCurrentIndex(i)

    def toggle_connect(self):
        if self.dev:
            self.dev.close()
            self.dev = None
            self.btn_conn.setText("Connect")
            self.status_dev.setText("not connected")
            self.refresh_panels()
            return
        port = self.port.currentData()
        emit = lambda k, o: self.bridge.message.emit(k, o)
        try:
            self.dev = SimDevice(emit) if port == SIM_PORT else SerialDevice(port, emit)
            self.dev.connect()
        except Exception as e:
            self.dev = None
            QtWidgets.QMessageBox.warning(self, "Connection failed", str(e))
            return
        self.btn_conn.setText("Disconnect")
        if isinstance(self.dev, SimDevice) and not any(self.vfields[k].text() for k in self.vfields):
            for k, v in dict(make="Demo", model="Simulated sedan", year="2019", vin="SIMULATED0000001",
                             inspector="", color="Silver metallic").items():
                self.vfields[k].setText(v)
            self.store_vehicle()
        self.refresh_panels()

    def on_message(self, kind, obj):
        if kind == "scan":
            self.last_frame = obj
            if self.recording:
                self.rec_frames.append(obj)
                if self.recording in ("air", "metal") and len(self.rec_frames) >= 60:
                    self.finish_cal()
            if self.recording == "pass" or self.recording is None:
                self.live_update(obj)
        elif kind in ("json", "error", "text"):
            if isinstance(obj, dict) and "info" in obj:
                self.info = obj["info"]
                i = self.info
                self.status_dev.setText(f"{i.get('device', '?')}  fw {i.get('fw')}  |  {i.get('rf_start_ghz', 0):.1f}–"
                                        f"{i.get('rf_stop_ghz', 0):.1f} GHz  |  battery {i.get('vbat', 0):.2f} V"
                                        f"{'  |  encoder missing!' if not i.get('encoder', True) else ''}")
            elif isinstance(obj, dict) and obj.get("event") == "scan_start" and self.recording is None:
                self.start_pass(from_device=True)          # SCAN button pressed on the scanner
            elif isinstance(obj, dict) and obj.get("event") == "scan_stop" and self.recording == "pass":
                self.stop_pass(from_device=True)
            elif isinstance(obj, dict) and "error" in obj:
                self.statusBar().showMessage(f"Scanner: {obj['error']}", 8000)

    # ------------------------------------------------------------------ calibration
    def record_cal(self, which):
        if not self.dev:
            return QtWidgets.QMessageBox.information(self, "Calibration", "Connect the scanner first.")
        if isinstance(self.dev, SimDevice):
            self.dev.set_target(which)
        self.recording = which
        self.rec_frames = []
        self.dev.send("START")
        self.statusBar().showMessage(f"Recording {which.upper()} reference… keep the scanner still.")

    def finish_cal(self):
        which = self.recording
        self.recording = None
        self.dev.send("STOP")
        frames = self.rec_frames
        iq = np.mean([f.iq for f in frames], axis=0)
        f = frames[0].freqs
        self._cal_tmp = getattr(self, "_cal_tmp", {})
        self._cal_tmp[which] = (f, iq)
        if "air" in self._cal_tmp and "metal" in self._cal_tmp:
            self.project.calibration = Calibration(f, self._cal_tmp["air"][1], self._cal_tmp["metal"][1])
            self.cal_state.setText("✔ calibrated (air + metal)")
        else:
            self.cal_state.setText(f"✔ {which} recorded – now record the {'metal' if which == 'air' else 'air'} reference")
        self.statusBar().showMessage(f"{which.upper()} reference recorded ({len(frames)} frames)", 5000)

    # ------------------------------------------------------------------ passes
    def current_panel(self):
        it = self.panel_list.currentItem()
        return it.data(QtCore.Qt.UserRole) if it else None

    def toggle_pass(self):
        if self.recording == "pass":
            self.stop_pass()
        else:
            self.start_pass()

    def start_pass(self, from_device=False):
        name = self.current_panel()
        if not self.dev or not name:
            return
        if self.project.calibration is None:
            QtWidgets.QMessageBox.information(self, "Calibration", "Record the AIR and METAL references first.")
            if from_device:
                self.dev.send("STOP")
            return
        p = self.project.panel(name)
        p.spacing_mm = self.spacing.value()
        y = len(p.passes) * p.spacing_mm
        if isinstance(self.dev, SimDevice):
            simp = next((q for q in self.dev.sim.panels if q.name == name), None)
            if simp is None:
                QtWidgets.QMessageBox.information(self, "Simulator", f"The demo vehicle has: {', '.join(self.dev.panel_names())}")
                return
            if y > simp.height - 20:
                QtWidgets.QMessageBox.information(self, "Panel done", "All passes of this panel are scanned.")
                return
            self.dev.set_target("panel", name, y + 20)
        self.recording = "pass"
        self.rec_frames = []
        self.live_x, self.live_paint, self.live_filler = [], [], []
        if not from_device:
            self.dev.send("START")
        self.btn_pass.setText("■ Stop pass")
        self.statusBar().showMessage(f"Scanning {name}, pass {len(p.passes) + 1} at y = {y:.0f} mm – glide steadily along the panel.")

    def stop_pass(self, from_device=False):
        if self.recording != "pass":
            return
        if not from_device:
            self.dev.send("STOP")
        self.recording = None
        self.btn_pass.setText("▶ Start pass")
        name = self.current_panel()
        if len(self.rec_frames) < 20:
            self.statusBar().showMessage("Pass too short – discarded.", 5000)
            return
        sp = self.project.add_pass(name, self.rec_frames)
        self.statusBar().showMessage(f"{name}: pass at y = {sp.y_mm:.0f} mm stored ({len(sp.frames)} frames). "
                                     "Move one pass-spacing sideways and scan the next pass.", 8000)
        self.refresh_panels()
        if isinstance(self.dev, SimDevice):
            QtCore.QTimer.singleShot(300, self.auto_next_sim_pass)

    def auto_next_sim_pass(self):
        if self.recording is None and isinstance(self.dev, SimDevice):
            name = self.current_panel()
            simp = next((q for q in self.dev.sim.panels if q.name == name), None)
            if simp and len(self.project.panel(name).passes) * self.spacing.value() <= simp.height - 20:
                self.start_pass()

    def delete_last_pass(self):
        name = self.current_panel()
        if name and name in self.project.panels and self.project.panels[name].passes:
            self.project.panels[name].passes.pop()
            self.refresh_panels()

    def spacing_changed(self, v):
        name = self.current_panel()
        if name and name in self.project.panels and not self.project.panels[name].passes:
            self.project.panels[name].spacing_mm = v

    def panel_changed(self, _):
        name = self.current_panel()
        if name in self.project.panels:
            self.spacing.setValue(int(self.project.panels[name].spacing_mm))
        self.refresh_views()

    def refresh_panels(self):
        cur = self.current_panel()
        names = list(PANELS)
        if isinstance(self.dev, SimDevice):
            names = self.dev.panel_names() + [n for n in PANELS if n not in self.dev.panel_names()]
        for n in self.project.panels:
            if n not in names:
                names.append(n)
        self.panel_list.blockSignals(True)
        self.panel_list.clear()
        sums = {s.name: s for s in self.project.summaries()}
        for n in names:
            p = self.project.panels.get(n)
            k = len(p.passes) if p else 0
            done = sum(1 for sp in p.passes if sp.result is not None) if p else 0
            it = QtWidgets.QListWidgetItem(f"{n}   [{k} pass{'es' if k != 1 else ''}{', analysed' if k and done == k else ''}]")
            it.setData(QtCore.Qt.UserRole, n)
            s = sums.get(n)
            pix = QtGui.QPixmap(12, 12)
            pix.fill(QtGui.QColor(verdict_color(s) if s and s.passes else "#c9ced6"))
            it.setIcon(QtGui.QIcon(pix))
            self.panel_list.addItem(it)
            if n == cur:
                self.panel_list.setCurrentItem(it)
        if self.panel_list.currentRow() < 0:
            self.panel_list.setCurrentRow(0)
        self.panel_list.blockSignals(False)
        name = self.current_panel()
        p = self.project.panels.get(name)
        self.pass_info.setText(f"{len(p.passes) if p else 0} passes on {name}")

    # ------------------------------------------------------------------ live view
    def live_update(self, fr):
        cal = self.project.calibration
        if cal is None or len(cal.f) != len(fr.iq) or self.recording != "pass":
            return
        if len(self.rec_frames) % 4:
            return
        g = cal.gamma(fr.iq)
        m = gate_matrix(cal.f, 6e-3)
        lift, tp, tfl = _grid_best(cal.f, m @ g, m, 0.0, "coat", top=1)[0]
        self.live_x.append(fr.pos_mm)
        self.live_paint.append(tp * 1e6)
        self.live_filler.append(tfl * 1e6)

    def redraw_live(self):
        if self.tabs.currentIndex() != 0 or self.last_frame is None:
            return
        fr = self.last_frame
        ax1, ax2 = self.live_canvas.axes
        ax1.clear()
        cal = self.project.calibration
        if cal is not None and len(cal.f) == len(fr.iq):
            d, mag = range_profile(cal.f, cal.gamma(fr.iq))
            ax1.plot(d, 20 * np.log10(mag + 1e-6), lw=1)
            ax1.set_xlim(-15, 40)
            ax1.set_ylim(-60, 10)
            ax1.set_xlabel("distance from datum (mm)")
            ax1.set_ylabel("dB")
            ax1.set_title("Calibrated range profile (metal echo at the coating's optical depth)", fontsize=9, loc="left")
        else:
            ax1.plot(np.abs(fr.iq), lw=1)
            ax1.set_title("Raw IF magnitude (calibrate to see the range profile)", fontsize=9, loc="left")
        ax2.clear()
        if self.live_x:
            ax2.plot(self.live_x, self.live_paint, ".", ms=2, label="paint µm")
            ax2.plot(self.live_x, self.live_filler, ".", ms=2, color="#c53030", label="filler µm")
            ax2.axhline(self.project.thresholds.oem_max_um, color="#e8b10b", lw=0.8, ls="--")
            ax2.legend(fontsize=8, loc="upper right")
        ax2.set_xlabel("position (mm)")
        ax2.set_ylabel("µm (quick estimate)")
        self.live_canvas.draw_idle()
        self.live_label.setText(f"position {fr.pos_mm:7.1f} mm   speed {fr.speed_mm_s:5.0f} mm/s   tilt {fr.tilt_deg:5.2f}°"
                                f"   battery {fr.vbat_v:.2f} V   {'SYNC LOCKED' if fr.flags & 2 else 'no sync'}"
                                + ("   ⚠ ADC clipping" if fr.clip else ""))

    # ------------------------------------------------------------------ analysis & views
    def analyse(self, everything=False):
        if self.project.calibration is None:
            return QtWidgets.QMessageBox.information(self, "Analyse", "No calibration in this project.")
        dlg = QtWidgets.QProgressDialog("Fitting the layer model…", None, 0, 100, self)
        dlg.setWindowModality(QtCore.Qt.WindowModal)
        dlg.setMinimumDuration(0)
        fn = (lambda prog: self.project.reanalyse(prog)) if everything else (lambda prog: self.project.analyse(prog))
        self.worker = Worker(fn)
        self.worker.progress.connect(lambda a, b, t: (dlg.setMaximum(b), dlg.setValue(a), dlg.setLabelText(f"Analysing {t}…")))
        self.worker.done.connect(lambda _: (dlg.close(), self.refresh_panels(), self.refresh_views()))
        self.worker.failed.connect(lambda e: (dlg.close(), QtWidgets.QMessageBox.critical(self, "Analysis failed", e)))
        self.worker.start()

    def refresh_views(self):
        idx = self.tabs.currentIndex()
        if idx == 1:
            self.draw_panel_map()
        elif idx == 2:
            self.fill_summary()

    def draw_panel_map(self):
        name = self.current_panel()
        p = self.project.panels.get(name)
        for ax in self.map_canvas.axes:
            ax.clear()
        self.find_table.setRowCount(0)
        res = [sp.result for sp in p.passes if sp.result is not None] if p else []
        if not res:
            self.map_canvas.axes[0].set_title(f"{name}: no analysed passes yet (scan, then Analysis → F5)", loc="left")
            self.map_canvas.draw_idle()
            return
        s = panel_summary(name, res, self.project.thresholds, p.spacing_mm)
        th = self.project.thresholds
        for ax, (attr, title, cmap, lo, hi) in zip(self.map_canvas.axes, [
                ("paint", "Paint thickness (µm)", "viridis", 60, max(350, th.heavy_um + 50)),
                ("filler", "Filler / surfacer (µm)", "inferno", 0, 1500),
                ("metal_dev", "Metal deformation (µm, + = dent)", "RdBu_r", -400, 400)]):
            xg, yg, img = panel_grid(res, attr)
            dy = (yg[1] - yg[0]) if len(yg) > 1 else p.spacing_mm
            im = ax.imshow(img, aspect="auto", extent=[xg[0], xg[-1], yg[-1] + dy / 2, yg[0] - dy / 2], cmap=cmap,
                           vmin=lo, vmax=hi, interpolation="nearest")
            ax.set_title(title, fontsize=9, loc="left")
            if not hasattr(ax, "_cb"):
                ax._cb = self.map_canvas.fig.colorbar(im, ax=ax)
            else:
                ax._cb.update_normal(im)
        for f in s.findings:
            ax = self.map_canvas.axes[2 if f.kind in ("dent", "filled_dent") else 1 if f.kind == "filler" else 0]
            ax.add_patch(Rectangle((f.x_mm - f.length_mm / 2, f.y_mm - max(f.width_mm, 20) / 2), f.length_mm,
                                   max(f.width_mm, 20), fill=False, ec="red", lw=1.2, ls="--"))
        self.map_canvas.axes[0].set_title(f"{name}: {s.verdict}\nPaint thickness (µm)", fontsize=9, loc="left")
        self.map_canvas.draw_idle()
        for f in s.findings:
            r = self.find_table.rowCount()
            self.find_table.insertRow(r)
            depth = f"{f.depth_um / 1000:.2f} mm" if f.depth_um >= 1000 else f"{f.depth_um:.0f} µm"
            for c, v in enumerate([f.kind.replace("_", " "), f"{f.x_mm:.0f}", f"{f.y_mm:.0f}",
                                   f"{f.length_mm:.0f} × {f.width_mm:.0f}", depth + "  " + f.note]):
                self.find_table.setItem(r, c, QtWidgets.QTableWidgetItem(v))

    def fill_summary(self):
        sums = self.project.summaries()
        self.sum_table.setRowCount(0)
        for s in sums:
            r = self.sum_table.rowCount()
            self.sum_table.insertRow(r)
            vals = [s.name, str(s.passes), f"{s.paint_median_um:.0f}", f"{s.paint_p95_um:.0f}", f"{s.filler_area_cm2:.0f}",
                    f"{s.dents} ({s.hidden_dents})", s.verdict]
            for c, v in enumerate(vals):
                it = QtWidgets.QTableWidgetItem(v)
                if c == 0:
                    it.setBackground(QtGui.QColor(verdict_color(s)))
                self.sum_table.setItem(r, c, it)
        self.sum_table.resizeColumnsToContents()

    # ------------------------------------------------------------------ project
    def store_vehicle(self):
        for k, e in self.vfields.items():
            setattr(self.project.vehicle, k, e.text())

    def store_thresholds(self):
        for k, s in self.th_fields.items():
            setattr(self.project.thresholds, k, s.value())

    def load_fields(self):
        for k, e in self.vfields.items():
            e.setText(getattr(self.project.vehicle, k))
        for k, s in self.th_fields.items():
            s.setValue(getattr(self.project.thresholds, k))
        self.cal_state.setText("✔ calibrated" if self.project.calibration else "not calibrated")

    def new_project(self):
        cal = self.project.calibration
        self.project = Project()
        self.project.calibration = cal          # keep the session calibration
        self.path = None
        self.load_fields()
        self.refresh_panels()
        self.refresh_views()

    def open_project(self):
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open inspection", "", "PaintScope project (*.psproj)")
        if fn:
            self.project = Project.load(fn)
            self.path = Path(fn)
            self.load_fields()
            self.refresh_panels()
            self.refresh_views()

    def save_project(self, as_new=False):
        self.store_vehicle()
        if self.path is None or as_new:
            v = self.project.vehicle
            default = f"{v.make}_{v.model}_{v.vin or 'inspection'}.psproj".replace(" ", "_")
            fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save inspection", default, "PaintScope project (*.psproj)")
            if not fn:
                return
            self.path = Path(fn)
        self.project.save(self.path)
        self.statusBar().showMessage(f"Saved {self.path}", 5000)

    def export_pdf(self):
        self.store_vehicle()
        pending = any(sp.result is None for p in self.project.panels.values() for sp in p.passes)
        if pending:
            QtWidgets.QMessageBox.information(self, "Report", "Some passes are not analysed yet – run Analysis first (F5).")
            return
        v = self.project.vehicle
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export report", f"Inspection_{v.vin or v.model or 'vehicle'}.pdf",
                                                      "PDF (*.pdf)")
        if fn:
            build_report(self.project, fn, company=self.company.text())
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(fn))

    def closeEvent(self, e):
        if self.dev:
            self.dev.close()
        super().closeEvent(e)


def main():
    app = QtWidgets.QApplication(sys.argv)
    app.setStyle("Fusion")
    w = MainWindow()
    w.show()
    sys.exit(app.exec_())
