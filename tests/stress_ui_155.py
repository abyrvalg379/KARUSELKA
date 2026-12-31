"""Stress test: heavy asymmetric assembly, signature cost, full MP4 export.

Run in a disposable GUI Blender window:
  blender --factory-startup --python tests/stress_ui_155.py
Writes stress155.log next to the project out folder.
"""
import sys
import tempfile
import time
import traceback
from pathlib import Path
import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension as k

out_dir = Path(tempfile.gettempdir())
log = out_dir / 'stress155.log'
log.write_text('START\n')
MOVIE = out_dir / 'stress155.mp4'
if MOVIE.exists():
    MOVIE.unlink()


def note(msg):
    with log.open("a") as stream:
        print(msg, file=stream)


def build_scene():
    """~3000 objects along an asymmetric boom + instanced clusters."""
    scene = bpy.context.scene
    mesh = bpy.data.meshes.new("cube")
    import bmesh
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=3, use_grid_fill=True)
    bm.to_mesh(mesh)
    bm.free()
    root = bpy.data.collections.new("StressAssembly")
    scene.collection.children.link(root)
    state = {"previous": None}
    for i in range(3000):
        t = i / 2999.0
        obj = bpy.data.objects.new(f"part_{i:04d}", mesh)
        # Asymmetric: long boom along +X, sagging, cross beams, tapering clusters
        obj.location = (t * 24.0, 2.0 * (t - 0.5) ** 3 * 8, 0.4 * (i % 7) - 1.2)
        obj.rotation_euler = (0.1 * (i % 5), 0.2 * (i % 3), t * 0.5)
        s = 0.05 + 0.12 * (1.0 - t) + 0.02 * (i % 4)
        obj.scale = (s * 3.0, s, s)
        root.objects.link(obj)
        if i % 500 == 499:
            state["previous"] = obj
    # Instanced cluster through array modifier (exercises _geometry instances)
    if state["previous"]:
        mod = state["previous"].modifiers.new("inst", 'ARRAY')
        mod.count = 24
        mod.use_relative_offset = False
        mod.use_constant_offset = True
        mod.constant_offset_displace = (0.0, 0.35, 0.0)
    scene.render.resolution_x, scene.render.resolution_y = 960, 540
    scene.render.resolution_percentage = 100
    return root


def steps():
    k.register()
    window = bpy.context.window
    scene = window.scene
    area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')

    note("building scene...")
    t0 = time.monotonic()
    coll = build_scene()
    note(f"scene built in {time.monotonic() - t0:.1f}s, objects={len(scene.objects)}")

    scene.karuselka.collection = coll
    yield .5

    # Auto Turntable exercises _geometry + _best_view on the heavy scope
    t0 = time.monotonic()
    with bpy.context.temp_override(area=area, region=region):
        result = bpy.ops.karuselka.auto_turntable()
    note(f"auto_turntable {result} in {time.monotonic() - t0:.2f}s "
         f"(geometry+best view+build)")
    yield .3

    # Signature cost on this scene
    p = scene.karuselka
    samples = []
    for _ in range(50):
        t0 = time.monotonic()
        k._signature(scene)
        samples.append((time.monotonic() - t0) * 1000)
    note(f"signature avg {sum(samples)/len(samples):.2f} ms "
         f"max {max(samples):.2f} ms over 50 calls, "
         f"{len(scene.objects)} objects")

    # Full MP4 export
    t0 = time.monotonic()
    with bpy.context.temp_override(area=area, region=region):
        result = bpy.ops.karuselka.save_preview(filepath=str(MOVIE))
    assert result == {'RUNNING_MODAL'}, result
    samples = []
    last = (time.monotonic(), 0)
    while k._export:
        now = time.monotonic()
        if now - last[0] > 0.25:
            samples.append((round(now - t0, 2), k._export.current,
                            k._export.encoded))
            last = (now, k._export.current)
        yield .05
    wall = time.monotonic() - t0
    note(f"export wall {wall:.1f}s for {p.frames} frames "
         f"({wall / max(1, p.frames) * 1000:.0f} ms/frame)")
    note("timeline samples (s, capture, encoded): " + str(samples[:6]) +
         " ... " + str(samples[-4:]))
    note(f"movie exists={MOVIE.exists()} size={MOVIE.stat().st_size if MOVIE.exists() else 0}")
    assert MOVIE.exists(), "no movie"
    clip = bpy.data.movieclips.load(str(MOVIE), check_existing=False)
    note(f"clip duration={clip.frame_duration} frames param={p.frames}")
    assert clip.frame_duration == p.frames
    bpy.data.movieclips.remove(clip)
    # Scene hygiene after export
    assert len(bpy.data.scenes) == 1, [s.name for s in bpy.data.scenes]
    assert not bpy.data.movieclips
    assert k._stop_export not in bpy.app.handlers.save_pre
    assert k._stop_export not in bpy.app.handlers.load_pre
    assert k._watch_edits not in bpy.app.handlers.depsgraph_update_post
    with bpy.context.temp_override(area=area, region=region):
        assert bpy.ops.karuselka.remove_rig() == {'FINISHED'}
    note("PASS")


steps_iter = steps()


def tick():
    try:
        return next(steps_iter)
    except StopIteration:
        pass
    except Exception:
        note(traceback.format_exc())
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(tick, first_interval=.5)
