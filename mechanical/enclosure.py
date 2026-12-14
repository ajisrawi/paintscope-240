"""PaintScope handheld enclosure - parametric Blender model.

Run headless:
  "C:\\Program Files\\Blender Foundation\\Blender 5.2\\blender.exe" -b -P mechanical/enclosure.py -- mechanical/out

Units: 1 Blender unit = 1 mm. Coordinates: X = scan direction (board x), Y = left(+)/right(-), Z = up, Z = 0 is the
panel surface (datum defined by the four wheels). Board coordinates (OpenPCB, y down) map to X = bx - 55, Y = 30 - by.

Produces: paintscope_enclosure.blend, STL files for printing / moulding, PNG renders."""
import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector

OUT = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else os.path.join(os.path.dirname(__file__), "out")
os.makedirs(OUT, exist_ok=True)

# ----------------------------------------------------------------------------------------------- parameters
BOARD_W, BOARD_H, BOARD_T = 110.0, 60.0, 1.6
OUT_X, OUT_Y = 124.0, 74.0          # outer footprint
WALL = 2.2
Z_BOTTOM = 2.0                      # underside of the base above the panel (ground clearance)
Z_SPLIT = 24.0                      # base / top-cover parting line
Z_PCB = 31.0                        # PCB underside
Z_TOP = 62.0                        # top of the cover
WHEEL_D, WHEEL_W = 14.0, 6.0
RADAR_B = (60.0, 18.0)              # TRA_240_097 position on the board (bottom side)
AXLE_DX = 32.0                      # half wheel base around the antenna (3-point datum)
WHEEL_Y = 29.0
LENS_D, LENS_T = 22.0, 6.0
WINDOW_D, WINDOW_T = 26.0, 0.5      # PTFE window (reference echo)
MOUNT_B = [(3.2, 30), (106.8, 30), (3.2, 57), (106.8, 57)]


def B(bx, by):
    return (bx - BOARD_W / 2, BOARD_H / 2 - by)


RX, RY = B(*RADAR_B)
AXLES = [RX - AXLE_DX, RX + AXLE_DX]


# ----------------------------------------------------------------------------------------------- helpers
def clear():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.unit_settings.system = "METRIC"
    s.unit_settings.scale_length = 0.001
    s.unit_settings.length_unit = "MILLIMETERS"


def coll(name):
    c = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(c)
    return c


def link(obj, c):
    for uc in obj.users_collection:
        uc.objects.unlink(obj)
    c.objects.link(obj)
    return obj


def box(name, sx, sy, sz, loc, bevel=0.0, segs=6):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o = bpy.context.active_object
    o.name = name
    o.scale = (sx, sy, sz)
    bpy.ops.object.transform_apply(scale=True)
    if bevel > 0:
        m = o.modifiers.new("bevel", "BEVEL")
        m.width = bevel
        m.segments = segs
        m.limit_method = "NONE"
        apply_mods(o)
    return o


def cyl(name, r, h, loc, axis="Z", verts=64):
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=h, vertices=verts, location=loc)
    o = bpy.context.active_object
    o.name = name
    if axis == "X":
        o.rotation_euler = (0, math.pi / 2, 0)
    elif axis == "Y":
        o.rotation_euler = (math.pi / 2, 0, 0)
    bpy.ops.object.transform_apply(rotation=True)
    return o


def apply_mods(o):
    bpy.context.view_layer.objects.active = o
    for m in list(o.modifiers):
        bpy.ops.object.modifier_apply(modifier=m.name)


def boolean(target, tool, op="DIFFERENCE", keep=False):
    m = target.modifiers.new("bool", "BOOLEAN")
    m.operation = op
    m.object = tool
    m.solver = "EXACT"
    apply_mods(target)
    if not keep:
        bpy.data.objects.remove(tool, do_unlink=True)
    return target


