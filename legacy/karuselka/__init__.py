bl_info = {
    "name": "KARUSELKA",
    "author": "Maksim Kovalev",
    "version": (1, 5, 5),
    "blender": (3, 6, 0),
    "location": "View3D > Sidebar (N) > KARUSELKA",
    "description": "Turntable rig: camera orbit or object spin, linear keyframes + animation render",
    "doc_url": "https://github.com/abyrvalg379/karuselka",
    "license": "GPL-3.0-or-later",
    "category": "Animation",
}

"""KARUSELKA — fast camera turntable rig for model showreels."""

# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Maksim Kovalev

import math
import time
import os
import re
import json
import getpass
import datetime

import uuid
import tempfile
import bpy
from mathutils import Matrix, Vector
from bpy.props import (
    IntProperty,
    FloatProperty,
    BoolProperty,
    EnumProperty,
    StringProperty,
    PointerProperty,
)
from bpy.types import AddonPreferences, Operator, Panel, PropertyGroup

PIVOT_NAME = "Karuselka Pivot"
SPIN_NAME = "KARUSELKA_Empty"
CAM_NAME = "Karuselka Cam"
TRACK_NAME = "Karuselka Track"
MARKER = "karuselka"          # custom prop = 1 on everything the rig owns
DEFAULT_RADIUS = 2.0          # fallback when the target has no dimensions


# ---------------------------------------------------------------------------
#  Pure helpers — unit-tested by tests/test_mock.py without Blender
# ---------------------------------------------------------------------------

def turn_end_frame(frames, rounds):
    """Total rig length in frames; at least 2 so interpolation exists."""
    return max(2, int(round(frames * rounds)))


def turn_end_angle(rounds, direction):
    """Signed total rotation in radians (CW orbit = negative Z rotation)."""
    sign = -1.0 if direction == 'CW' else 1.0
    return sign * math.tau * rounds


def auto_radius(dims, margin):
    """Orbit radius: largest extent x margin."""
    radius = max(dims) * margin if dims else 0.0
    if radius <= 0.0:
        radius = DEFAULT_RADIUS
    return radius


GEOMETRY_TYPES = {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META'}


def combined_bounds(obs, neutral=None):
    """(center, dims) of the world-space bounding box over the geometry
    objects; helpers (empties, lights, cameras) don't distort the framing."""
    geo = [ob for ob in obs if ob.type in GEOMETRY_TYPES] or list(obs)
    lo = [float("inf")] * 3
    hi = [-float("inf")] * 3
    for ob in geo:
        for c in ob.bound_box:
            w = ob.matrix_world @ Vector(c)
            if neutral is not None:
                w = neutral @ w
            for i in range(3):
                lo[i] = min(lo[i], w[i])
                hi[i] = max(hi[i], w[i])
    center = Vector(((lo[0] + hi[0]) / 2.0,
                     (lo[1] + hi[1]) / 2.0,
                     (lo[2] + hi[2]) / 2.0))
    dims = Vector((hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]))
    return center, dims


def _collection_objects(coll, out, seen):
    if coll in seen:
        return
    seen.add(coll)
    for ob in coll.objects:
        out.append(ob)
    for child in coll.children:
        _collection_objects(child, out, seen)


def _scope_objects(props):
    """Objects the turntable acts on: everything in the collection scope
    (rig objects excluded) or the single target."""
    if props.collection is not None:
        found = []
        _collection_objects(props.collection, found, set())
        uniq = {}
        for ob in found:
            if not _owned(props, ob):
                uniq[ob] = ob
        return list(uniq.values())
    if props.subjects and (props.get("editing_auto") or props.target == props.built_target):
        return [entry.obj for entry in props.subjects if entry.obj]
    return [props.target] if props.target is not None else []


def _owned(p, obj):
    return bool(obj and p.token and obj.get("kr_id") == p.token
                and obj in (p.pivot, p.rig_camera))


def _dirty(p):
    return (not p.get("placement_v143") or p.mode != p.built_mode or p.camera != p.source
            or p.collection != p.built_collection
            or (not p.collection and p.target != p.built_target)
            or not (p.collection or p.target))


def _active(p):
    return (not p.get("editing_auto") and _owned(p, p.pivot) and _owned(p, p.rig_camera)
            and not _dirty(p))


def _action_fcurves(action, slot=None):
    if slot is not None:
        for layer in action.layers:
            for strip in layer.strips:
                for bag in strip.channelbags:
                    if bag.slot_handle == slot.handle:
                        return bag.fcurves
        return None
    return getattr(action, "fcurves", None)


def _curve(obj):
    ad = obj.animation_data
    if ad and ad.action:
        curves = _action_fcurves(ad.action, getattr(ad, "action_slot", None))
        if curves:
            return curves.find("rotation_euler", index=2)


def _last_key(p):
    return turn_end_frame(p.frames, p.rounds) + int(
        p.seamless and float(p.rounds).is_integer())


def _start(p):
    return 0.0 if p.mode == 'OBJECT_SPIN' else p.start_angle


def _update_rig_timing(self, context):
    if not _active(self) or _last_key(self) > 1048574:
        return
    fc = _curve(self.pivot)
    if not fc or len(fc.keyframe_points) != 2:
        return
    fc.keyframe_points[0].co = (1, _start(self))
    fc.keyframe_points[-1].co = (_last_key(self), _start(self) +
                                 turn_end_angle(self.rounds, self.direction))
    for key in fc.keyframe_points:
        key.interpolation = 'LINEAR'
    fc.update()
    if self.mode == "OBJECT_SPIN":
        _update_rig_placement(self, context)
    self.id_data.frame_start = 1
    self.id_data.frame_end = turn_end_frame(self.frames, self.rounds)


def _effective_radius(p):
    if p.radius:
        return p.radius
    if _active(p):
        return p.get("last_radius", DEFAULT_RADIUS)
    scope = _scope_objects(p)
    return auto_radius(combined_bounds(scope)[1], p.margin) if scope else DEFAULT_RADIUS


def _orbit_limits(profile, elevation, sx):
    """Horizontal symmetry leaves one constant vertical shift for the entire orbit."""
    c, s = math.cos(elevation), math.sin(elevation)
    width_limit = 0.0
    limits = []
    for i in range(0, len(profile), 3):
        radius, lo, hi = profile[i:i+3]
        for z in (lo, hi):
            width_limit = max(width_limit, radius * math.hypot(c, 1 / sx) + z * s)
            # At fixed z the perspective ordinate is monotone in radial depth.
            for x in (-radius, radius):
                limits.append((z * c - x * s, x * c + z * s))
    return width_limit, limits


def _vertical_range(limits, distance):
    low, high = math.inf, -math.inf
    for ordinate, depth in limits:
        if distance <= depth:
            return -math.inf, math.inf
        projected = ordinate / (distance - depth)
        low = min(low, projected)
        high = max(high, projected)
    return low, high


def _centered_distance(limits, width_limit, upper, sy):
    """Fit the total projected height, independent of the optical axis."""
    lower = width_limit
    for _ in range(20):
        mid = (lower + upper) * .5
        low, high = _vertical_range(limits, mid)
        if high - low <= 2 * sy:
            upper = mid
        else:
            lower = mid
    return upper * 1.001


def _fit(p, cam, center, bounds, dims, profile=None):
    # A cylinder around the pivot encloses every azimuth of the world box.
    # Bound horizontal and vertical perspective separately, including pitch.
    delta = bounds - center
    half = [abs(delta[i]) + dims[i] / 2 for i in range(3)]
    radial = math.hypot(*half[:2])
    z = half[2]
    reach = math.hypot(radial, z)
    radius = p.radius or auto_radius(dims, p.margin)
    data = cam.data
    sx, sy = _frustum(p, data)
    if profile is None and cam == p.rig_camera:
        profile = p.get("orbit_profile")
    height = p.height
    if p.use_elevation:
        cos, sin = math.cos(p.elevation), abs(math.sin(p.elevation))
        if not p.radius:
            # Support of a vertical cylinder against all four frustum planes.
            width = radial * math.hypot(1 / sx, cos) + z * sin
            vertical = max(radial * abs(cos + sign * sin / sy)
                           + z * abs(sin - sign * cos / sy) for sign in (-1, 1))
            if profile and p.center == 'BOUNDS':
                radius = _profile_distance(profile, p.elevation, sx, sy) * cos
            else:
                radius = max(radius, width, vertical) * cos
        height = radius * math.tan(p.elevation)
    elif not p.radius:
        for _ in range(32):
            d = math.hypot(radius, p.height)
            cos, sin = radius / d, abs(p.height) / d
            near = d - radial * cos - z * sin
            needed = 1.03 * max(radial / sx, (z * cos + radial * sin) / sy)
            if near >= needed:
                break
            radius = max(radius * 1.015, radius + needed - near)
    # Do not track the moving silhouette per frame. One sensor offset avoids drift.
    data.shift_y = 0.0
    if p.optical_center and p.center == 'BOUNDS':
        elevation = math.atan2(height, radius)
        width_limit, limits = _orbit_limits(profile or (radial, -z, z), elevation, sx)
        distance = math.hypot(radius, height)
        if profile and not p.radius and p.use_elevation:
            distance = _centered_distance(limits, width_limit, distance, sy)
            radius, height = distance * math.cos(elevation), distance * math.sin(elevation)
        low, high = _vertical_range(limits, distance)
        if math.isfinite(low + high):
            sensor = data.sensor_height if data.sensor_fit == 'VERTICAL' else data.sensor_width
            data.shift_y = (low + high) * .5 * data.lens / sensor
    if p.auto_clip:
        distance = math.hypot(radius, height)
        data.clip_start = max(0.000001, (distance - reach) * 0.01)
        data.clip_end = max(0.01, (distance + reach) * 1.2)
    else:
        data.clip_start = p.clip_start
        data.clip_end = p.clip_end
    azimuth = 0 if cam.parent else p.start_angle
    offset = Vector((radius * math.cos(azimuth), radius * math.sin(azimuth), height))
    cam.location = offset if cam.parent else center + offset
    return radius


