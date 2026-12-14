"""PDF inspection report (reportlab + matplotlib)."""
from __future__ import annotations

import io
from datetime import datetime

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle, Ellipse
import numpy as np
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from . import __version__
from .analysis import panel_grid

C_OK, C_REPAINT, C_FILLER, C_DENT, C_NONE = "#2e9e5b", "#e8b10b", "#d6312b", "#ef7d22", "#c9ced6"
KIND_LABEL = {"dent": "Dent (unrepaired)", "filled_dent": "Hidden dent under filler", "filler": "Body filler",
              "repaint": "Repaint", "heavy_repaint": "Heavy repaint / surfacer"}

# top-view car layout: name -> (x, y, w, h) in a 100 x 230 box (front at the top)
LAYOUT = {
    "Front bumper": (15, 0, 70, 10), "Hood": (20, 12, 60, 50), "Roof": (22, 92, 56, 62), "Trunk lid": (22, 190, 56, 28),
    "Rear bumper": (15, 220, 70, 10),
    "Front left fender": (2, 14, 16, 46), "Front left door": (2, 64, 16, 52), "Rear left door": (2, 118, 16, 46),
    "Rear left quarter": (2, 166, 16, 50), "Left sill": (-8, 64, 8, 100),
    "Front right fender": (82, 14, 16, 46), "Front right door": (82, 64, 16, 52), "Rear right door": (82, 118, 16, 46),
    "Rear right quarter": (82, 166, 16, 50), "Right sill": (100, 64, 8, 100),
}


def _png(fig, dpi=170):
    b = io.BytesIO()
    fig.savefig(b, format="png", dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    b.seek(0)
    return b


def verdict_color(s):
    if s is None or s.passes == 0:
        return C_NONE
    if s.filler_area_cm2 > 0.5 or s.hidden_dents:
        return C_FILLER
    if "REPAINT" in s.verdict or "repaint" in s.verdict:
        return C_REPAINT
    if s.dents:
        return C_DENT
    return C_OK


def car_diagram(summaries):
    by = {s.name: s for s in summaries}
    fig, ax = plt.subplots(figsize=(3.6, 6.4))
    ax.add_patch(FancyBboxPatch((0, 0), 100, 230, boxstyle="round,pad=2,rounding_size=22", fc="#f4f5f7", ec="#7d8590", lw=1.2))
    ax.add_patch(Rectangle((22, 64, ), 56, 26, fc="#dfe6ee", ec="#7d8590", lw=0.8))        # windscreen
    ax.add_patch(Rectangle((22, 156), 56, 30, fc="#dfe6ee", ec="#7d8590", lw=0.8))         # rear window
    for nm, (x, y, w, h) in LAYOUT.items():
        s = by.get(nm)
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.3,rounding_size=3", fc=verdict_color(s),
                                    ec="white", lw=1.5, alpha=0.95))
        if s is not None and s.passes:
            label = f"{s.paint_median_um:.0f}"
            ax.text(x + w / 2, y + h / 2, label, ha="center", va="center", fontsize=7, color="white", fontweight="bold")
    for wx, wy in [(-4, 30), (96, 30), (-4, 185), (96, 185)]:
        ax.add_patch(Ellipse((wx + 4, wy), 9, 26, fc="#3b4048"))
    ax.text(50, -8, "FRONT", ha="center", fontsize=7, color="#555")
    ax.set_xlim(-14, 114)
    ax.set_ylim(236, -14)
    ax.set_aspect("equal")
    ax.axis("off")
    return _png(fig)