def material(name, rgb, rough=0.5, metal=0.0, alpha=1.0, transmission=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    p = m.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value = (*rgb, 1)
    p.inputs["Roughness"].default_value = rough
    p.inputs["Metallic"].default_value = metal
    if transmission:
        p.inputs["Transmission Weight"].default_value = transmission
    if alpha < 1:
        p.inputs["Alpha"].default_value = alpha
    return m


def setmat(o, m):
    o.data.materials.clear()
    o.data.materials.append(m)
    return o


def smooth(o, angle=35):
    for poly in o.data.polygons:
        poly.use_smooth = True
    try:
        o.data.set_sharp_from_angle(angle=math.radians(angle))
    except AttributeError:
        pass


# ----------------------------------------------------------------------------------------------- model
clear()
M_SHELL = material("shell_graphite", (0.06, 0.065, 0.075), 0.45)
M_TOP = material("cover_light", (0.82, 0.83, 0.85), 0.35)
M_GRIP = material("grip_rubber", (0.02, 0.02, 0.025), 0.9)
M_ACCENT = material("accent_orange", (0.95, 0.38, 0.05), 0.4)
M_PCB = material("pcb_green", (0.02, 0.25, 0.1), 0.5)
M_PTFE = material("ptfe_white", (0.93, 0.93, 0.9), 0.6)
M_HDPE = material("hdpe_lens", (0.85, 0.87, 0.9), 0.15, transmission=0.6)
M_RUBBER = material("tyre", (0.03, 0.03, 0.03), 0.85)
M_ALU = material("aluminium", (0.8, 0.8, 0.82), 0.3, metal=1.0)
M_GLASS = material("oled_glass", (0.01, 0.01, 0.02), 0.05)
M_CELL = material("cell_wrap", (0.1, 0.35, 0.75), 0.4)

C_PRINT = coll("print_parts")
C_INT = coll("internals")

# --- base (bottom shell): floor + walls up to the parting line
base = box("base_shell", OUT_X, OUT_Y, Z_SPLIT - Z_BOTTOM + 8, (0, 0, (Z_BOTTOM + Z_SPLIT + 8) / 2), bevel=6)
cut_top = box("cut", OUT_X + 10, OUT_Y + 10, 20, (0, 0, Z_SPLIT + 10))
boolean(base, cut_top)
inner = box("inner", OUT_X - 2 * WALL, OUT_Y - 2 * WALL, Z_SPLIT, (0, 0, Z_BOTTOM + WALL + Z_SPLIT / 2), bevel=4)
boolean(base, inner)
# radar aperture (with a step for the PTFE window) and lens tube
boolean(base, cyl("ap", WINDOW_D / 2 - 1.5, 20, (RX, RY, Z_BOTTOM)))
boolean(base, cyl("ap2", WINDOW_D / 2 + 0.2, 1.0, (RX, RY, Z_BOTTOM + WALL - 0.4)))
tube = cyl("lens_tube", LENS_D / 2 + 2.2, Z_PCB - 6 - (Z_BOTTOM + WALL), (RX, RY, (Z_PCB - 6 + Z_BOTTOM + WALL) / 2))
boolean(tube, cyl("tube_in", LENS_D / 2 + 0.15, 60, (RX, RY, 20)))
boolean(base, tube, "UNION")
# wheel wells + axle bearings
for ax in AXLES:
    for sy in (1, -1):
        boolean(base, box("well", WHEEL_D + 2.5, WHEEL_W + 2, 30, (ax, sy * WHEEL_Y, Z_BOTTOM + 4), bevel=1))
    for sy in (1, -1):
        brg = box("bearing", 8, 4, WHEEL_D / 2 + 4, (ax, sy * (WHEEL_Y - WHEEL_W / 2 - 3.2), Z_BOTTOM + WALL + 4))
        boolean(brg, cyl("bore", 1.55, 10, (ax, sy * (WHEEL_Y - WHEEL_W / 2 - 3.2), WHEEL_D / 2), "Y"))
        boolean(base, brg, "UNION")
# PCB standoffs (M2.5 heat-set inserts)
for bx, by in MOUNT_B:
    x, y = B(bx, by)
    st = cyl("standoff", 3.2, Z_PCB - (Z_BOTTOM + WALL) + 0.01, (x, y, (Z_PCB + Z_BOTTOM + WALL) / 2))
    boolean(st, cyl("insert", 1.8, 8, (x, y, Z_PCB - 3)))
    boolean(base, st, "UNION")
# cover screw bosses (M2.5 from below) in the corners
SCREWS = [(sx * (OUT_X / 2 - 7), sy * (OUT_Y / 2 - 7)) for sx in (1, -1) for sy in (1, -1)]
for x, y in SCREWS:
    bs = cyl("boss", 3.4, Z_SPLIT - Z_BOTTOM, (x, y, (Z_SPLIT + Z_BOTTOM) / 2))
    boolean(base, bs, "UNION")
    boolean(base, cyl("screw", 1.4, 80, (x, y, Z_SPLIT)))
    boolean(base, cyl("head", 2.6, 3.0, (x, y, Z_BOTTOM + 1.0)))
# glide skids (PTFE tape pads) recesses on the underside
for sx in (1, -1):
    boolean(base, box("skid", 30, 8, 0.8, (RX + sx * 0.0 - 0 + (sx * 0), sx * 12 - 0, Z_BOTTOM + 0.2)))
smooth(base)
setmat(base, M_SHELL)
link(base, C_PRINT)

# --- top cover: domed shell above the parting line
top = box("top_cover", OUT_X, OUT_Y, (Z_TOP - Z_SPLIT) * 2, (0, 0, Z_SPLIT), bevel=16, segs=10)
boolean(top, box("cut", OUT_X + 10, OUT_Y + 10, 60, (0, 0, Z_SPLIT - 30)))
boolean(top, box("in", OUT_X - 2 * WALL, OUT_Y - 2 * WALL, (Z_TOP - Z_SPLIT - WALL) * 2, (0, 0, Z_SPLIT), bevel=13, segs=8))
# lip that sits inside the base walls
lip = box("lip", OUT_X - 2 * WALL - 0.4, OUT_Y - 2 * WALL - 0.4, 4, (0, 0, Z_SPLIT - 1.5), bevel=4)
boolean(lip, box("lipin", OUT_X - 4 * WALL - 0.4, OUT_Y - 4 * WALL - 0.4, 10, (0, 0, Z_SPLIT), bevel=3))
boolean(top, lip, "UNION")
# OLED window (module on J3 header, board x 88, y 33 -> display centred a little ahead)
OLED_X, OLED_Y = B(88.0, 22.0)
boolean(top, box("oled_win", 26, 15, 40, (OLED_X, OLED_Y, Z_TOP)), "DIFFERENCE")
# buttons: SCAN (SW2) and MODE (SW3) plungers through the cover, front right
BTN = {"SCAN": B(105, 22), "MODE": B(105, 10)}
for nm, (x, y) in BTN.items():
    boolean(top, cyl(f"btn_{nm}", 4.4 if nm == "SCAN" else 3.4, 60, (x, y, Z_TOP)))
# light pipes for D3 (status) and D4 (charge)
for bx, by in [(101, 28), (101, 3)]:
    x, y = B(bx, by)
    boolean(top, cyl("lp", 1.6, 60, (x, y, Z_TOP)))
# rear: USB-C (J1 at board x 4.2, y 46) opening in the base wall - it is below the split? (PCB at Z 31 -> in cover)
ux, uy = B(0.0, 46.0)
usb = box("usb", 14, 10.5, 4.5, (-OUT_X / 2 + 1, uy, Z_PCB + BOARD_T + 1.6), bevel=1.5)
boolean(top, usb)
# left side: power slide switch SW1 (board x 37, y 0 edge)
sx_, sy_ = B(37.0, 0.0)
boolean(top, box("pwr", 9, 10, 4, (sx_, OUT_Y / 2, Z_PCB + BOARD_T + 1.0), bevel=1))
smooth(top, 40)
setmat(top, M_TOP)
link(top, C_PRINT)

# grip inserts (TPU) on both flanks
for s in (1, -1):
    g = box(f"grip_{'L' if s > 0 else 'R'}", 50, 3, 18, (18, s * (OUT_Y / 2 + 0.2), Z_SPLIT + 12), bevel=1.4)
    boolean(g, box("cl", 60, 3, 30, (18, s * (OUT_Y / 2 - 2.3), Z_SPLIT + 12)))
    smooth(g)
    setmat(g, M_GRIP)
    link(g, C_PRINT)

# button caps
for nm, (x, y) in BTN.items():
    r = 4.0 if nm == "SCAN" else 3.0
    cap = cyl(f"cap_{nm}", r, Z_TOP - (Z_PCB + BOARD_T + 3.5) + 1.5, (x, y, (Z_TOP + 1.5 + Z_PCB + BOARD_T + 3.5) / 2), verts=48)
    m = cap.modifiers.new("bevel", "BEVEL")
    m.width, m.segments = 1.0, 4
    apply_mods(cap)
    smooth(cap)
    setmat(cap, M_ACCENT if nm == "SCAN" else M_SHELL)
    link(cap, C_PRINT)

# PTFE window and HDPE lens
win = cyl("ptfe_window", WINDOW_D / 2, WINDOW_T, (RX, RY, Z_BOTTOM + WALL - 0.4))
setmat(win, M_PTFE)
link(win, C_PRINT)
bpy.ops.mesh.primitive_uv_sphere_add(radius=24, segments=96, ring_count=48, location=(RX, RY, Z_PCB - 6 - LENS_T - 24 + LENS_T))
lens = bpy.context.active_object
lens.name = "hdpe_lens"
boolean(lens, cyl("cut", 30, 60, (RX, RY, Z_PCB - 6 - LENS_T - 30)))         # keep the cap above the flat face
boolean(lens, cyl("keep", LENS_D / 2, 60, (RX, RY, 0)), "INTERSECT")
smooth(lens, 80)
setmat(lens, M_HDPE)
link(lens, C_PRINT)

# wheels with tyres and axles. The front axle is one shaft; the rear (encoder) axle is split into two stubs so the
# right stub ends inside the base, where its diametral magnet faces the AS5048B encoder board.
ENC_MAG_Y = -15.0
for i, ax in enumerate(AXLES):
    if i == 0:
        for sy in (1, -1):
            y_out, y_in = sy * (WHEEL_Y + WHEEL_W / 2 + 1), sy * abs(ENC_MAG_Y + 1.25)
            a = cyl(f"axle_{i}_{'L' if sy > 0 else 'R'}", 1.5, abs(y_out - y_in), (ax, (y_out + y_in) / 2, WHEEL_D / 2), "Y", 24)
            setmat(a, M_ALU)
            link(a, C_INT)
    else:
        a = cyl(f"axle_{i}", 1.5, 2 * WHEEL_Y + WHEEL_W + 2, (ax, 0, WHEEL_D / 2), "Y", 24)
        setmat(a, M_ALU)
        link(a, C_INT)
    for sy in (1, -1):
        w = cyl(f"wheel_{i}_{'L' if sy > 0 else 'R'}", WHEEL_D / 2, WHEEL_W, (ax, sy * WHEEL_Y, WHEEL_D / 2), "Y", 64)
        m = w.modifiers.new("bevel", "BEVEL")
        m.width, m.segments = 1.2, 4
        apply_mods(w)
        smooth(w)
        setmat(w, M_RUBBER)
        link(w, C_PRINT)
# encoder magnet (6x2.5 mm diametral) on the inner end of the right rear stub, encoder board 1.5 mm in front of it
mag = cyl("encoder_magnet", 3, 2.5, (AXLES[0], ENC_MAG_Y, WHEEL_D / 2), "Y", 32)
setmat(mag, M_ALU)
link(mag, C_INT)
eb = box("encoder_board", 16, 1.0, 14, (AXLES[0], ENC_MAG_Y + 1.25 + 1.5 + 0.5, WHEEL_D / 2 + 2))
setmat(eb, M_PCB)
link(eb, C_INT)
# encoder board bracket printed into the base
brk = box("enc_bracket", 18, 2.0, WHEEL_D / 2 + 9 - (Z_BOTTOM + WALL), (AXLES[0], ENC_MAG_Y + 1.25 + 1.5 + 2.0,
          (WHEEL_D / 2 + 9 + Z_BOTTOM + WALL) / 2))
boolean(brk, box("win", 10, 4, 8, (AXLES[0], ENC_MAG_Y + 4, WHEEL_D / 2 + 2)))
boolean(base, brk, "UNION")
# inner bearing for each rear stub
for sy in (1, -1):
    brg = box("bearing_in", 8, 3, WHEEL_D / 2 + 4, (AXLES[0], sy * (abs(ENC_MAG_Y) + 4.5), Z_BOTTOM + WALL + 4))
    boolean(brg, cyl("bore", 1.55, 10, (AXLES[0], sy * (abs(ENC_MAG_Y) + 4.5), WHEEL_D / 2), "Y"))
    boolean(base, brg, "UNION")

# internals: PCB, battery, OLED, radar chip
pcb = box("pcb_main", BOARD_W, BOARD_H, BOARD_T, (0, 0, Z_PCB + BOARD_T / 2), bevel=0.5, segs=2)
for bx, by in MOUNT_B:
    x, y = B(bx, by)
    boolean(pcb, cyl("h", 1.35, 5, (x, y, Z_PCB)))
setmat(pcb, M_PCB)
link(pcb, C_INT)
bx0, by0 = B(57.0, 48.0)
holder = box("battery_holder_1042", 86.9, 19.5, 11, (bx0, by0, Z_PCB + BOARD_T + 5.5), bevel=1)
boolean(holder, cyl("cav", 9.6, 70, (bx0, by0, Z_PCB + BOARD_T + 11), "X"))
setmat(holder, M_SHELL)
link(holder, C_INT)
cell = cyl("cell_18650", 9.25, 65, (bx0, by0, Z_PCB + BOARD_T + 10.5), "X", 48)
setmat(cell, M_CELL)
link(cell, C_INT)
oled = box("oled_module", 27, 27, 1.6, (OLED_X, OLED_Y - 3, Z_TOP - 9), bevel=0.3, segs=2)
setmat(oled, M_PCB)
link(oled, C_INT)
glass = box("oled_glass", 26, 14.5, 1.2, (OLED_X, OLED_Y, Z_TOP - 7.6))
setmat(glass, M_GLASS)
link(glass, C_INT)
chip = box("tra_240_097", 5, 5, 0.9, (RX, RY, Z_PCB - 0.45))
setmat(chip, M_SHELL)
link(chip, C_INT)
esp = box("esp32_s3_module", 25.5, 18, 3.1, (*B(14.5, 13.5), Z_PCB + BOARD_T + 1.55))
setmat(esp, M_ALU)
link(esp, C_INT)

# ----------------------------------------------------------------------------------------------- report sizes
def dims(o):
    bb = [o.matrix_world @ Vector(c) for c in o.bound_box]
    return [max(v[i] for v in bb) - min(v[i] for v in bb) for i in range(3)]


info = {o.name: [round(d, 1) for d in dims(o)] for o in C_PRINT.objects}
print("PRINT PARTS", info)
print("OVERALL", round(OUT_X, 1), round(OUT_Y, 1), round(Z_TOP, 1), "mm")

# ----------------------------------------------------------------------------------------------- export
for o in C_PRINT.objects:
    bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    bpy.ops.wm.stl_export(filepath=os.path.join(OUT, f"{o.name}.stl"), export_selected_objects=True, apply_modifiers=True,
                          global_scale=1.0)

# ----------------------------------------------------------------------------------------------- render
scene = bpy.context.scene
world = bpy.data.worlds.new("w")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (0.93, 0.94, 0.96, 1)
world.node_tree.nodes["Background"].inputs[1].default_value = 0.6
for nm, loc, energy, size in [("key", (160, -140, 220), 2.2e6, 120), ("fill", (-200, 120, 140), 9e5, 160),
                              ("rim", (0, 220, 60), 7e5, 80)]:
    ld = bpy.data.lights.new(nm, "AREA")
    ld.energy = energy
    ld.size = size
    lo = bpy.data.objects.new(nm, ld)
    lo.location = loc
    lo.rotation_euler = (Vector((0, 0, 0)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(lo)
# floor = car panel (metallic paint)
bpy.ops.mesh.primitive_plane_add(size=900, location=(0, 0, 0))
floor = bpy.context.active_object
setmat(floor, material("car_paint", (0.55, 0.05, 0.05), 0.25, metal=0.6))
cam_d = bpy.data.cameras.new("cam")
cam_d.lens = 70
cam = bpy.data.objects.new("cam", cam_d)
scene.collection.objects.link(cam)
scene.camera = cam
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 48
scene.cycles.use_denoising = True
scene.render.resolution_x, scene.render.resolution_y = 1400, 900
scene.render.film_transparent = False
scene.unit_settings.scale_length = 0.001
scene.view_settings.view_transform = "AgX" if "AgX" in [i.identifier for i in scene.view_settings.bl_rna.properties["view_transform"].enum_items] else "Filmic"


def look(loc, target=(0, 0, 25)):
    cam.location = loc
    cam.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()


def render(name):
    scene.render.filepath = os.path.join(OUT, name)
    bpy.ops.render.render(write_still=True)


cam_d.clip_start, cam_d.clip_end = 1, 5000
look((330, -360, 260))
render("render_assembled.png")

# exploded view: lift the cover and parts
moves = {"top_cover": 70, "cap_SCAN": 95, "cap_MODE": 95, "grip_L": 70, "grip_R": 70}
for o in list(C_PRINT.objects) + list(C_INT.objects):
    dz = moves.get(o.name, 0)
    if o.name in ("pcb_main", "battery_holder_1042", "cell_18650", "oled_module", "oled_glass", "esp32_s3_module", "tra_240_097"):
        dz = 35
    o.location.z += dz
floor.hide_render = False
look((360, -420, 330), (0, 0, 60))
render("render_exploded.png")
for o in list(C_PRINT.objects) + list(C_INT.objects):
    dz = moves.get(o.name, 0)
    if o.name in ("pcb_main", "battery_holder_1042", "cell_18650", "oled_module", "oled_glass", "esp32_s3_module", "tra_240_097"):
        dz = 35
    o.location.z -= dz

# underside: wheels, PTFE window, skids
floor.hide_render = True
look((150, -170, -230), (0, 0, 10))
render("render_bottom.png")
floor.hide_render = False

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "paintscope_enclosure.blend"))
print("DONE", OUT)
