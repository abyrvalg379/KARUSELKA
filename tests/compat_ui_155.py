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
log = out / 'older155.log'
log.write_text('START\n')
def note(msg):
    with log.open("a") as stream:
        print(msg, file=stream)

def run():
    k.register()
    window=bpy.context.window
    area=next(a for a in window.screen.areas if a.type=='VIEW_3D')
    region=next(r for r in area.regions if r.type=='WINDOW')
    scene=window.scene
    scene.render.resolution_x=480
    scene.render.resolution_y=270
    p=scene.karuselka
    p.frames=24
    with bpy.context.temp_override(area=area,region=region):
        assert bpy.ops.karuselka.create_rig()=={'FINISHED'}
        dest=out/('older155'+bpy.app.version_string[:3]+'.mp4')
        assert bpy.ops.karuselka.save_preview(filepath=str(dest))=={'RUNNING_MODAL'}
    while k._export:
        yield .08
    assert k._last_movie and Path(k._last_movie).is_file()
    assert bpy.ops.karuselka.remove_rig()=={'FINISHED'}
    note(('PASS',bpy.app.version_string,k._last_movie))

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
