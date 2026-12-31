# Offline helper tests. Operator integration runs in live_check and regression_142.
import os
import sys
import json
import tempfile
import shutil
import types
import math
import traceback

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append((name, detail))
    print(("  OK " if cond else "FAIL ") + name + ((" -- " + detail) if detail and not cond else ""))


TAU = math.tau

# ---------------------------------------------------------------- mocks
class FakeVec:
    def __init__(self, xyz=(0.0, 0.0, 0.0)):
        if hasattr(xyz, "xyz"):
            xyz = xyz.xyz
        self.xyz = tuple(float(v) for v in xyz)

    @property
    def x(self):
        return self.xyz[0]

    @property
    def y(self):
        return self.xyz[1]

    @property
    def z(self):
        return self.xyz[2]

    def __iter__(self):
        return iter(self.xyz)

    def __len__(self):
        return 3

    def __getitem__(self, i):
        return self.xyz[i]

    def __add__(self, o):
        return FakeVec([a + b for a, b in zip(self.xyz, FakeVec(o).xyz)])

    __radd__ = __add__

    def __iadd__(self, o):
        self.xyz = tuple(a + b for a, b in zip(self.xyz, FakeVec(o).xyz))
        return self

    def __sub__(self, o):
        return FakeVec([a - b for a, b in zip(self.xyz, FakeVec(o).xyz)])

    def __neg__(self):
        return FakeVec([-a for a in self.xyz])

    def copy(self):
        return FakeVec(self.xyz)

    def __mul__(self, s):
        return FakeVec([a * s for a in self.xyz])

    __rmul__ = __mul__

    def __truediv__(self, s):
        return FakeVec([a / s for a in self.xyz])

    def __itruediv__(self, s):
        self.xyz = tuple(a / s for a in self.xyz)
        return self

    def __repr__(self):
        return f"FakeVec{self.xyz}"


class FakeMatrix:
    """Translation-only 4x4: matrix @ vec == vec + translation."""

    def __init__(self, translation=(0.0, 0.0, 0.0)):
        self.t = FakeVec(translation)

    def __matmul__(self, vec):
        return FakeVec([a + b for a, b in zip(FakeVec(vec).xyz, self.t.xyz)])

    def copy(self):
        return FakeMatrix(self.t.xyz)


    def inverted(self):
        return FakeMatrix([-v for v in self.t.xyz])

    @staticmethod
    def Translation(vec):
        return FakeMatrix(vec)

    def __eq__(self, other):
        return isinstance(other, FakeMatrix) and self.t.xyz == other.t.xyz


class FakeFCurve:
    def __init__(self, data_path, index):
        self.data_path = data_path
        self.index = index
        self.keyframe_points = []

    def update(self):
        pass


class FakeFCurves(list):
    def _get_or_create(self, data_path, index):
        for fc in self:
            if fc.data_path == data_path and fc.index == index:
                return fc
        fc = FakeFCurve(data_path, index)
        self.append(fc)
        return fc

    def find(self, data_path, index=0):
        for fc in self:
            if fc.data_path == data_path and fc.index == index:
                return fc
        return None


class FakeConstraints(list):
    def new(self, ctype):
        con = types.SimpleNamespace(type=ctype,
                                    name={"TRACK_TO": "Track To"}.get(ctype, ctype),
                                    target=None,
                                    track_axis='TRACK_NEXT',
                                    up_axis='UP_Y',
                                    influence=1.0)
        self.append(con)
        return con

    def remove(self, con):
        list.remove(self, con)