def _update_rig_placement(self, context):
    if _active(self):
        self["last_radius"] = _fit(self, self.rig_camera, self.pivot.location,
                                   Vector(self["bounds"]), Vector(self["dims"]))


def _apply_camera_settings(self, context):
    if _active(self):
        data = self.rig_camera.data
        data.lens = self.lens
        data.dof.use_dof = self.use_dof
        _update_rig_placement(self, context)


def _update_rig_center(self, context):
    if not _active(self):
        return
    center = (self.id_data.cursor.location.copy() if self.center == 'CURSOR'
              else Vector(self["bounds"]))
    self.pivot.location = center
    for item in self.roots:
        if item.obj and item.obj.parent == self.pivot:
            item.obj.matrix_parent_inverse = Matrix.Translation(-center)
    _update_rig_placement(self, context)


def _poll_camera(_self, obj):
    return obj.type == 'CAMERA' and not obj.get("kr_id")


def _preferences(context):
    entry = context.preferences.addons.get(__package__) if context else None
    return entry.preferences if entry else None


def _folder(context):
    path = getattr(_preferences(context), "presets_folder", "")
    return bpy.path.abspath(path) if path else ""


_BUILTIN_SHOT_PRESETS = {
    'THREE_QUARTER': (-45, 15, "3/4"),
    'FRONT': (-90, 0, "Front"),
    'SIDE': (0, 0, "Side"),
    'TOP': (-90, 89.9, "Top"),
    'HERO': (-90, -15, "Hero"),
}
_BUILTIN_SHOT_ORDER = tuple(_BUILTIN_SHOT_PRESETS)
_BUILTIN_SHOT_LABELS = {key: item[2] for key, item in _BUILTIN_SHOT_PRESETS.items()}

USER_PRESET_EXTENSIONS = ('.json',)
_user_preset_cache = []
_user_preset_cache_folder = None


def user_preset_enum_items(self, context):
    """Dynamic enum of .json presets from the preferences folder."""
    global _user_preset_cache_folder
    folder = _folder(context)
    try:
        stamp = (folder, os.stat(folder).st_mtime_ns) if folder else None
    except OSError:
        stamp = None
    if _user_preset_cache_folder == stamp and _user_preset_cache:
        return _user_preset_cache

    _user_preset_cache.clear()
    _user_preset_cache_folder = stamp

    if not folder or not os.path.isdir(folder):
        return _user_preset_cache

    try:
        files = sorted(f for f in os.listdir(folder)
                       if f.lower().endswith(USER_PRESET_EXTENSIONS))
    except OSError:
        return _user_preset_cache

    for filename in files:
        filepath = os.path.join(folder, filename)
        name = os.path.splitext(filename)[0]
        _user_preset_cache.append(
            (filepath, name, name, len(_user_preset_cache)))

    return _user_preset_cache


class KR_Preferences(AddonPreferences):
    bl_idname = __package__

    presets_folder: StringProperty(
        name="Presets Folder",
        subtype='DIR_PATH',
        description="Folder with .json shot presets; picked up live",
        update=lambda self, context: _clear_user_preset_cache(),
    )

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "presets_folder")


def _clear_user_preset_cache():
    global _user_preset_cache_folder
    _user_preset_cache_folder = None


def _apply_shot_preset_values(props, spec):
    values = {}
    for key in ("mode", "center", "radius", "margin", "direction", "height",
                "rounds", "frames", "lens", "use_dof", "clip_start", "clip_end",
                "auto_clip", "seamless", "start_angle", "height_ratio", "use_elevation", "elevation", "padding", "optical_center"):
        if key not in spec:
            continue
        val = spec[key]
        if key in ("mode", "center", "direction"):
            if not isinstance(val, str) or val not in props.bl_rna.properties[key].enum_items:
                raise ValueError(key)
        elif key in ("use_dof", "auto_clip", "seamless", "use_elevation", "optical_center"):
            if type(val) is not bool:
                raise ValueError(key)
        else:
            if type(val) not in (int, float) or not math.isfinite(val):
                raise ValueError(key)
            if key == "frames" and type(val) is not int:
                raise ValueError(key)
            if key in ("start_angle", "elevation"):
                val = math.radians(val)
            if key != "height_ratio":
                prop = props.bl_rna.properties[key]
                if not prop.hard_min <= val <= prop.hard_max:
                    raise ValueError(key)
        values[key] = val
    if not values:
        raise ValueError("No recognized preset fields")
    ratio = values.pop("height_ratio", None)
    if turn_end_frame(values.get("frames", props.frames), values.get("rounds", props.rounds)) > 1048573:
        raise ValueError("Frame range")
    if "height" in values or ratio is not None:
        values.setdefault("use_elevation", False)
    for key, value in values.items():
        setattr(props, key, value)
    if ratio is not None:
        props.height = round(_effective_radius(props) * ratio, 5)
    if _active(props):
        _update_rig_timing(props, None)
        _apply_camera_settings(props, None)


_RESOLUTIONS = {
    'SQUARE_1080': (1080, 1080),
    'HD_1080': (1920, 1080),
    'QHD_1440': (2560, 1440),
    'UHD_4K': (3840, 2160),
    'SCOPE_2048': (2048, 858),
}

_SAMPLE_COUNTS = {'DRAFT': 32, 'NORMAL': 128, 'HIGH': 256}


def _project_name():
    """Name of the .blend file (the project); empty when never saved."""
    filepath = getattr(bpy.data, "filepath", "") or ""
    if filepath:
        return os.path.splitext(os.path.basename(filepath))[0]
    return ""


def _scope_name(props):
    if props.collection is not None:
        return props.collection.name
    if props.target is not None:
        return props.target.name
    return "turntable"


def _safe_filename(name):
    """Strip filesystem-hostile characters from a Blender name."""
    cleaned = re.sub(r'[\\/:*?"<>|]', "_", name).strip()
    return cleaned.replace("{", "_").replace("}", "_").replace("#", "_") or "turntable"


def _apply_output_format(scene, fmt):
    """Output format preset -> render media settings. Blender 5.2 moved
    video output into image_settings.media_type (assigning
    file_format='FFMPEG' raises TypeError there); older builds still
    select video via file_format."""
    imf = scene.render.image_settings
    video = fmt != 'PNG'
    if video:
        if hasattr(imf, "media_type"):
            imf.media_type = 'VIDEO'
        else:
            imf.file_format = 'FFMPEG'
        ff = scene.render.ffmpeg
        if fmt == 'MP4':
            ff.format = 'MPEG4'
            ff.codec = 'H264'
        else:
            ff.format = 'WEBM'
            ff.codec = 'WEBM'
        ff.audio_codec = 'NONE'
    else:
        if hasattr(imf, "media_type"):
            imf.media_type = 'IMAGE'
        imf.file_format = 'PNG'


def _apply_samples(scene, preset):
    """Quality preset -> active engine samples. Scene/K-Cycles safe: only
    touches properties that exist."""
    count = _SAMPLE_COUNTS.get(preset)
    if not count:
        return
    engine = scene.render.engine
    try:
        if engine == 'CYCLES':
            cycles = getattr(scene, "cycles", None)
            if cycles is not None and hasattr(cycles, "samples"):
                cycles.samples = count
        elif engine.startswith('BLENDER_EEVEE'):
            eevee = getattr(scene, "eevee", None)
            if eevee is not None and hasattr(eevee, "taa_render_samples"):
                eevee.taa_render_samples = count
    except (TypeError, AttributeError) as exc:
        raise ValueError("Unsupported sample setting") from exc


class KR_Root(PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)
    inverse: bpy.props.FloatVectorProperty(size=16)


