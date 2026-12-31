"""Run in a disposable Blender window with --factory-startup --enable-event-simulate."""
import sys
import traceback
from pathlib import Path
import bpy

if '--factory-startup' not in sys.argv or '--panel-qa' not in sys.argv:
    raise RuntimeError("Requires isolated factory window and -- --panel-qa")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension as k

out = Path(__file__).resolve().parents[3]
log = out / 'auto150.log'
log.write_text('START\n')
def note(msg):
    with log.open("a") as stream:
        print(msg, file=stream)

def run():
    seen = set()
    def trace(cls):
        draw = cls.draw
        def wrapped(self, context):
            draw(self, context)
            seen.add(cls.bl_label)
        cls.draw = wrapped
    for cls in k.classes:
        if issubclass(cls, bpy.types.Panel):
            trace(cls)
    k.register()
    window = bpy.context.window
    def click(x, y):
        for kind, value in [('MOUSEMOVE','NOTHING'),('LEFTMOUSE','PRESS'),('LEFTMOUSE','RELEASE')]:
            window.event_simulate(type=kind, value=value, x=x, y=y)
    click(230, 350)
    yield .4
    area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'UI')
    area.spaces.active.show_region_ui = True
    yield .6
    region.active_panel_category = 'KARUSELKA'
    area.tag_redraw()
    yield .6
    def snap(name):
        with bpy.context.temp_override(area=area, region=region):
            bpy.ops.screen.screenshot_area(filepath=str(out / (name + '.png')))
    note((area.width, area.height, region.x,region.y,region.width,region.height,region.active_panel_category))
    from mathutils import Vector
    scene = bpy.context.scene
    p = scene.karuselka
    t = bpy.context.active_object
    t.scale = (4,1,.6)
    assert p.strategy == 'AUTO'
    with bpy.context.temp_override(area=area,region=region):
        assert bpy.ops.karuselka.auto_turntable() == {'FINISHED'}
    yield .45
    rv = area.spaces.active.region_3d
    assert rv.view_perspective == 'CAMERA'
    note(('Best Angle', p.start_angle, p.elevation))
    snap('best150')
    p.strategy = 'VIEW'
    for mode in ('CAMERA_ORBIT','OBJECT_SPIN'):
        p.mode = mode
        for projection in ('PERSP','ORTHO','CAMERA'):
            if projection != 'CAMERA':
                rv.view_perspective = projection
                direction = Vector((.24,-.84,.49)).normalized()
                rv.view_rotation = (-direction).to_track_quat('-Z','Y')
                area.spaces.active.lens = 72
            yield .3
            with bpy.context.temp_override(area=area,region=region):
                assert bpy.ops.karuselka.auto_turntable() == {'FINISHED'}
            yield .25
            delta = (scene.camera.matrix_world.translation - p.pivot.location).normalized()
            assert delta.dot(direction) > .99999, (delta,direction)
            assert p.lens==72 and rv.view_perspective=='CAMERA'
            note((mode,projection,'PASS'))
    snap('view150')
    assert bpy.ops.karuselka.remove_rig() == {'FINISHED'}
    k.unregister()
    note("PASS")

steps = run()
def tick():
    try:
        return next(steps)
    except StopIteration:
        pass
    except Exception:
        note(traceback.format_exc())
    bpy.ops.wm.quit_blender()

bpy.app.timers.register(tick, first_interval=.7)