class FakeObj:
    """Object with dict-style ID props (ob["key"]) like real Blender."""

    def __init__(self, otype, data=None, name="Object"):
        self.type = otype
        self.data = data
        self.name = name
        self._props = {}
        self._colls = []
        self.location = FakeVec()
        self.rotation_euler = [0.0, 0.0, 0.0]
        self.matrix_world = FakeMatrix()
        self.bound_box = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
                          (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
        self.dimensions = FakeVec((2.0, 2.0, 2.0))
        self._parent = None
        self.children = []
        self.matrix_parent_inverse = FakeMatrix()
        self.constraints = FakeConstraints()
        self.empty_display_type = 'PLAIN_AXES'
        self._anim = None

    @property
    def parent(self):
        return self._parent

    @parent.setter
    def parent(self, val):
        if self._parent is not None and self in self._parent.children:
            self._parent.children.remove(self)
        self._parent = val
        if val is not None and self not in val.children:
            val.children.append(self)

    def get(self, key, default=None):
        return self._props.get(key, default)

    def __contains__(self, key):
        return key in self._props

    def __getitem__(self, key):
        return self._props[key]

    def __setitem__(self, key, value):
        self._props[key] = value

    def __delitem__(self, key):
        del self._props[key]

    @property
    def animation_data(self):
        return self._anim

    def keyframe_insert(self, data_path, frame=0, index=-1):
        if self._anim is None:
            self._anim = types.SimpleNamespace(action=None)
            self._anim.action = types.SimpleNamespace(fcurves=FakeFCurves())
        fcurves = self._anim.action.fcurves
        for i in range(3):
            fc = fcurves._get_or_create(data_path, i)
            fc.keyframe_points.append(types.SimpleNamespace(
                co=(float(frame), self.rotation_euler[i]),
                interpolation='BEZIER'))


class FakeCamData:
    _obj_type = 'CAMERA'

    def __init__(self, name="Camera"):
        self.name = name
        self.lens = 50.0
        self.clip_start = 0.1
        self.clip_end = 100.0
        self.dof = types.SimpleNamespace(use_dof=False)


class FakeColl:
    """Collection stand-in: objects + nested children for scope walks."""

    def __init__(self, name):
        self.name = name
        self.objects = FakeObjCollection()
        self.children = []


class FakeObjCollection:
    def __init__(self):
        self._items = {}

    def link(self, obj):
        self._items[obj.name] = obj
        obj._colls.append(self)

    def unlink(self, obj):
        self._items.pop(obj.name, None)

    def get(self, name):
        return self._items.get(name)

    def __iter__(self):
        return iter(list(self._items.values()))

    def __len__(self):
        return len(self._items)

    def __contains__(self, key):
        if isinstance(key, str):
            return key in self._items
        return any(ob is key for ob in self._items.values())


class FakeSceneCollection:
    def __init__(self):
        self.objects = FakeObjCollection()


class FakeScene:
    def __init__(self):
        self.collection = FakeSceneCollection()
        self.frame_start = 1
        self.frame_end = 250
        self.frame_set_calls = []
        self.camera = None
        self.cursor = types.SimpleNamespace(location=FakeVec())
        self.render = types.SimpleNamespace(
            filepath="/tmp/render/", fps=24, engine='CYCLES',
            resolution_x=1920, resolution_y=1080, resolution_percentage=100,
            image_settings=types.SimpleNamespace(file_format='PNG'),
            ffmpeg=types.SimpleNamespace(format='MPEG4', codec='H264',
                                         audio_codec='NONE'))

    @property
    def objects(self):
        return self.collection.objects

    def frame_set(self, frame):
        self.frame_set_calls.append(frame)


class FakeObjectsDB:
    def __init__(self):
        self._db = {}

    def new(self, name, object_data=None):
        otype = getattr(object_data, "_obj_type", None) or 'EMPTY'
        ob = FakeObj(otype, data=object_data, name=name)
        self._db[name] = ob
        return ob

    def get(self, name, default=None):
        return self._db.get(name, default)

    def remove(self, ob, do_unlink=False):
        # do_unlink kwarg is the classic mock trap — must be accepted
        self._db.pop(ob.name, None)
        for coll in list(ob._colls):
            coll.unlink(ob)

    def __len__(self):
        return len(self._db)

    def __iter__(self):
        return iter(list(self._db.values()))


db = FakeObjectsDB()

bpy = types.ModuleType("bpy")
bpy.__path__ = []  # package-style so "from bpy.props import ..." resolves
bpy.types = types.ModuleType("bpy.types")
# PropertyGroup supports self["key"] ID props on the instance
bpy.types.PropertyGroup = type("PropertyGroup", (), {
    "get": lambda self, k, d=None: getattr(self, "_idprops", {}).get(k, d),
    "__getitem__": lambda self, k: getattr(self, "_idprops", {})[k],
    "__setitem__": lambda self, k, v: (getattr(self, "_idprops", None) or self.__dict__.setdefault("_idprops", {})).__setitem__(k, v),
})
bpy.types.Panel = type("Panel", (), {})
bpy.types.Operator = type("Operator", (), {})
bpy.types.Scene = type("Scene", (), {})
bpy.types.Object = type("Object", (), {})
bpy.types.Collection = type("Collection", (), {})
bpy.types.AddonPreferences = type("AddonPreferences", (), {})

# prop factories return the declared default -> class attrs behave like real props
PROP_KW = {}


def _prop_factory():
    def f(**kw):
        PROP_KW[kw.get("name", "__anon_%d" % len(PROP_KW))] = kw
        return kw.get("default")
    return f


bpy.props = types.ModuleType("bpy.props")
bpy.props.StringProperty = _prop_factory()
bpy.props.IntProperty = _prop_factory()
bpy.props.BoolProperty = _prop_factory()
bpy.props.FloatProperty = _prop_factory()
bpy.props.EnumProperty = _prop_factory()

_registered = []
bpy.utils = types.ModuleType("bpy.utils")
bpy.utils.register_class = lambda cls: _registered.append(cls.__name__)
bpy.utils.unregister_class = lambda cls: _registered.remove(cls.__name__)

_pointers = []


def _pointer(**kw):
    PROP_KW[kw.get("name", "__pointer_%d" % len(_pointers))] = kw
    _pointers.append(kw.get("type"))
    return None


bpy.props.PointerProperty = _pointer
bpy.props.CollectionProperty = _pointer
bpy.props.FloatVectorProperty = _prop_factory()

bpy.app = types.ModuleType("bpy.app")
mathutils = types.ModuleType("mathutils")
mathutils.Vector = FakeVec
mathutils.Matrix = FakeMatrix

render_calls = []
bpy.ops = types.SimpleNamespace(
    render=types.SimpleNamespace(
        render=lambda *a, **kw: render_calls.append((a, kw)) or {'FINISHED'}))

_scene = FakeScene()
bpy.data = types.SimpleNamespace(objects=db,
                                 cameras=types.SimpleNamespace(new=FakeCamData),
                                 collections=types.SimpleNamespace(new=FakeColl))
bpy.context = types.SimpleNamespace(scene=_scene, active_object=None)

for mod in (bpy, bpy.types, bpy.props, bpy.utils, bpy.app, mathutils):
    sys.modules[mod.__name__] = mod

# ---------------------------------------------------------------- exec module
path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "..", "extension", "__init__.py")
src = open(path, encoding="utf-8").read()
ns = {"__name__": "karuselka_test", "__file__": path, "__package__": "karuselka_test"}
try:
    exec(compile(src, path, "exec"), ns)
    check("module exec without NameError", True)