class KR_SceneSettings(PropertyGroup):
    strategy: EnumProperty(name="View", items=(
        ('AUTO', "Best Angle", "Compare 120 views of the evaluated subject"),
        ('VIEW', "Viewport", "Use the viewport direction and fit the full orbit")),
        default='AUTO')
    duration: FloatProperty(name="Seconds", default=5, min=.1, max=3600)
    subjects: bpy.props.CollectionProperty(type=KR_Root)
    token: StringProperty()
    pivot: PointerProperty(type=bpy.types.Object)
    rig_camera: PointerProperty(type=bpy.types.Object)
    previous: PointerProperty(type=bpy.types.Object)
    source: PointerProperty(type=bpy.types.Object)
    built_target: PointerProperty(type=bpy.types.Object)
    built_collection: PointerProperty(type=bpy.types.Collection)
    built_mode: StringProperty()
    roots: bpy.props.CollectionProperty(type=KR_Root)
    optical_center: BoolProperty(
        name="Optical Center", default=True,
        description="Balance top and bottom margins over the full orbit with a constant Camera Shift Y",
        update=_update_rig_placement,
    )
    auto_clip: BoolProperty(name="Auto Clip", default=True, update=_apply_camera_settings)
    seamless: BoolProperty(name="Seamless Loop", default=True, update=_update_rig_timing)
    mode: EnumProperty(
        name="Mode",
        description="Camera orbits the object, or the object spins on its axis",
        items=(
            ('CAMERA_ORBIT', "Camera", "Camera orbits around the object"),
            ('OBJECT_SPIN', "Object", "Object rotates on its axis, camera is static"),
        ),
        default='CAMERA_ORBIT',
    )
    target: PointerProperty(
        name="Target",
        description="Object to turntable (falls back to the active object)",
        type=bpy.types.Object,
    )
    collection: PointerProperty(
        name="Collection",
        description="Turntable everything in this collection "
                    "(overrides the Target)",
        type=bpy.types.Collection,
    )
    camera: PointerProperty(
        name="Camera",
        description="Perspective camera template. Only a temporary copy is changed",
        type=bpy.types.Object,
        poll=_poll_camera,
    )
    frames: IntProperty(
        name="Frames",
        description="Frames per full revolution (fps is taken from the scene)",
        default=120, max=1048573,
        min=2,
        update=_update_rig_timing,
    )
    rounds: FloatProperty(
        name="Rounds",
        description="Number of revolutions, fractional is allowed",
        default=1.0,
        min=0.1,
        soft_max=10.0, max=1000,
        update=_update_rig_timing,
    )
    center: EnumProperty(
        name="Center",
        description="Rotation center: middle of the scope's bounding box "
                    "or the 3D cursor",
        items=(
            ('BOUNDS', "Bounds", "Middle of the scope's bounding box"),
            ('CURSOR', "3D Cursor", "The 3D cursor sets the rotation center"),
        ),
        default='BOUNDS',
        update=_update_rig_center,
    )
    radius: FloatProperty(
        name="Radius",
        description="0 fits all angles. A positive value overrides framing",
        default=0.0,
        min=0.0,
        subtype='DISTANCE',
        update=_update_rig_placement,
    )
    margin: FloatProperty(
        name="Margin",
        description="Auto radius multiplier on the object size (bigger = farther)",
        default=2.5,
        min=1.1,
        soft_max=10.0,
        update=_update_rig_placement,
    )
    height: FloatProperty(
        name="Height",
        description="Camera height relative to the object center",
        default=0.0,
        subtype='DISTANCE',
        update=_update_rig_placement,
    )
    direction: EnumProperty(
        name="Dir",
        description="Rotation direction (viewed from above)",
        items=(
            ('CW', "CW", "Clockwise when viewed from above"),
            ('CCW', "CCW", "Counter-clockwise when viewed from above"),
        ),
        default='CW',
        update=_update_rig_timing,
    )
    start_angle: FloatProperty(
        name="Start Angle",
        description="Orbit angle at frame 1 (0 = camera on the +X side, "
                    "-90 = on the front side)",
        default=-math.pi / 4,
        subtype='ANGLE',
        update=_update_rig_timing,
    )
    use_elevation: BoolProperty(name="Use Elevation", default=True, update=_update_rig_placement)
    elevation: FloatProperty(name="Elevation", subtype='ANGLE', default=math.radians(15),
                             min=-math.radians(89.9), max=math.radians(89.9),
                             update=_update_rig_placement)
    padding: FloatProperty(name="Padding", subtype='PERCENTAGE', default=8, min=0, max=40,
                           description="Minimum inset per edge in automatic framing",
                           update=_update_rig_placement)
    lens: FloatProperty(
        name="Lens",
        description="Focal length for the rig camera",
        default=50.0,
        min=1.0,
        soft_max=300.0,
        update=_apply_camera_settings,
    )
    use_dof: BoolProperty(
        name="DoF",
        description="Depth of field on the rig camera",
        default=False,
        update=_apply_camera_settings,
    )
    clip_start: FloatProperty(
        name="Clip Start",
        description="Near clipping of the rig camera",
        default=0.1,
        min=0.0001,
        soft_min=0.001,
        unit='LENGTH',
        update=_apply_camera_settings,
    )
    clip_end: FloatProperty(
        name="Clip End",
        description="Far clipping of the rig camera",
        default=100.0,
        min=0.01,
        unit='LENGTH',
        update=_apply_camera_settings,
    )
    keep_settings: BoolProperty(
        name="Keep Settings",
        description="Rebuild reuses the previous camera's lens/DoF/clips "
                    "instead of defaults",
        default=False,
    )
    resolution: EnumProperty(
        name="Resolution", update=_update_rig_placement,
        description="Render resolution; Scene keeps the current settings",
        items=(
            ('SCENE', "Scene", "Keep the scene resolution"),
            ('SQUARE_1080', "Square 1080", "1080 x 1080"),
            ('HD_1080', "1080p", "1920 x 1080"),
            ('QHD_1440', "1440p", "2560 x 1440"),
            ('UHD_4K', "4K UHD", "3840 x 2160"),
            ('SCOPE_2048', "2048x858", "2048 x 858, 2.39:1 scope"),
        ),
        default='SCENE',
    )
    samples: EnumProperty(
        name="Samples",
        description="Render samples for the active engine; Scene keeps the "
                    "current settings",
        items=(
            ('SCENE', "Scene", "Keep the scene samples"),
            ('DRAFT', "Draft (32)", "32 samples"),
            ('NORMAL', "Normal (128)", "128 samples"),
            ('HIGH', "High (256)", "256 samples"),
        ),
        default='SCENE',
    )
    format: EnumProperty(
        name="Format",
        description="Output format of the turntable",
        items=(
            ('PNG', "PNG frames", "PNG image sequence"),
            ('MP4', "MP4", "H.264 video"),
            ('WEBM', "WebM", "WebM video"),
        ),
        default='PNG',
    )
    user_preset: EnumProperty(
        name="Preset",
        items=user_preset_enum_items,
        description="Shot presets (.json) from the preferences folder",
    )
    user_preset_name: StringProperty(
        name="Name",
        description="Name of the shot preset to save",
    )
    output: StringProperty(
        name="Output",
        description="Render output folder; the turntable is named "
                    "<asset>_turntable automatically",
        default="//turntable/",
        subtype='DIR_PATH',
    )


# ---------------------------------------------------------------------------
#  Operators
# ---------------------------------------------------------------------------

def _dispose(obj, token):
    if not obj or obj.get("kr_id") != token:
        return
    data = obj.data
    action = obj.animation_data.action if obj.animation_data else None
    for child in list(obj.children):
        world = child.matrix_world.copy()
        child.parent = None
        child.matrix_world = world
    groups = [c for c in obj.users_collection if c.get("kr_group") == token]
    bpy.data.objects.remove(obj, do_unlink=True)
    for group in groups:
        if not group.objects and not group.children and group.users == 1:
            bpy.data.collections.remove(group)
    for block, db in ((data, bpy.data.cameras), (action, bpy.data.actions)):
        if block and block.get("kr_id") == token and not block.users:
            db.remove(block)


def _check_owner(p):
    if _preview or _export:
        raise ValueError("Stop Preview first")
    if _render_scene is not None or _render_busy():
        raise ValueError("Wait for the render to finish")
    if not p.token:
        if p.get("has_rig"):
            raise ValueError("Legacy rig detected. Remove it with its original version first.")
        return
    for obj in (p.pivot, p.rig_camera):
        if obj and (obj.library or not _owned(p, obj) or any(s != p.id_data for s in obj.users_scene)
                    or len(obj.users_collection) > 1):
            raise ValueError("Rig ownership changed or shared. Check scene links first.")


def _detach(p):
    for item in p.roots:
        obj = item.obj
        if obj and obj.parent == p.pivot:
            obj.parent = None
            obj.matrix_parent_inverse = Matrix([item.inverse[i:i+4] for i in range(0, 16, 4)])


def _remove_rig_objects(context):
    s = context.scene
    p = s.karuselka
    _check_owner(p)
    if not p.token:
        return False
    if s.camera == p.rig_camera:
        s.camera = p.previous if p.previous and p.previous.name in s.objects else None
    _detach(p)
    _dispose(p.rig_camera, p.token)
    _dispose(p.pivot, p.token)
    p.roots.clear()
    p.subjects.clear()
    if "orbit_profile" in p:
        del p["orbit_profile"]
    p.token = p.built_mode = ""
    p.previous = p.source = p.built_target = p.built_collection = None
    p.rig_camera = p.pivot = None
    s.frame_start, s.frame_end = p["range"]
    s.frame_set(p["frame"], subframe=p["subframe"])
    return True


def _validate(context, p):
    _check_owner(p)
    if context.mode != 'OBJECT':
        raise ValueError("Switch to Object Mode first")
    target = p.target or context.active_object
    scope = _scope_objects(p) if p.collection or p.target else [target]
    if not scope or not all(scope):
        raise ValueError("Select an object or a non-empty collection")
    if any(context.scene.objects.get(ob.name) != ob or ob.get("kr_id")
           or ob.get(MARKER) == 1 for ob in scope):
        raise ValueError("Select scene objects outside the rig")
    if p.camera and (p.camera.type != 'CAMERA' or p.camera.get("kr_id")
                     or p.camera.data.type != 'PERSP'):
        raise ValueError("Select an external perspective camera")
    if not p.auto_clip and p.clip_start >= p.clip_end:
        raise ValueError("Clip End must exceed Clip Start")
    if _last_key(p) > 1048574:
        raise ValueError("Animation exceeds Blender's frame range")
    roots = set()
    if p.mode == 'OBJECT_SPIN':
        allowed = set(scope)
        for obj in scope:
            root = obj
            while root.parent and root.parent != p.pivot:
                root = root.parent
                allowed.add(root)
            roots.add(root)
        shared = {obj for scene in bpy.data.scenes if scene != context.scene
                  for obj in scene.objects}
        for root in roots:
            if root.library or root.override_library or root.is_property_readonly("parent"):
                raise ValueError("Spin requires editable local roots")
            for obj in [root, *root.children_recursive]:
                if obj not in allowed or obj in shared:
                    raise ValueError("Shared hierarchy: select the full collection or use Camera mode")
    return target, scope, roots


def _new_part(scene, name, data, token):
    obj = bpy.data.objects.new(name, data)
    obj[MARKER] = 1
    obj["kr_id"] = token
    parent = scene.collection
    # Blender 3.6 overcounts objects directly linked to a copied master collection.
    if bpy.app.version < (4, 0, 0):
        group = next((c for c in parent.children if c.get("kr_group") == token), None)
        if not group:
            group = bpy.data.collections.new("KARUSELKA")
            group["kr_group"] = token
            parent.children.link(group)
        parent = group
    parent.objects.link(obj)
    return obj


