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
log = out / 'panel144.log'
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
    snap('default144')
    assert bpy.ops.karuselka.create_rig() == {'FINISHED'}
    yield .4
    snap('active144')
    note(sorted(seen))
    assert seen == {'KARUSELKA','Subject','Camera','Animation'}
    for dy in [272,297,322]:
        click(region.x+33, region.y+region.height-dy)
        yield .45
    seen.clear()
    area.tag_redraw()
    yield .4
    note(('closed',sorted(seen)))
    assert seen == {'KARUSELKA'}
    for dy in [397,372,347]:
        click(region.x+33, region.y+region.height-dy)
        yield .45
    snap('expanded144')
    note(sorted(seen))
    assert seen == {'KARUSELKA','Shot Presets','Output','Advanced'}
    p = bpy.context.scene.karuselka
    p.auto_clip = False
    p.use_elevation = False
    p.radius = 5
    p.mode = 'OBJECT_SPIN'
    area.tag_redraw()
    yield .4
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