except Exception:
    check("module exec without NameError", False, traceback.format_exc())
    sys.exit(1)

KR_SceneSettings = ns["KR_SceneSettings"]

# py3.14 (PEP 649): annotation expressions are lazy. Force evaluation and
# mirror what Blender's prop metaclass does on 3.11 — store the values as
# class attributes, so instances get the declared defaults.
_anns = KR_SceneSettings.__annotations__
for _name, _val in _anns.items():
    setattr(KR_SceneSettings, _name, _val)

# ---------------------------------------------------------------- register
try:
    ns["register"]()
    check("register() runs", True)
except Exception:
    check("register() runs", False, traceback.format_exc())
    sys.exit(1)

check("all classes registered", len(_registered) == len(ns["classes"]),
      f"{_registered} vs {len(ns['classes'])} classes")
check("Scene.karuselka pointer added", KR_SceneSettings in _pointers)
check("idname create_rig", ns["KR_OT_create_rig"].bl_idname == "karuselka.create_rig")
check("idname remove_rig", ns["KR_OT_remove_rig"].bl_idname == "karuselka.remove_rig")
check("idname render_turntable",
      ns["KR_OT_render_turntable"].bl_idname == "karuselka.render_turntable")
check("panel category KARUSELKA", ns["KR_PT_main_panel"].bl_category == "KARUSELKA")
_anns = KR_SceneSettings.__annotations__
check("direction default CW", _anns["direction"] == "CW")
check("direction has CW+CCW items",
      [i[0] for i in PROP_KW["Dir"]["items"]] == ["CW", "CCW"],
      str(PROP_KW.get("Dir"))[:200])