def _build(context, p, target, scope, roots, automatic=False):
    scene = context.scene
    token = uuid.uuid4().hex
    pivot = cam = data = None
    old_cam, old_pivot, old_token = p.rig_camera, p.pivot, p.token
    before = scene.frame_current, scene.frame_subframe
    previous = p.previous if old_token and scene.camera == old_cam else scene.camera
    old_values = {key: getattr(p, key) for key in ("lens", "use_dof", "clip_start", "clip_end")}
    old_parents = [(o, o.parent, o.matrix_parent_inverse.copy())
                   for o in roots.union(i.obj for i in p.roots if i.obj)]
    try:
        # Stage a complete replacement while the existing rig remains recoverable.
        _detach(p)
        scene.frame_set(1)
        context.view_layer.update()
        profile = []
        if automatic or (p.get("orbit_profile") and p.collection == p.built_collection and target == p.built_target):
            bounds, dims, profile, sample = _geometry(context, scope)
        else:
            bounds, dims = combined_bounds(scope)
        center = scene.cursor.location.copy() if p.center == 'CURSOR' else bounds
        spin = p.mode == 'OBJECT_SPIN'
        pivot = _new_part(scene, SPIN_NAME if spin else PIVOT_NAME, None, token)
        pivot.location = center
        data = p.camera.data.copy() if p.camera else bpy.data.cameras.new(CAM_NAME)
        data["kr_id"] = token
        data.use_fake_user = False
        data.animation_data_clear()
        data.shift_x = data.shift_y = 0
        cam = _new_part(scene, CAM_NAME, data, token)
        if not spin:
            cam.parent = pivot
        source = old_cam if p.keep_settings and old_cam and p.source == p.camera else p.camera
        if source and (source == old_cam or not old_token or p.source != p.camera):
            for key, value in (("lens", source.data.lens), ("use_dof", source.data.dof.use_dof),
                               ("clip_start", source.data.clip_start), ("clip_end", source.data.clip_end)):
                if source == old_cam or not p.is_property_set(key):
                    p[key] = value
        data.lens = p.lens
        data.dof.use_dof = p.use_dof
        if automatic and p.strategy == 'AUTO':
            p.start_angle, p.elevation = _best_view(p, data, dims, profile, sample)
        radius = _fit(p, cam, center, bounds, dims, profile)
        track = cam.constraints.new('TRACK_TO')
        track.name, track.target = TRACK_NAME, pivot
        track.track_axis, track.up_axis = 'TRACK_NEGATIVE_Z', 'UP_Y'
        end = turn_end_frame(p.frames, p.rounds)
        for frame, angle in ((1, _start(p)), (_last_key(p), _start(p) +
                             turn_end_angle(p.rounds, p.direction))):
            pivot.rotation_euler.z = angle
            pivot.keyframe_insert(data_path="rotation_euler", index=2, frame=frame)
        pivot.animation_data.action["kr_id"] = token
        for key in _curve(pivot).keyframe_points:
            key.interpolation = 'LINEAR'
        inverses = [(root, root.matrix_parent_inverse.copy()) for root in roots]
        for root in roots:
            root.parent = pivot
            root.matrix_parent_inverse = Matrix.Translation(-center)
        scene.frame_set(1)
    except Exception:
        for key, value in old_values.items():
            p[key] = value
        for obj, parent, inverse in old_parents:
            if obj.parent != parent:
                obj.parent = parent
                obj.matrix_parent_inverse = inverse
        _dispose(cam, token)
        _dispose(pivot, token)
        if cam is None and data and not data.users:
            bpy.data.cameras.remove(data)
        scene.frame_set(before[0], subframe=before[1])
        raise

    if profile:
        p["orbit_profile"] = profile
    elif "orbit_profile" in p:
        del p["orbit_profile"]
    if not automatic and (p.collection or target != p.built_target):
        p.subjects.clear()
    if not old_token:
        p["range"] = [scene.frame_start, scene.frame_end]
        p["frame"], p["subframe"] = before
    if not p.collection:
        p.target = target
    p.roots.clear()
    for obj, inverse in inverses:
        item = p.roots.add()
        item.obj = obj
        item.inverse = [x for row in inverse for x in row]
    p.previous, p.source = previous, p.camera
    p.built_collection, p.built_target, p.built_mode = p.collection, p.target, p.mode
    p["bounds"], p["dims"], p["last_radius"] = list(bounds), list(dims), radius
    p["placement_v143"] = True
    p.pivot, p.rig_camera, p.token = pivot, cam, token
    scene.frame_start, scene.frame_end = 1, end
    scene.camera = cam
    if old_token:
        _dispose(old_cam, old_token)
        _dispose(old_pivot, old_token)
    pivot.name, cam.name = (SPIN_NAME if spin else PIVOT_NAME), CAM_NAME


def _geometry(context, scope, neutral=None):
    """Frame evaluated geometry, including instances emitted by the selected roots."""
    import numpy as np
    graph = context.evaluated_depsgraph_get()
    members = set(scope)
    parts = []
    remaining = 2000000
    for instance in graph.object_instances:
        obj = instance.object
        owner = instance.parent if instance.is_instance else obj
        if not owner or owner.original not in members or obj.type not in GEOMETRY_TYPES | {'CURVES', 'POINTCLOUD', 'VOLUME'}:
            continue
        if owner.original.hide_render or not instance.show_self:
            continue
        matrix = instance.matrix_world.copy()
        if neutral is not None:
            matrix = neutral @ matrix
        if obj.type == 'MESH' and len(obj.data.vertices) <= remaining:
            n = len(obj.data.vertices)
            if n == 0:
                continue
            remaining -= n
            points = np.empty(n * 3, dtype=np.float32)
            obj.data.vertices.foreach_get("co", points)
            points = points.reshape(-1, 3)
        else:
            points = np.array(obj.bound_box)
            if np.all(points == -1):
                continue
        mat = np.array(matrix, dtype=np.float64)
        parts.append(points @ mat[:3, :3].T + mat[:3, 3])
    if not parts:
        raise ValueError("Select visible geometry or its parent")
    points = np.concatenate(parts)
    lo, hi = points.min(axis=0), points.max(axis=0)
    if not np.isfinite(points).all() or max(hi - lo) < 1e-7:
        raise ValueError("Invalid or empty geometry")
    center = Vector((lo + hi) / 2)
    points -= np.array(center)
    # Each height band encloses every vertex at this level for any azimuth.
    z = points[:, 2]
    bands = 512
    band = np.clip(((z - z.min()) / max(float(np.ptp(z)), 1e-12) * bands).astype(int), 0, bands - 1)
    radii = np.full(bands, -1.0)
    low, high = np.full(bands, np.inf), np.full(bands, -np.inf)
    np.maximum.at(radii, band, np.hypot(points[:, 0], points[:, 1]))
    np.minimum.at(low, band, z)
    np.maximum.at(high, band, z)
    profile = [float(v) for i in range(bands) if radii[i] >= 0
               for v in (radii[i], low[i], high[i])]
    indices = np.linspace(0, len(points)-1, min(len(points), 4096), dtype=int)
    return center, Vector(hi - lo), profile, points[indices]


def _profile_distance(profile, elevation, sx, sy):
    cos, sin = math.cos(elevation), math.sin(elevation)
    distance = 0.0
    for i in range(0, len(profile), 3):
        radius, lo, hi = profile[i:i+3]
        for z in (lo, hi):
            distance = max(distance, radius * math.hypot(cos, 1 / sx) + z * sin,
                           radius * abs(cos - sin / sy) + z * (sin + cos / sy),
                           radius * abs(cos + sin / sy) + z * (sin - cos / sy))
    return distance * 1.001


def _frustum(p, data):
    r = p.id_data.render
    x, y = _RESOLUTIONS.get(p.resolution, (r.resolution_x, r.resolution_y))
    aspect = x * r.pixel_aspect_x / (y * r.pixel_aspect_y)
    vertical = data.sensor_fit == 'VERTICAL'
    sensor = data.sensor_height if vertical else data.sensor_width
    fit_y = vertical or (data.sensor_fit == 'AUTO' and aspect < 1)
    sy = sensor / (2 * data.lens) / (1 if fit_y else aspect)
    sy *= 1 - 2 * p.padding / 100
    return sy * aspect, sy


def _best_view(p, data, dims, profile, sample):
    """Compare projected coverage, depth and readability at 120 candidate angles."""
    import numpy as np
    sx, sy = _frustum(p, data)
    x, y, z = sample.T
    scale = max(dims)
    ratio = dims.z / max(dims.x, dims.y, 1e-9)
    preferred = 6 if ratio > 1.5 else 27 if ratio < .25 else 15
    # Keep long assemblies readable, avoiding both end-on and flat side shots.
    values, axes = np.linalg.eigh(np.cov(sample[:, :2].T))
    long_axis = math.atan2(axes[1, 1], axes[0, 1])
    elongation = max(0, 1 - math.sqrt(max(0, values[0]) / max(values[1], 1e-16)))
    best = (-math.inf, 0, 0)
    for degrees in (5, 10, 15, 23, 32):
        el = math.radians(degrees)
        c, s = math.cos(el), math.sin(el)
        distance = _profile_distance(profile, el, sx, sy)
        for az in range(-180, 180, 15):
            a = math.radians(az)
            u, v = math.cos(a), math.sin(a)
            along = x * u + y * v
            depth = distance - along * c - z * s
            px = (y * u - x * v) / (depth * sx)
            py = (z * c - along * s) / (depth * sy)
            area = float(np.ptp(px) * np.ptp(py)) / 4
            grid = (np.floor((px + 1) * 24) + 50 * np.floor((py + 1) * 24)).astype(int)
            coverage = len(np.unique(grid)) / min(len(grid), 2304)
            relief = min(1.0, float(np.ptp(along)) / scale)
            side = abs(math.cos(a - long_axis))
            score = (-.55 * elongation * abs(side - .42)
                     + .37 * area + .22 * coverage + .12 * relief + .25 * float(np.ptp(px)) / 2
                     - .18 * ((degrees - preferred) / 22) ** 2
                     + .025 * math.cos(a + math.pi / 4))
            if score > best[0]:
                best = score, a, el
    return best[1:]