def legend_table(styles):
    items = [(C_OK, "Original paint"), (C_REPAINT, "Repainted"), (C_DENT, "Unrepaired dent"),
             (C_FILLER, "Body filler / hidden accident damage"), (C_NONE, "Not scanned")]
    data = [["", t] for _, t in items]
    t = Table(data, colWidths=[6 * mm, 60 * mm], rowHeights=6 * mm)
    st = [("FONTSIZE", (0, 0), (-1, -1), 8), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
    for i, (c, _) in enumerate(items):
        st.append(("BACKGROUND", (0, i), (0, i), colors.HexColor(c)))
    t.setStyle(TableStyle(st))
    return t


def panel_maps(panel_name, passes, findings, th):
    res = [sp for sp in passes if sp is not None]
    xg, yg, paint = panel_grid(res, "paint")
    if xg is None:
        return None
    _, _, filler = panel_grid(res, "filler")
    _, _, dent = panel_grid(res, "metal_dev")
    fig, axs = plt.subplots(3, 1, figsize=(7.2, 7.4), sharex=True)
    ext = [xg[0], xg[-1], yg[-1] + 0.5 * (yg[1] - yg[0] if len(yg) > 1 else 50), yg[0] - 0.5 * (yg[1] - yg[0] if len(yg) > 1 else 50)]
    specs = [(paint, "Paint thickness (µm)", "viridis", 60, max(350, th.heavy_um + 50)),
             (filler, "Filler / surfacer layer (µm)", "inferno", 0, max(800, np.nanmax(filler) if np.isfinite(np.nanmax(filler)) else 800)),
             (dent, "Metal deformation (µm, + = depression)", "RdBu_r", -400, 400)]
    for ax, (img, title, cmap, lo, hi) in zip(axs, specs):
        im = ax.imshow(img, aspect="auto", extent=ext, cmap=cmap, vmin=lo, vmax=hi, interpolation="nearest")
        ax.set_title(title, fontsize=9, loc="left")
        ax.set_ylabel("pass offset (mm)", fontsize=7)
        ax.tick_params(labelsize=7)
        cb = fig.colorbar(im, ax=ax, pad=0.01)
        cb.ax.tick_params(labelsize=7)
    for f in findings:
        ax = axs[2] if f.kind in ("dent", "filled_dent") else axs[1] if f.kind == "filler" else axs[0]
        ax.add_patch(Rectangle((f.x_mm - f.length_mm / 2, f.y_mm - max(f.width_mm, 20) / 2), f.length_mm, max(f.width_mm, 20),
                               fill=False, ec="red" if f.kind in ("filled_dent", "filler") else "black", lw=1.2, ls="--"))
    axs[2].set_xlabel("position along scan (mm)", fontsize=8)
    fig.suptitle(panel_name, fontsize=11, x=0.02, ha="left", fontweight="bold")
    fig.tight_layout()
    return _png(fig)


def profile_plot(pr, title):
    fig, ax1 = plt.subplots(figsize=(7.2, 2.4))
    ax1.plot(pr.x, pr.paint, color="#2b6cb0", lw=1, label="paint (µm)")
    ax1.plot(pr.x, pr.filler, color="#c53030", lw=1, label="filler (µm)")
    ax1.set_ylabel("thickness (µm)", fontsize=8)
    ax2 = ax1.twinx()
    ax2.plot(pr.x, pr.metal_dev, color="#444", lw=0.9, ls="--", label="metal deformation (µm)")
    ax2.set_ylabel("deformation (µm)", fontsize=8)
    ax1.set_xlabel("position (mm)", fontsize=8)
    ax1.tick_params(labelsize=7)
    ax2.tick_params(labelsize=7)
    h1, l1 = ax1.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, fontsize=7, loc="upper right")
    ax1.set_title(title, fontsize=9, loc="left")
    fig.tight_layout()
    return _png(fig)