check("frames default 120", PROP_KW["Frames"]["default"] == 120)
check("output default //turntable/", PROP_KW["Output"]["default"] == "//turntable/")
check("camera poll filters CAMERA type",
      PROP_KW["Camera"].get("poll") is ns["_poll_camera"]
      and ns["_poll_camera"](None, FakeObj('CAMERA'))
      and not ns["_poll_camera"](None, types.SimpleNamespace(type='MESH')))
check("mode default CAMERA_ORBIT", _anns["mode"] == "CAMERA_ORBIT")
check("mode items Camera/Object",
      [i[0] for i in PROP_KW["Mode"]["items"]] == ["CAMERA_ORBIT", "OBJECT_SPIN"])
check("margin default 2.5", KR_SceneSettings.margin == 2.5)
check("lens default 50", KR_SceneSettings.lens == 50.0)
check("use_dof default off", KR_SceneSettings.use_dof is False)
check("keep_settings default off", KR_SceneSettings.keep_settings is False)
check("camera settings have live update",
      all(PROP_KW[n].get("update") is ns["_apply_camera_settings"]
          for n in ("Lens", "DoF", "Clip Start", "Clip End")))
check("timing props retime the rig live",
      all(PROP_KW[n].get("update") is ns["_update_rig_timing"]
          for n in ("Frames", "Rounds", "Dir")))
check("placement props move the camera live",
      all(PROP_KW[n].get("update") is ns["_update_rig_placement"]
          for n in ("Radius", "Margin", "Height")))
check("center prop retargets the rig live",
      PROP_KW["Center"].get("update") is ns["_update_rig_center"]
      and [i[0] for i in PROP_KW["Center"]["items"]] == ["BOUNDS", "CURSOR"])

# ---------------------------------------------------------------- scene glue
def fresh_props(target=None):
    props = KR_SceneSettings()
    _scene.karuselka = props
    if target is not None:
        props.target = target
    bpy.context.active_object = None
    return props


def make_target(name="Target", translation=(0.0, 0.0, 0.0)):
    ob = FakeObj('MESH', name=name)
    ob.matrix_world = FakeMatrix(translation)
    db._db[name] = ob
    _scene.collection.objects.link(ob)
    return ob


def reset():
    db._db.clear()
    _scene.collection.objects._items.clear()
    _scene.frame_start = 1
    _scene.frame_end = 250
    _scene.render.filepath = "/tmp/render/"
    render_calls.clear()
    bpy.context.active_object = None


def z_fcurve(ob):
    return ob.animation_data.action.fcurves.find("rotation_euler", index=2)


# ---------------------------------------------------------------- pure helpers
check("end frame 120x1.0 -> 120", ns["turn_end_frame"](120, 1.0) == 120)
check("end frame 120x1.5 -> 180", ns["turn_end_frame"](120, 1.5) == 180)
check("end frame tiny rounds -> min 2", ns["turn_end_frame"](2, 0.1) == 2)
check("angle CCW positive", ns["turn_end_angle"](1.0, 'CCW') == TAU)
check("angle CW negative", ns["turn_end_angle"](1.0, 'CW') == -TAU)
check("angle CW 2.5 rounds", ns["turn_end_angle"](2.5, 'CW') == -2.5 * TAU)

cube = FakeObj('MESH')
center, dims = ns["combined_bounds"]([cube])
check("bounds center at origin",
      (center.x, center.y, center.z) == (0.0, 0.0, 0.0), str(center))
check("bounds dims of 2m cube", tuple(dims.xyz) == (2.0, 2.0, 2.0), str(dims))
cube.matrix_world = FakeMatrix((5.0, 0.0, 2.0))
center = ns["combined_bounds"]([cube])[0]
check("bounds center follows matrix", (center.x, center.y, center.z) == (5.0, 0.0, 2.0),
      str(center))