def _view_angles(context):
    if not context.area or context.area.type != 'VIEW_3D':
        raise ValueError("Open the 3D viewport first")
    space = context.space_data
    view = context.region_data or space.region_3d
    lens = None
    if view.view_perspective == 'CAMERA':
        camera = space.camera or context.scene.camera
        if not camera or camera.type != 'CAMERA':
            raise ValueError("No active camera")
        direction = camera.matrix_world.to_quaternion() @ Vector((0, 0, 1))
        if camera.data.type == 'PERSP':
            lens = camera.data.lens
    else:
        direction = view.view_rotation @ Vector((0, 0, 1))
        if view.view_perspective == 'PERSP':
            lens = space.lens
    horizontal = math.hypot(direction.x, direction.y)
    angle = math.atan2(direction.y, direction.x) if horizontal > 1e-5 else -math.pi / 2
    return angle, math.atan2(direction.z, horizontal), lens


class KR_OT_auto_turntable(Operator):
    """Fit the selection or collection, build one seamless revolution and preview frame one"""
    bl_idname = "karuselka.auto_turntable"
    bl_label = "Auto Turntable"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        p = scene.karuselka
        keys = ("frames", "rounds", "seamless", "center", "radius", "auto_clip",
                "start_angle", "elevation", "use_elevation", "lens", "target", "keep_settings")
        saved = {k: getattr(p, k) for k in keys}
        previous = [entry.obj for entry in p.subjects if entry.obj]
        p["editing_auto"] = True
        try:
            _check_owner(p)
            selected = [o for o in context.selected_objects if not o.get("kr_id")
                        and o.type not in {'CAMERA', 'LIGHT'}]
            if not p.collection:
                if not selected:
                    selected = [p.target or context.active_object]
                if not all(selected):
                    raise ValueError("Select a model first")
                p.target = context.active_object if context.active_object in selected else selected[0]
                members = dict.fromkeys(o for root in selected for o in (root, *root.children_recursive)
                                        if not o.get("kr_id") and o.type not in {'CAMERA', 'LIGHT'})
                p.subjects.clear()
                for obj in members:
                    p.subjects.add().obj = obj
            else:
                p.subjects.clear()
            p.frames = max(2, round(p.duration * scene.render.fps / scene.render.fps_base))
            p.rounds, p.seamless, p.center = 1, True, 'BOUNDS'
            p.radius, p.auto_clip, p.use_elevation, p.keep_settings = 0, True, True, False
            if p.strategy == 'VIEW':
                az, el, lens = _view_angles(context)
                p.start_angle, p.elevation = az, el
                if lens is not None:
                    p.lens = lens
            _build(context, p, *_validate(context, p), automatic=True)
        except Exception as exc:
            for key, value in saved.items():
                setattr(p, key, value)
            p.subjects.clear()
            for obj in previous:
                p.subjects.add().obj = obj
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        finally:
            p["editing_auto"] = False
        if context.area and context.area.type == 'VIEW_3D':
            space = context.space_data
            view = context.region_data or space.region_3d
            if space.use_local_camera:
                space.camera = scene.camera
            view.view_perspective = 'CAMERA'
            view.view_camera_offset = (0, 0)
            view.view_camera_zoom = 0
        self.report({'INFO'}, f"Orbit: {math.degrees(p.start_angle):.1f}°, "
                    f"elevation {math.degrees(p.elevation):.1f}°, {p.frames} frames")
        return {'FINISHED'}


class KR_OT_create_rig(Operator):
    bl_idname = "karuselka.create_rig"
    bl_label = "Create Rig"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        p = context.scene.karuselka
        try:
            _build(context, p, *_validate(context, p))
        except Exception as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class KR_OT_remove_rig(Operator):
    bl_idname = "karuselka.remove_rig"
    bl_label = "Remove Rig"
    bl_description = "Remove the rig (keeps the user camera, removes only what KARUSELKA created)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            removed = _remove_rig_objects(context)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        if removed:
            self.report({'INFO'}, "Turntable rig removed")
            return {'FINISHED'}
        self.report({'WARNING'}, "No KARUSELKA rig in the scene")
        return {'CANCELLED'}


_render_scene = None


def _render_busy():
    return getattr(bpy.app, "is_job_running", lambda job: False)('RENDER')


def _cleanup_render():
    global _render_scene
    if _render_busy():
        return 0.2
    for handlers in (bpy.app.handlers.render_complete, bpy.app.handlers.render_cancel):
        if _render_done in handlers:
            handlers.remove(_render_done)
    try:
        if _render_scene and _render_scene.name in bpy.data.scenes:
            _render_scene.property_unset("karuselka")
            bpy.data.scenes.remove(_render_scene)
    except ReferenceError:
        pass  # File was closed during rendering.
    _render_scene = None
    return None


def _render_done(scene, *args):
    if not bpy.app.timers.is_registered(_cleanup_render):
        bpy.app.timers.register(_cleanup_render, first_interval=0.2)


_preview = None


class _PreviewSession:
    """Temporary viewport playback. Never edit keys, render settings or output files."""

    def __init__(self, context):
        self.scene = scene = context.scene
        self.window = context.window
        self.screen = context.screen
        self.area = context.area
        self.space = space = context.space_data
        self.view = view = context.region_data or space.region_3d
        self.wm = context.window_manager
        self.timer = None
        self.frame = scene.frame_current
        self.subframe = scene.frame_subframe
        self.camera = scene.camera
        self.local = space.use_local_camera
        self.local_camera = space.camera
        self.overlays = space.overlay.show_overlays
        self.gizmos = space.show_gizmo
        self.shading = space.shading.type
        self.perspective = view.view_perspective
        self.rotation = view.view_rotation.copy()
        self.location = view.view_location.copy()
        self.distance = view.view_distance
        self.zoom = view.view_camera_zoom
        self.offset = tuple(view.view_camera_offset)
        p = scene.karuselka
        self.token = p.token
        self.end = turn_end_frame(p.frames, p.rounds)
        self.interval = scene.render.fps_base / scene.render.fps
        self.current = 1

    def setup_camera(self):
        self.space.use_local_camera = True
        self.space.camera = self.scene.karuselka.rig_camera
        self.space.overlay.show_overlays = False
        self.space.show_gizmo = False
        self.space.shading.type = 'SOLID'
        self.view.view_perspective = 'CAMERA'
        regions = {r.type: r for r in self.area.regions}
        win = regions['WINDOW']
        left = max(0, regions['TOOLS'].x + regions['TOOLS'].width - win.x) if self.space.show_region_toolbar and 'TOOLS' in regions else 0
        right = max(0, win.x + win.width - regions['UI'].x) if self.space.show_region_ui and 'UI' in regions else 0
        r = self.scene.render
        aspect = r.resolution_x * r.pixel_aspect_x / (r.resolution_y * r.pixel_aspect_y)
        width = max(64, win.width - left - right)
        height = max(64, win.height - 96)
        fit = min(width, height * aspect) / min(1.0, aspect)
        zoom = max(.08, min(1.0, .94 * fit / max(win.width, win.height)))
        self.view.view_camera_zoom = 50 * (2 * math.sqrt(zoom) - math.sqrt(2))
        self.view.view_camera_offset = ((right - left) / (4 * zoom * win.width), 0)

    def start(self):
        self.setup_camera()
        self.show()
        self.next_time = time.monotonic() + self.interval
        self.timer = self.wm.event_timer_add(self.interval, window=self.window)

    def show(self):
        self.scene.frame_set(self.current)
        self.space.camera = self.scene.karuselka.rig_camera
        self.area.tag_redraw()

    def advance(self):
        if (self.window.screen != self.screen or self.window.scene != self.scene
                or self.area.type != 'VIEW_3D' or self.area.spaces.active != self.space
                or self.screen.is_animation_playing or _render_busy()):
            return False
        p = self.scene.karuselka
        if not _active(p) or p.token != self.token:
            return False
        now = time.monotonic()
        if now + self.interval * .2 < self.next_time:
            return True
        if self.current >= self.end:
            return False
        self.current += 1
        self.next_time = max(self.next_time + self.interval, now)
        self.show()
        return True

    def close(self):
        if self.timer is not None:
            try:
                self.wm.event_timer_remove(self.timer)
            except (ReferenceError, RuntimeError):
                pass
            self.timer = None
        try:
            if not isinstance(self, _MovieJob):
                self.scene.frame_set(self.frame, subframe=self.subframe)
            if not isinstance(self, _MovieJob) and self.scene.camera != self.camera:
                self.scene.camera = self.camera
        except ReferenceError:
            pass
        try:
            self.space.camera = self.local_camera
            self.space.use_local_camera = self.local
            self.space.overlay.show_overlays = self.overlays
            self.space.show_gizmo = self.gizmos
            self.space.shading.type = self.shading
            self.view.view_perspective = self.perspective
            self.view.view_rotation = self.rotation
            self.view.view_location = self.location
            self.view.view_distance = self.distance
            self.view.view_camera_zoom = self.zoom
            self.view.view_camera_offset = self.offset
            self.area.tag_redraw()
        except ReferenceError:
            pass


def _end_preview(*args):
    global _preview
    current, _preview = _preview, None
    if current is not None:
        current.close()
    if hasattr(bpy.app, "handlers") and _end_preview in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_end_preview)