def build_report(project, path, company="", logo_path=None):
    summaries = project.summaries()
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=styles["Heading1"], fontSize=18, spaceAfter=6, textColor=colors.HexColor("#1a202c"))
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontSize=13, spaceBefore=6, spaceAfter=4)
    body = ParagraphStyle("b", parent=styles["BodyText"], fontSize=9, leading=12)
    small = ParagraphStyle("s", parent=body, fontSize=7.5, leading=9.5, textColor=colors.HexColor("#4a5568"))
    big = ParagraphStyle("big", parent=body, fontSize=12, leading=15, alignment=TA_CENTER)
    v = project.vehicle

    def on_page(c, doc):
        c.saveState()
        c.setFont("Helvetica", 7)
        c.setFillColor(colors.HexColor("#718096"))
        c.drawString(15 * mm, 10 * mm, f"PaintScope 240 GHz inspection report  |  {v.make} {v.model} {v.vin}  |  {v.date}")
        c.drawRightString(195 * mm, 10 * mm, f"page {doc.page}")
        c.restoreState()

    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm,
                            bottomMargin=16 * mm, title="Vehicle paint & body inspection", author=company or "PaintScope")
    story = []
    story.append(Paragraph("Vehicle Paint &amp; Body Inspection", h1))
    story.append(Paragraph(f"{company + ' — ' if company else ''}PaintScope 240 GHz radar scan, software {__version__}", small))
    story.append(Spacer(1, 4 * mm))
    vt = [["Make / model", f"{v.make} {v.model}", "Year", v.year], ["VIN", v.vin, "Plate", v.plate],
          ["Colour", v.color, "Odometer", f"{v.odometer_km} km" if v.odometer_km else ""],
          ["Inspector", v.inspector, "Date", v.date], ["Location", v.location, "", ""]]
    t = Table(vt, colWidths=[28 * mm, 62 * mm, 22 * mm, 68 * mm])
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8.5), ("TEXTCOLOR", (0, 0), (0, -1), colors.HexColor("#4a5568")),
                           ("TEXTCOLOR", (2, 0), (2, -1), colors.HexColor("#4a5568")),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#e2e8f0"))]))
    story.append(t)
    story.append(Spacer(1, 5 * mm))

    scanned = [s for s in summaries if s.passes]
    n_fill = sum(1 for s in scanned if s.filler_area_cm2 > 0.5 or s.hidden_dents)
    n_rep = sum(1 for s in scanned if "REPAINT" in s.verdict or "repaint" in s.verdict)
    n_dent = sum(s.dents - s.hidden_dents for s in scanned)
    if n_fill:
        overall = f"<b><font color='{C_FILLER}'>Accident repair detected</font></b>: body filler on {n_fill} panel(s)"
    elif n_rep:
        overall = f"<b><font color='{C_REPAINT}'>Repainted panels</font></b>: {n_rep} panel(s), no body filler found"
    else:
        overall = f"<b><font color='{C_OK}'>No repaint or filler found</font></b> on the scanned panels"
    if n_dent:
        overall += f"; {n_dent} unrepaired dent(s)"
    story.append(Paragraph(overall, big))
    story.append(Spacer(1, 4 * mm))
    diagram = Image(car_diagram(summaries), width=62 * mm, height=110 * mm)
    rows = [["Panel", "Paint µm\nmedian / p95", "Filler\ncm² / max µm", "Dents\n(hidden)", "Verdict"]]
    for s in summaries:
        rows.append([s.name, f"{s.paint_median_um:.0f} / {s.paint_p95_um:.0f}" if s.passes else "—",
                     f"{s.filler_area_cm2:.0f} / {s.filler_max_um:.0f}" if s.filler_area_cm2 > 0 else "—",
                     f"{s.dents} ({s.hidden_dents})" if s.passes else "—", Paragraph(s.verdict, small)])
    st = Table(rows, colWidths=[27 * mm, 20 * mm, 20 * mm, 13 * mm, 38 * mm], repeatRows=1)
    sty = [("FONTSIZE", (0, 0), (-1, -1), 7.5), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2d3748")),
           ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
           ("LINEBELOW", (0, 1), (-1, -1), 0.3, colors.HexColor("#e2e8f0"))]
    for i, s in enumerate(summaries, start=1):
        sty.append(("LINEBEFORE", (0, i), (0, i), 4, colors.HexColor(verdict_color(s))))
    st.setStyle(TableStyle(sty))
    story.append(Table([[diagram, st]], colWidths=[66 * mm, 118 * mm], style=[("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(Spacer(1, 3 * mm))
    story.append(legend_table(styles))
    story.append(Paragraph("Numbers on the car diagram: median paint thickness in µm. Factory paint is typically "
                           f"80–{project.thresholds.oem_max_um:.0f} µm.", small))

    # findings
    allf = [f for s in summaries for f in s.findings]
    story.append(PageBreak())
    story.append(Paragraph("Findings", h2))
    if allf:
        rows = [["#", "Panel", "Type", "Position x / y (mm)", "Size (mm)", "Depth /\nthickness", "Note"]]
        order = {"filled_dent": 0, "filler": 1, "dent": 2, "heavy_repaint": 3, "repaint": 4}
        for i, f in enumerate(sorted(allf, key=lambda q: (order.get(q.kind, 9), q.panel)), 1):
            size = f"{f.length_mm:.0f} × {max(f.width_mm, 0):.0f}" if f.width_mm else f"{f.length_mm:.0f}"
            depth = f"{f.depth_um / 1000:.2f} mm" if f.depth_um >= 1000 else f"{f.depth_um:.0f} µm"
            rows.append([str(i), f.panel, KIND_LABEL.get(f.kind, f.kind), f"{f.x_mm:.0f} / {f.y_mm:.0f}", size, depth,
                         Paragraph(f.note, small)])
        ft = Table(rows, colWidths=[7 * mm, 27 * mm, 32 * mm, 24 * mm, 18 * mm, 20 * mm, 52 * mm], repeatRows=1)
        ft.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 7.5), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2d3748")),
                                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("LINEBELOW", (0, 1), (-1, -1), 0.3, colors.HexColor("#e2e8f0"))]))
        story.append(ft)
    else:
        story.append(Paragraph("No findings above the reporting thresholds.", body))
    story.append(Spacer(1, 3 * mm))
    th = project.thresholds
    story.append(Paragraph(
        f"Thresholds: repaint &gt; {th.oem_max_um:.0f} µm, heavy repaint &gt; {th.heavy_um:.0f} µm, body filler &gt; "
        f"{th.filler_um:.0f} µm, dent &gt; {th.dent_um:.0f} µm deep and &gt; {th.dent_min_width_mm:.0f} mm wide. "
        "Positions: x along the scan direction from the start of the first pass, y = pass offset.", small))

    # per panel
    for p in project.panels.values():
        res = [sp.result for sp in p.passes if sp.result is not None]
        if not res:
            continue
        s = next(q for q in summaries if q.name == p.name)
        story.append(PageBreak())
        story.append(Paragraph(f"{p.name} — {s.verdict}", h2))
        story.append(Paragraph(f"{len(res)} passes, {p.spacing_mm:.0f} mm apart, {s.area_cm2:.0f} cm² scanned. "
                               f"Paint median {s.paint_median_um:.0f} µm (95th percentile {s.paint_p95_um:.0f} µm). "
                               + (f"Panel radius along scan ≈ {np.median([r.curvature_r_m for r in res]):.1f} m."
                                  if np.isfinite(np.median([r.curvature_r_m for r in res])) else ""), small))
        img = panel_maps(p.name, res, s.findings, th)
        if img:
            story.append(Image(img, width=180 * mm, height=185 * mm))
        worst = max(res, key=lambda r: float(np.max(np.abs(r.metal_dev)) + np.max(r.filler)))
        story.append(KeepTogether([Image(profile_plot(worst, f"Profile of pass at y = {worst.y_mm:.0f} mm"),
                                         width=180 * mm, height=60 * mm)]))

    story.append(PageBreak())
    story.append(Paragraph("Method and limitations", h2))
    for txt in [
        "<b>Measurement.</b> The scanner radiates a 222–267 GHz FMCW chirp through a lens at the panel. "
        "The paint, primer-surfacer and body filler are partly transparent at these frequencies, and the steel or aluminium "
        "underneath reflects. Each point's reflection spectrum is fitted with a multilayer transmission-line model (paint "
        "layer + filler layer over metal, plus a surface offset), calibrated against free air and a flat metal reference.",
        "<b>Datum.</b> The scanner's wheels ride on the paint and define the reference plane. The apparent depth of the "
        "metal below this plane gives the coating thickness. A depression of the surface between the wheels (an unfilled "
        "dent) is told apart from extra paint by the shape of the reflection spectrum: a thicker dielectric layer adds a "
        "surface reflection and dispersion that an air gap does not. Panel curvature is measured with the "
        "built-in IMU and removed.",
        "<b>Accuracy (expected, pending calibration on reference panels).</b> Total coating thickness ±10–20 µm on flat "
        "panels. Body filler ≥ 0.15 mm detected; its thickness ±50–100 µm. Dents ≥ 0.1 mm deep and ≥ 6 mm wide.",
        "<b>Limitations.</b> Individual paint layers (clear / base / primer) cannot be resolved at 240 GHz (the range "
        "resolution is about 3.3 mm in air). The scanner reports a total coating thickness and a separate "
        "high-permittivity / filler layer. Metallic and effect basecoats, conductive paint, plastic parts (bumpers) and "
        "carbon parts change the response. On plastic parts only relative changes are meaningful. Dents wider than the "
        "64 mm wheel base read shallower than they are. Material constants are factory defaults: calibrate them on known "
        "samples before using the results in disputes.",
        "This report describes the coating and the geometry of the scanned areas only. It is not a structural or safety "
        "assessment of the vehicle.",
    ]:
        story.append(Paragraph(txt, body))
        story.append(Spacer(1, 2 * mm))
    story.append(Paragraph(f"Generated {datetime.now():%Y-%m-%d %H:%M} by PaintScope PC {__version__}.", small))
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return path