other = FakeObj('MESH')
other.matrix_world = FakeMatrix((7.0, 0.0, 2.0))
center, dims = ns["combined_bounds"]([cube, other])
check("bounds combines objects",
      (center.x, center.y, center.z) == (6.0, 0.0, 2.0)
      and tuple(dims.xyz) == (4.0, 2.0, 2.0), (str(center), str(dims)))

check("auto radius 2m cube x1.5 -> 3.0", ns["auto_radius"](FakeVec((2.0, 2.0, 2.0)), 1.5) == 3.0)
check("auto radius default margin 2.5 -> 5.0", ns["auto_radius"](FakeVec((2.0, 2.0, 2.0)), 2.5) == 5.0)
check("auto radius max dim x2.5", ns["auto_radius"](FakeVec((1.0, 4.0, 2.0)), 2.5) == 10.0)
check("auto radius zero dims fallback", ns["auto_radius"](FakeVec((0.0, 0.0, 0.0)), 2.5) == ns["DEFAULT_RADIUS"])

# ------------------------------------------------- media API (Blender 5.2+)
# 5.2 moved video into image_settings.media_type; file_format='FFMPEG'
# raises there.
ns["_apply_output_format"](_scene, "MP4")
check("old video API", _scene.render.image_settings.file_format == "FFMPEG")
new_imf = types.SimpleNamespace(media_type='IMAGE', file_format='PNG')
new_scene = types.SimpleNamespace(
    render=types.SimpleNamespace(
        image_settings=new_imf,
        ffmpeg=types.SimpleNamespace(format='MPEG4', codec='H264',
                                     audio_codec='NONE')))
ns["_apply_output_format"](new_scene, 'MP4')
check("media api 5.2: mp4", new_imf.media_type == 'VIDEO'
      and new_imf.file_format == 'PNG'
      and new_scene.render.ffmpeg.format == 'MPEG4'
      and new_scene.render.ffmpeg.codec == 'H264',
      (new_imf.media_type, new_scene.render.ffmpeg.format))
ns["_apply_output_format"](new_scene, 'WEBM')
check("media api 5.2: webm", new_imf.media_type == 'VIDEO'
      and new_scene.render.ffmpeg.format == 'WEBM'
      and new_scene.render.ffmpeg.codec == 'WEBM',
      (new_imf.media_type, new_scene.render.ffmpeg.format))
ns["_apply_output_format"](new_scene, 'PNG')
check("media api 5.2: png back", new_imf.media_type == 'IMAGE'
      and new_imf.file_format == 'PNG',
      (new_imf.media_type, new_imf.file_format))

# ---------------------------------------------------------------- slotted actions
# Blender 4.4+ slotted actions: no Action.fcurves, walk layers/strips/channelbags
legacy_action = types.SimpleNamespace(fcurves=FakeFCurves())
check("action fcurves: legacy branch",
      ns["_action_fcurves"](legacy_action) is legacy_action.fcurves)
bag = types.SimpleNamespace(slot_handle=2, fcurves=FakeFCurves())
slotted = types.SimpleNamespace(layers=[types.SimpleNamespace(strips=[
    types.SimpleNamespace(channelbags=[types.SimpleNamespace(slot_handle=1), bag])])])
check("action fcurves: slotted branch", ns["_action_fcurves"](slotted, types.SimpleNamespace(handle=2)) is bag.fcurves)
check("action fcurves: empty slotted -> None",
      ns["_action_fcurves"](types.SimpleNamespace(layers=[])) is None)

# ---------------------------------------------------------------- unregister
try:
    ns["unregister"]()
    check("unregister runs, classes removed", len(_registered) == 0,
          str(_registered))
except Exception:
    check("unregister runs, classes removed", False, traceback.format_exc())

# ---------------------------------------------------------------- summary
print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
if FAIL:
    print("FAILED:")
    for name, detail in FAIL:
        print(" -", name, ("-- " + detail) if detail else "")
    sys.exit(1)