class KR_OT_preview(Operator):
    bl_idname = "karuselka.preview"
    bl_label = "Preview"
    bl_description = "Play the rig once in Solid view. Stop with Esc, Space or Stop. No files are written"

    @classmethod
    def poll(cls, context):
        return bool(not _export and context.area and context.area.type == 'VIEW_3D' and context.window
                    and (_preview or (_active(context.scene.karuselka)
                         and not context.screen.is_animation_playing and not _render_busy())))

    def execute(self, context):
        global _preview
        if _preview:
            _end_preview()
            return {'FINISHED'}
        p = context.scene.karuselka
        try:
            _check_owner(p)
            if (not _curve(p.pivot) or _last_key(p) > 1048574
                    or p.rig_camera.name not in context.scene.objects):
                raise ValueError("Rebuild the rig first")
            self.session = _preview = _PreviewSession(context)
            bpy.app.handlers.load_pre.append(_end_preview)
            self.session.start()
            context.window_manager.modal_handler_add(self)
            return {'RUNNING_MODAL'}
        except Exception as exc:
            _end_preview()
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}

    def modal(self, context, event):
        if _preview is not self.session:
            return {'FINISHED'}
        if event.type in {'ESC', 'SPACE', 'RIGHTMOUSE'} and event.value == 'PRESS':
            _end_preview()
            return {'FINISHED'}
        if event.type == 'TIMER':
            try:
                if not self.session.advance():
                    _end_preview()
                    return {'FINISHED'}
            except Exception as exc:
                _end_preview()
                self.report({'WARNING'}, str(exc))
                return {'CANCELLED'}
        return {'PASS_THROUGH'}

    def cancel(self, context):
        if _preview is getattr(self, "session", None):
            _end_preview()


_last_movie = ""
_export = None

# Only captured PNGs enter the factory-startup encoder. No project is loaded.
_ENCODE = """
import bpy, sys, os, json
from pathlib import Path
w,h,fps,base,ax,ay,count = json.loads(sys.argv[-1])
s = bpy.context.scene
r = s.render
r.resolution_x, r.resolution_y, r.resolution_percentage = w,h,100
r.pixel_aspect_x, r.pixel_aspect_y = ax,ay
r.fps, r.fps_base = fps,base
s.frame_start, s.frame_end = 1,count
s.view_settings.view_transform = 'Standard'
s.view_settings.look = 'None'
r.use_sequencer = True
editor = s.sequence_editor_create()
strips = editor.strips if hasattr(editor, 'strips') else editor.sequences
strip = strips.new_image('Preview', str(Path.cwd() / 'frame0000001.png'), 1, 1)
for n in range(2,count+1):
    strip.elements.append(f'frame{n:07d}.png')
strip.frame_final_duration = count
if hasattr(r.image_settings,'media_type'):
    r.image_settings.media_type = 'VIDEO'
else:
    r.image_settings.file_format = 'FFMPEG'
r.ffmpeg.format = 'MPEG4'
r.ffmpeg.codec = 'H264'
r.ffmpeg.audio_codec = 'NONE'
r.ffmpeg.constant_rate_factor = 'HIGH'
r.ffmpeg.ffmpeg_preset = 'REALTIME'
r.filepath = str(Path.cwd() / 'encoded')
def progress(scene, *args):
    with open('progress.txt','a') as f:
        print('frame='+str(scene.frame_current),file=f)
bpy.app.handlers.render_write.append(progress)
assert bpy.ops.render.render(animation=True) == {'FINISHED'}
movie, = Path.cwd().glob('encoded*.mp4')
movie.rename('preview.mp4')
"""


def _check_space(folder, width, height, count):
    import shutil
    # Reserve RGB storage, video output and a safety margin.
    required = width * height * 4 * count + 64 * 1024**2
    if shutil.disk_usage(folder).free < required:
        raise ValueError(f"Allow {math.ceil(required / 1024**2)} MiB for preview")


def _signature(scene):
    return (scene.frame_current, scene.frame_subframe, scene.camera, tuple(
        (o.as_pointer(), o.mode, o.hide_viewport, o.data.as_pointer() if o.data else 0,
         tuple(v for row in o.matrix_world for v in row)) for o in scene.objects))


def _watch_edits(scene, graph):
    job = _export
    if job and not job.capturing and scene == job.scene:
        for update in graph.updates:
            if isinstance(update.id, (bpy.types.Mesh, bpy.types.Material, bpy.types.Curve)):
                job.changed = True
                break


class KR_OT_cancel_export(Operator):
    bl_idname = "karuselka.cancel_export"
    bl_label = "Cancel"

    def execute(self, context):
        if _export:
            _export.cancelled = True
        return {'FINISHED'}



class _MovieJob(_PreviewSession):
    def __init__(self, context, path, encoder):
        super().__init__(context)
        self.path = path
        self.encoder = encoder
        self.changed = self.cancelled = self.capturing = False
        self.current = self.encoded = 0
        self.process = self.copy = self.tmp = None
        self.layer = context.view_layer.name

    def begin(self):
        folder = os.path.dirname(self.path)
        os.makedirs(folder, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=folder, prefix=".karuselka-")
        self.movie = os.path.join(self.tmp.name, 'preview.mp4')
        scene = self.copy = self.scene.copy()
        scene.name = "KARUSELKA Preview"
        scene.camera = self.scene.karuselka.rig_camera
        for marker in scene.timeline_markers:
            marker.camera = None
        r = scene.render
        r.use_border = r.use_sequencer = r.use_multiview = r.use_stamp = False
        r.use_file_extension = True
        scale = r.resolution_percentage
        r.resolution_x = max(4, int(r.resolution_x * scale / 200) * 2)
        r.resolution_y = max(4, int(r.resolution_y * scale / 200) * 2)
        r.resolution_percentage = 100
        _apply_output_format(scene, 'PNG')
        r.image_settings.color_mode = 'RGB'
        r.image_settings.color_depth = '8'
        r.image_settings.compression = 10
        _check_space(folder, r.resolution_x, r.resolution_y, self.end)
        self.signature = _signature(self.scene)
        bpy.app.handlers.depsgraph_update_post.append(_watch_edits)
        self.timer = self.wm.event_timer_add(.03, window=self.window)

    def tick(self, context):
        import subprocess
        if (self.window.screen != self.screen or self.changed or self.signature != _signature(self.scene) or self.window.scene != self.scene
                or self.area.type != 'VIEW_3D' or self.area.spaces.active != self.space
                or self.screen.is_animation_playing or _render_busy()
                or self.scene.karuselka.token != self.token):
            raise ValueError("Viewport or rig changed")
        self.area.tag_redraw()
        if self.process:
            status = self.process.poll()
            if status is None:
                try:
                    with open(os.path.join(self.tmp.name, 'progress.txt'), 'rb') as log:
                        for line in log:
                            if line.startswith(b'frame=') and line[6:].strip().isdigit():
                                self.encoded = min(self.end, int(line[6:]))
                except OSError:
                    pass
                return
            if status:
                raise ValueError("Blender encoding failed. Check disk space and H.264 support")
            return self.commit()
        scene = self.copy
        r = scene.render
        if self.current == self.end:
            params = [r.resolution_x, r.resolution_y, r.fps, r.fps_base,
                      r.pixel_aspect_x, r.pixel_aspect_y, self.end]
            self.process = subprocess.Popen([
                self.encoder, '-b', '--factory-startup', '--disable-autoexec', '-noaudio',
                '-t', '4', '--python-exit-code', '1', '--python-expr', _ENCODE, '--', json.dumps(params)],
                cwd=self.tmp.name, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            return
        n = self.current + 1
        self.capturing = True
        try:
            self.window.scene = scene
            self.window.view_layer = scene.view_layers[self.layer]
            self.capture(context, scene, r, n)
        finally:
            self.window.scene = self.scene
            self.window.view_layer = self.scene.view_layers[self.layer]
            self.close_view()
            self.capturing = False

    def close_view(self):
        timer, self.timer = self.timer, None
        try:
            self.close()
        finally:
            self.timer = timer

    def capture(self, context, scene, r, n):
        r.filepath = os.path.join(self.tmp.name, f"frame{n:07d}.png")
        region = next(a for a in self.area.regions if a.type == 'WINDOW')
        with context.temp_override(window=self.window, area=self.area, region=region,
                                   scene=scene, view_layer=scene.view_layers[self.layer]):
            self.setup_camera()
            scene.frame_set(n)
            if self.window.scene != scene or scene.render.filepath != os.path.join(self.tmp.name, f"frame{n:07d}.png"):
                raise ValueError("Capture settings changed")
            result = bpy.ops.render.opengl('EXEC_DEFAULT', write_still=True, view_context=True)
        if 'FINISHED' not in result or not os.path.isfile(r.filepath):
            raise ValueError(f"Unable to capture frame {n}")
        self.current = n

    def commit(self):
        movie, path = self.movie, self.path
        clip = bpy.data.movieclips.load(movie, check_existing=False)
        try:
            if clip.frame_duration != self.end:
                raise ValueError("Incomplete preview")
        finally:
            bpy.data.movieclips.remove(clip)
        stem = os.path.splitext(path)[0]
        for i in range(10000):
            dest = path if not i else f"{stem}_{i:03}.mp4"
            try:
                with open(dest, "xb"):
                    pass
            except FileExistsError:
                continue
            try:
                os.replace(movie, dest)
            except OSError:
                os.unlink(dest)
                raise
            return dest
        raise ValueError("Choose another filename")


def _stop_export(*args):
    global _export
    job, _export = _export, None
    if not job:
        return
    if _watch_edits in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_watch_edits)
    for handlers in (bpy.app.handlers.load_pre, bpy.app.handlers.save_pre):
        if _stop_export in handlers:
            handlers.remove(_stop_export)
    try:
        if job.process and job.process.poll() is None:
            job.process.kill()
            job.process.wait()
        if job.tmp:
            job.tmp.cleanup()
    finally:
        try:
            if job.copy:
                if job.window.scene == job.copy:
                    job.window.scene = job.scene
                    job.window.view_layer = job.scene.view_layers[job.layer]
                job.copy.property_unset("karuselka")
                bpy.data.scenes.remove(job.copy)
        except ReferenceError:
            pass  # File was closed during the export.
        finally:
            job.close()


