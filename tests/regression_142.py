"""Factory-startup regression suite. Optionally pass -- path/to/package.zip."""
import importlib.util
import math
import sys
import tempfile
import zipfile
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

sys.dont_write_bytecode = True
src = Path(__file__).resolve().parents[1] / "extension" / "__init__.py"
spec = importlib.util.spec_from_file_location("karuselka", src)
k = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = k
if "--" in sys.argv:
    package = sys.argv[sys.argv.index("--") + 1]
    with zipfile.ZipFile(package) as archive:
        entry = next(n for n in archive.namelist() if n.endswith("__init__.py"))
        exec(compile(archive.read(entry), entry, "exec"), k.__dict__)
else:
    spec.loader.exec_module(k)
k.register()
s = bpy.context.scene
p = s.karuselka
p.use_elevation = False
p.start_angle = 0
t = bpy.context.active_object
c = s.camera
create = bpy.ops.karuselka.create_rig
remove = bpy.ops.karuselka.remove_rig
render = bpy.ops.karuselka.render_turntable
ok, cancel = {'FINISHED'}, {'CANCELLED'}
assert remove() == cancel and s.camera == c
p.camera = c
assert remove() == cancel and s.camera == c
c.data.lens = 85
c.parent = t
c.constraints.new('COPY_LOCATION').name = k.TRACK_NAME
s.frame_start, s.frame_end = 1001, 1200
s.frame_set(1060)
t.location.x = 9
initial = c.matrix_basis.copy()
assert create() == ok
assert p.target == t and p.rig_camera != c and p.rig_camera.data.lens == 85
assert p.pivot.location.x == 9
p.margin = 10
assert abs(p.rig_camera.location.x - 20) < .001
p.center = 'CURSOR'
p.center = 'BOUNDS'
assert p.pivot.location.x == 9
p.lens = 52
assert c.data.lens == 85
dup = p.rig_camera.copy()
s.collection.objects.link(dup)
other = bpy.data.scenes.new("Other")
other.collection.objects.link(dup)
assert remove() == ok
assert dup.name in other.objects and dup.name in s.objects
assert c.parent == t and c.matrix_basis == initial and c.constraints[k.TRACK_NAME].type == 'COPY_LOCATION'
assert (s.frame_start, s.frame_end, s.frame_current) == (1001, 1200, 1060)
p.lens = 89
assert c.data.lens == 85 and s.camera == c
bpy.data.objects.remove(dup, do_unlink=True)
bpy.data.scenes.remove(other)
c.parent = None
p.camera = None
p.mode = 'OBJECT_SPIN'
p.start_angle = -math.pi / 2
p.margin = 2.5
baseline = len(bpy.data.cameras), len(bpy.data.actions)
for _ in range(3):
    assert create() == ok
    assert abs(t.matrix_world.to_euler().z) < 1e-4
    assert p.rig_camera.location.y < 0
    s.frame_set(32)
pivot = p.pivot
p.target = p.rig_camera
assert create() == cancel and p.pivot == pivot and t.parent == pivot
p.target = t
p.mode = 'CAMERA_ORBIT'
assert render() == cancel
assert remove() == ok and t.parent is None and abs(t.rotation_euler.z) < 1e-5
assert baseline == (len(bpy.data.cameras), len(bpy.data.actions))
root = bpy.data.objects.new("Shared", None)
s.collection.objects.link(root)
t.parent = c.parent = root
p.mode = 'OBJECT_SPIN'
assert create() == cancel and root.parent is None
t.parent = c.parent = None
p.mode = 'CAMERA_ORBIT'
p.start_angle = 0
p.lens = 50
assert create() == ok
assert k._curve(p.pivot).keyframe_points[-1].co.x == 121
p.rounds = 0.5
assert k._curve(p.pivot).keyframe_points[-1].co.x == 60
p.rounds = 1
p.seamless = False
assert k._curve(p.pivot).keyframe_points[-1].co.x == 120
p.seamless = True
entry = bpy.context.preferences.addons.new()
entry.module = k.__package__
with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
    entry.preferences.presets_folder = folder
    p.height, p.lens = 3, 65
    p.user_preset_name = "Test"
    assert bpy.ops.karuselka.preset_save() == ok
    p.user_preset = str(Path(folder) / "Test.json")
    p.height, p.lens = 0, 30
    assert bpy.ops.karuselka.user_preset_apply() == ok
    assert p.height == 3 and p.lens == 65
    assert create() == ok and p.rig_camera.data.lens == 65
    Path(folder, "Second.json").write_text('{"preset":{"lens":"bad"}}')
    assert len(k.user_preset_enum_items(p, bpy.context)) == 2
    p.user_preset = str(Path(folder) / "Second.json")
    assert bpy.ops.karuselka.user_preset_apply() == cancel and p.lens == 65
bpy.context.preferences.addons.remove(entry)
for x, y, lens, scale, height in [(1920,1080,50,1,0), (2048,858,85,100,30),
                                  (1080,1920,35,0.001,0), (1080,1080,70,1,-2)]:
    s.render.resolution_x, s.render.resolution_y = x, y
    t.scale = (scale,) * 3
    p.lens, p.height = lens, height
    assert create() == ok
    cam = p.rig_camera
    for frame in range(1,121):
        s.frame_set(frame)
        for corner in t.bound_box:
            v = world_to_camera_view(s, cam, t.matrix_world @ Vector(corner))
            assert 0 < v.x < 1 and 0 < v.y < 1 and cam.data.clip_start < v.z < cam.data.clip_end, (frame, v)
assert remove() == ok
p.height = 0
p.frames = 4
t.scale = (1, 2, 1)
assert create() == ok
s.camera = c
s.frame_step = 2
s.render.engine = 'CYCLES'
s.cycles.samples = 1
s.cycles.use_denoising = False
s.render.resolution_x = s.render.resolution_y = 64
s.render.resolution_percentage = 100
s.render.image_settings.file_format = 'OPEN_EXR'
original = s.render.filepath
count = len(bpy.data.scenes)
with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
    p.output = folder
    for fmt in ('PNG', 'MP4', 'WEBM'):
        p.format = fmt
        assert render() == ok
        files = list(Path(folder).glob('*.' + fmt.lower()))
        assert len(files) == (4 if fmt == 'PNG' else 1) and all(f.stat().st_size for f in files)
        assert s.camera == c and s.frame_step == 2 and s.render.filepath == original
        assert len(bpy.data.scenes) == count and s.render.image_settings.file_format == 'OPEN_EXR'
assert remove() == ok
k.unregister()
k.register()
k.unregister()
print("REGRESSION PASS", bpy.app.version_string, "480 frames, 3840 corners, PNG MP4 WebM")