class KR_OT_save_preview(Operator):
    bl_idname = "karuselka.save_preview"
    bl_label = "Save Preview MP4"
    bl_description = "Export the full Solid camera preview at scene resolution and FPS without overwriting files"
    bl_options = {'INTERNAL'}

    filepath: StringProperty(subtype='FILE_PATH', options={'SKIP_SAVE'})
    filter_glob: StringProperty(default="*.mp4", options={'HIDDEN'})
    check_existing: BoolProperty(default=False, options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        return not _preview and KR_OT_preview.poll(context) and not context.space_data.region_quadviews

    def invoke(self, context, event):
        p = context.scene.karuselka
        folder = p.output
        if not folder or (folder.startswith("//") and not bpy.data.filepath):
            folder = os.path.expanduser("~/Videos")
            if not os.path.isdir(folder):
                folder = os.path.expanduser("~")
        name = _safe_filename(_project_name() or _scope_name(p))
        self.filepath = os.path.join(bpy.path.abspath(folder), name + "_preview.mp4")
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        import tempfile
        source = context.scene
        p = source.karuselka
        try:
            if not self.filepath or not os.path.basename(self.filepath):
                raise ValueError("Choose an MP4 filename")
            _check_owner(p)
            if (not _curve(p.pivot) or _last_key(p) > 1048574
                    or p.rig_camera.name not in source.objects or p.pivot.name not in source.objects):
                raise ValueError("Rebuild the rig first")
            path = bpy.path.ensure_ext(bpy.path.abspath(self.filepath), ".mp4")
            encoder = bpy.app.binary_path
            global _export
            self.job = _export = _MovieJob(context, os.path.abspath(path), encoder)
            bpy.app.handlers.load_pre.append(_stop_export)
            bpy.app.handlers.save_pre.append(_stop_export)
            self.job.begin()
            context.window_manager.modal_handler_add(self)
            return {'RUNNING_MODAL'}
        except Exception as exc:
            self.cancel(context)
            self.report({'WARNING'}, "MP4 preview: " + str(exc))
            return {'CANCELLED'}

    def cancel(self, context):
        if _export is getattr(self, "job", None):
            _stop_export()

    def modal(self, context, event):
        if _export is not self.job:
            return {'CANCELLED'}
        if self.job.cancelled or (event.type == 'ESC' and event.value == 'PRESS'):
            self.cancel(context)
            self.report({'INFO'}, "MP4 preview cancelled")
            return {'CANCELLED'}
        if event.type != 'TIMER':
            return {'PASS_THROUGH'}
        try:
            dest = self.job.tick(context)
            if dest:
                global _last_movie
                _last_movie = dest
                self.cancel(context)
                self.report({'INFO'}, "Saved " + dest)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}
        except Exception as exc:
            self.cancel(context)
            self.report({'WARNING'}, "MP4 preview: " + str(exc))
            return {'CANCELLED'}


class KR_OT_render_turntable(Operator):
    bl_idname = "karuselka.render_turntable"
    bl_label = "Render Turntable"
    bl_description = "Render a temporary scene with the rig camera"

    def execute(self, context):
        global _render_scene
        source = context.scene
        props = source.karuselka
        if _render_scene or _render_busy():
            self.report({'WARNING'}, "Render already running")
            return {'CANCELLED'}
        if (not _active(props) or not _curve(props.pivot) or _last_key(props) > 1048574
                or props.rig_camera.name not in source.objects or props.pivot.name not in source.objects):
            self.report({'WARNING'}, "Create or rebuild the rig first")
            return {'CANCELLED'}
        try:
            _check_owner(props)
            if not props.auto_clip and props.clip_start >= props.clip_end:
                raise ValueError("Invalid clip range")
            _update_rig_placement(props, context)
            scene = _render_scene = source.copy()
            scene.name = "KARUSELKA Render"
            scene.camera = props.rig_camera
            for marker in scene.timeline_markers:
                marker.camera = None
            scene.frame_step = 1
            scene.use_preview_range = False
            scene.render.use_border = False
            scene.render.use_sequencer = False
            self._configure(scene, props)
            if not bpy.app.background:
                bpy.app.handlers.render_complete.append(_render_done)
                bpy.app.handlers.render_cancel.append(_render_done)
            invoke = 'EXEC_DEFAULT' if bpy.app.background else 'INVOKE_DEFAULT'
            status = bpy.ops.render.render(invoke, animation=True, scene=scene.name)
            if 'RUNNING_MODAL' not in status:
                _cleanup_render()
            return {'CANCELLED'} if 'CANCELLED' in status else {'FINISHED'}
        except Exception as exc:
            _cleanup_render()
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}

    def _configure(self, scene, props):
        end_f = turn_end_frame(props.frames, props.rounds)
        scene.frame_start = 1
        scene.frame_end = end_f

        if props.resolution != 'SCENE':
            rx, ry = _RESOLUTIONS[props.resolution]
            scene.render.resolution_x = rx
            scene.render.resolution_y = ry
            scene.render.resolution_percentage = 100
        _apply_samples(scene, props.samples)

        out = props.output or "//turntable/"
        if not out.endswith(("/", "\\")):
            out += "/"
        asset = _project_name() or _scope_name(props)
        scene.render.filepath = out + _safe_filename(asset) + "_turntable"

        _apply_output_format(scene, props.format)

        if not any(o.type == 'LIGHT' for o in scene.objects):
            self.report({'WARNING'}, "No lights in the scene — "
                                     "the render may come out dark")



def _refresh_bounds(context, p):
    context.view_layer.update()
    _, scope, roots = _validate(context, p)
    if roots != {entry.obj for entry in p.roots}:
        raise ValueError("Subject hierarchy changed. Rebuild the rig first")
    neutral = None
    if roots:
        neutral = Matrix.Translation(p.pivot.location) @ p.pivot.matrix_world.inverted()
    if p.get("orbit_profile"):
        bounds, dims, profile, _ = _geometry(context, scope, neutral)
        p["orbit_profile"] = profile
    else:
        bounds, dims = combined_bounds(scope, neutral)
    p["bounds"], p["dims"] = list(bounds), list(dims)
    p.radius = 0
    _update_rig_center(p, context)
    context.view_layer.update()


class KR_OT_reframe_camera(Operator):
    """Refit the orbit to current geometry and output, preserving the viewing angle"""
    bl_idname = "karuselka.reframe_camera"
    bl_label = "Reframe Camera"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(context.scene and _active(context.scene.karuselka))

    def execute(self, context):
        try:
            _refresh_bounds(context, context.scene.karuselka)
        except (RuntimeError, ValueError) as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class KR_OT_match_viewport(Operator):
    """Use view direction and perspective lens, center the subject and fit the full orbit"""
    bl_idname = "karuselka.match_viewport"
    bl_label = "Match Viewport"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(not _export and context.area and context.area.type == 'VIEW_3D'
                    and context.space_data.region_3d)

    def execute(self, context):
        p = context.scene.karuselka
        if p.token and not _active(p):
            self.report({'WARNING'}, "Rebuild the rig first")
            return {'CANCELLED'}
        try:
            azimuth, elevation, lens = _view_angles(context)
            if p.token:
                _refresh_bounds(context, p)
            else:
                _validate(context, p)
        except (RuntimeError, ValueError) as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        p.start_angle = azimuth
        p.use_elevation = True
        p.elevation = elevation
        p.radius = 0
        if lens is not None:
            p.lens = lens
        if not p.token:
            return bpy.ops.karuselka.create_rig()
        context.scene.frame_set(1)
        return {'FINISHED'}


class KR_OT_shot_preset(Operator):
    """Apply a built-in shot setup to the rig (or pre-configure it)."""
    bl_idname = "karuselka.shot_preset"
    bl_label = "Shot Preset"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(
        name="Preset",
        items=[(key, _BUILTIN_SHOT_LABELS[key],
                f"Azimuth {az}°, elevation {el}°")
               for key, (az, el, _) in _BUILTIN_SHOT_PRESETS.items()],
        default='THREE_QUARTER',
    )

    def execute(self, context):
        props = context.scene.karuselka
        az, el, _ = _BUILTIN_SHOT_PRESETS[self.preset]
        props.use_elevation = True
        props.start_angle = math.radians(az)
        props.elevation = math.radians(el)
        self.report({'INFO'}, "Shot preset: "
                    + _BUILTIN_SHOT_LABELS[self.preset])
        return {'FINISHED'}


class KR_OT_user_preset_apply(Operator):
    """Apply a .json shot preset from the preferences folder."""
    bl_idname = "karuselka.user_preset_apply"
    bl_label = "Apply Preset"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(context.scene.karuselka.user_preset)

    def execute(self, context):
        props = context.scene.karuselka
        filepath = props.user_preset
        if not filepath or not os.path.isfile(filepath):
            self.report({'ERROR'}, "No valid preset selected")
            return {'CANCELLED'}
        try:
            with open(filepath, encoding="utf-8") as fh:
                manifest = json.load(fh)
        except (OSError, ValueError) as ex:
            self.report({'ERROR'}, f"Bad preset file: {ex}")
            return {'CANCELLED'}
        preset = manifest.get("preset") if isinstance(manifest, dict) else None
        if not isinstance(preset, dict) or not preset:
            self.report({'ERROR'}, "No preset data in the file")
            return {'CANCELLED'}
        try:
            _apply_shot_preset_values(props, preset)
        except (ValueError, TypeError, OverflowError) as exc:
            self.report({'WARNING'}, f"Invalid preset: {exc}")
            return {'CANCELLED'}
        _clear_user_preset_cache()
        self.report({'INFO'}, "Preset applied: "
                    + os.path.basename(filepath))
        return {'FINISHED'}


class KR_OT_preset_save(Operator):
    """Save the current rig settings as a .json shot preset."""
    bl_idname = "karuselka.preset_save"
    bl_label = "Save Preset"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        prefs = _preferences(context)
        if prefs is None or not getattr(prefs, "presets_folder", ""):
            return False
        return bool(context.scene.karuselka.user_preset_name.strip())

    def execute(self, context):
        props = context.scene.karuselka
        folder = _folder(context)
        name = props.user_preset_name.strip()
        preset = {
            "mode": props.mode,
            "auto_clip": props.auto_clip, "seamless": props.seamless,
            "clip_start": props.clip_start, "clip_end": props.clip_end,
            "center": props.center,
            "start_angle": round(math.degrees(props.start_angle), 3),
            "radius": props.radius,
            "margin": props.margin,
            "height": props.height,
            "use_elevation": props.use_elevation,
            "elevation": math.degrees(props.elevation),
            "padding": props.padding,
            "optical_center": props.optical_center,
            "direction": props.direction,
            "rounds": props.rounds,
            "frames": props.frames,
            "lens": props.lens,
            "use_dof": props.use_dof,
        }
        try:
            author = getpass.getuser()
        except Exception:
            author = ""
        manifest = {
            "version": 1,
            "app": "KARUSELKA 1.5.5",
            "author": author,
            "created": datetime.datetime.now().isoformat(timespec="seconds"),
            "preset": preset,
        }
        filepath = os.path.join(folder, _safe_filename(name) + ".json")
        overwritten = os.path.isfile(filepath)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder,
                                             delete=False) as fh:
                tmp = fh.name
                json.dump(manifest, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, filepath)
        except OSError as exc:
            self.report({'WARNING'}, f"Cannot save preset: {exc}")
            return {'CANCELLED'}
        finally:
            if tmp and os.path.exists(tmp):
                try:
                    os.unlink(tmp)
                except OSError as exc:
                    self.report({'WARNING'}, str(exc))
        props.user_preset_name = ""
        _clear_user_preset_cache()
        self.report({'INFO'}, "Saved: " + os.path.basename(filepath)
                    + (" (overwritten)" if overwritten else ""))
        return {'FINISHED'}


# ---------------------------------------------------------------------------
#  Panel
# ---------------------------------------------------------------------------

class KR_PT_main_panel(Panel):
    bl_label = "KARUSELKA"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KARUSELKA"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        p = scene.karuselka
        active = _active(p)
        frames = turn_end_frame(p.frames, p.rounds)
        fps = scene.render.fps / scene.render.fps_base
        if _export:
            j = _export
            pct = min(99, int((90 * j.current + 10 * j.encoded) / j.end))
            title = "Encoding MP4" if j.process else f"Capture {j.current} / {j.end}"
            if hasattr(layout, "progress"):
                layout.progress(factor=pct / 100, text=f"{title}   {pct}%")
            else:
                layout.label(text=f"{title}   {pct}%")
            layout.operator("karuselka.cancel_export", text="Cancel  (Esc)", icon='CANCEL')
            return
        if _preview:
            layout.label(text=f"Preview  {_preview.current} / {_preview.end}", icon='PLAY')
            layout.operator("karuselka.preview", text="Stop Preview", icon='PAUSE')
            layout.label(text="Esc / Space to stop")
            return
        if p.token and not active:
            layout.label(text="Rig needs rebuild", icon='ERROR')
        else:
            layout.label(text="Rig active" if active else "No rig",
                         icon='CHECKMARK' if active else 'CAMERA_DATA')
        auto = layout.column(align=True)
        auto.row().prop(p, "strategy", expand=True)
        auto.prop(p, "duration")
        button = auto.row()
        button.scale_y = 1.35
        button.operator("karuselka.auto_turntable", icon='CAMERA_DATA')
        layout.row().prop(p, "mode", expand=True)
        row = layout.row(align=True)
        row.operator("karuselka.create_rig", text="Rebuild Rig" if p.token else "Create Rig",
                     icon='FILE_REFRESH' if p.token else 'ADD')
        remove = row.row(align=True)
        remove.enabled = bool(p.token)
        remove.operator("karuselka.remove_rig", text="Remove", icon='X')
        render = layout.row(align=True)
        render.enabled = active
        render.operator("karuselka.preview", icon='PLAY')
        render.operator("karuselka.render_turntable", text="Render", icon='RENDER_ANIMATION')
        layout.operator("karuselka.save_preview", icon='FILE_MOVIE')
        if _last_movie:
            layout.operator("wm.path_open", text="Open Folder", icon='FILE_FOLDER').filepath = os.path.dirname(_last_movie)
        layout.label(text=f"{frames} frames  ·  {frames / fps:.2f} s  ·  {fps:.4g} fps")


class _Section:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KARUSELKA"
    bl_parent_id = "KR_PT_main_panel"

    @classmethod
    def poll(cls, context):
        return _preview is None and _export is None

    def fields(self):
        col = self.layout.column(align=True)
        col.use_property_split = True
        col.use_property_decorate = False
        return col


class KR_PT_subject(_Section, Panel):
    bl_label = "Subject"

    def draw(self, context):
        p = context.scene.karuselka
        col = self.fields()
        target = col.row()
        target.enabled = not p.collection
        target.prop(p, "target")
        col.prop(p, "collection")
        if p.subjects and not p.collection and p.target == p.built_target:
            self.layout.label(text=f"Auto selection: {len(p.subjects)}")
        col.prop(p, "center")


class KR_PT_camera(_Section, Panel):
    bl_label = "Camera"

    def draw(self, context):
        p = context.scene.karuselka
        col = self.fields()
        col.prop(p, "camera", text="Template")
        col.prop(p, "lens")
        col.prop(p, "start_angle", text="Azimuth")
        col.prop(p, "elevation" if p.use_elevation else "height")
        col.prop(p, "radius")
        if not p.radius:
            col.prop(p, "padding")
        optical = col.row()
        optical.enabled = p.center == 'BOUNDS'
        optical.prop(p, "optical_center")
        buttons = self.layout.column(align=True)
        buttons.operator("karuselka.match_viewport")
        buttons.operator("karuselka.reframe_camera")


class KR_PT_animation(_Section, Panel):
    bl_label = "Animation"

    def draw(self, context):
        p = context.scene.karuselka
        col = self.fields()
        col.prop(p, "frames")
        col.prop(p, "rounds")
        col.row(align=True).prop(p, "direction", text="Direction", expand=True)
        col.prop(p, "seamless")


class KR_PT_shots(_Section, Panel):
    bl_label = "Shot Presets"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        p = context.scene.karuselka
        for index, key in enumerate(_BUILTIN_SHOT_ORDER):
            if index % 3 == 0:
                grid = self.layout.row(align=True)
            grid.operator("karuselka.shot_preset",
                          text=_BUILTIN_SHOT_LABELS[key]).preset = key
        self.layout.separator()
        if not _folder(context):
            self.layout.label(text="Set folder in Preferences", icon='INFO')
            return
        col = self.layout.column(align=True)
        col.prop(p, "user_preset", text="")
        col.operator("karuselka.user_preset_apply", icon='CHECKMARK')
        col.separator()
        col.prop(p, "user_preset_name")
        col.operator("karuselka.preset_save", icon='EXPORT')


class KR_PT_output(_Section, Panel):
    bl_label = "Output"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        p = context.scene.karuselka
        col = self.fields()
        col.prop(p, "resolution")
        col.prop(p, "samples")
        col.prop(p, "format")
        self.layout.prop(p, "output", text="")


class KR_PT_advanced(_Section, Panel):
    bl_label = "Advanced"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        p = context.scene.karuselka
        col = self.fields()
        col.prop(p, "use_elevation")
        margin = col.row()
        margin.enabled = not p.radius and not (p.get("orbit_profile") and p.use_elevation and p.center == "BOUNDS")
        margin.prop(p, "margin")
        col.prop(p, "use_dof")
        col.prop(p, "keep_settings")
        col.prop(p, "auto_clip")
        if not p.auto_clip:
            col.prop(p, "clip_start")
            col.prop(p, "clip_end")
        elif _active(p):
            data = p.rig_camera.data
            self.layout.label(text=f"Clip range  {data.clip_start:.4g} – {data.clip_end:.4g}")


#  Registration
# ---------------------------------------------------------------------------

classes = (
    KR_Preferences,
    KR_Root,
    KR_SceneSettings,
    KR_OT_auto_turntable,
    KR_OT_create_rig,
    KR_OT_remove_rig,
    KR_OT_preview,
    KR_OT_cancel_export,
    KR_OT_save_preview,
    KR_OT_render_turntable,
    KR_OT_match_viewport,
    KR_OT_reframe_camera,
    KR_OT_shot_preset,
    KR_OT_user_preset_apply,
    KR_OT_preset_save,
    KR_PT_main_panel,
    KR_PT_subject,
    KR_PT_camera,
    KR_PT_animation,
    KR_PT_shots,
    KR_PT_output,
    KR_PT_advanced,
)


def register():
    if hasattr(bpy.types.Scene, "karuselka"):
        raise RuntimeError("Disable the other KARUSELKA package first")
    registered = []
    try:
        for cls in classes:
            bpy.utils.register_class(cls)
            registered.append(cls)
        bpy.types.Scene.karuselka = PointerProperty(type=KR_SceneSettings)
    except Exception:
        for cls in reversed(registered):
            bpy.utils.unregister_class(cls)
        raise


def unregister():
    _stop_export()
    _end_preview()
    if _render_scene:
        _cleanup_render()
    if hasattr(bpy.types.Scene, "karuselka"):
        del bpy.types.Scene.karuselka
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
