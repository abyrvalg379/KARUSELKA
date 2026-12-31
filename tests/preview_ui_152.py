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
log = out / 'preview152.log'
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
    import time
    # Use the same asymmetric crane fixture as the optical regression.
    source=Path(__file__).with_name("optical_151.py").read_text(encoding="utf-8")
    import bmesh, math
    from mathutils import Matrix, Vector
    fixture=dict(bpy=bpy,bmesh=bmesh,math=math,Matrix=Matrix,Vector=Vector)
    exec(source[source.index('t = bpy.context.active_object'):source.index('points=np.ones')],fixture)
    scene=bpy.context.scene
    p=scene.karuselka
    space=area.spaces.active
    rv=space.region_3d
    camera=scene.camera
    ops=bpy.ops.karuselka
    frames=[]
    def track(s,*args):
        if k._preview is not None:
            frames.append(s.frame_current)
    bpy.app.handlers.frame_change_post.append(track)
    def state():
        return (scene.frame_current,round(scene.frame_subframe,4),scene.camera,
                scene.frame_start,scene.frame_end,scene.frame_step,scene.render.filepath,
                space.camera,space.use_local_camera,space.show_gizmo,space.overlay.show_overlays,
                space.shading.type,rv.view_perspective,tuple(rv.view_camera_offset),
                rv.view_camera_zoom,tuple(round(a,5) for a in rv.view_rotation),tuple(rv.view_location),rv.view_distance)
    for i,stop in enumerate(('FULL','ESC','BUTTON','SPACE','FULL')):
        p.mode='CAMERA_ORBIT' if i==0 else 'OBJECT_SPIN'
        assert ops.auto_turntable()=={'FINISHED'}
        scene.camera=camera
        scene.frame_step=3
        scene.frame_set(53,subframe=.25)
        rv.view_perspective='CAMERA' if i==1 else ('PERSP' if i!=4 else 'ORTHO')
        rv.view_camera_offset=(.08,.04)
        rv.view_camera_zoom=14
        yield .2
        if not i:
            snap('ready152')
        before=state()
        frames.clear()
        start=time.monotonic()
        if not i:
            click(region.x+75,region.y+region.height-192)
        else:
            with bpy.context.temp_override(area=area,region=region):
                result=ops.preview('INVOKE_DEFAULT')
            note(('START',stop,result))
            assert result=={'RUNNING_MODAL'}
        yield .4
        assert space.camera==p.rig_camera and rv.view_perspective=='CAMERA'
        assert not space.show_gizmo and not space.overlay.show_overlays
        if i==0:
            snap('playing152')
        if stop in ('ESC','SPACE'):
            for value in ('PRESS','RELEASE'):
                window.event_simulate(type=stop,value=value)
        if stop=='BUTTON':
            click(region.x+105,region.y+region.height-73)
        while k._preview is not None:
            assert time.monotonic()-start<9
            yield .05
        elapsed=time.monotonic()-start
        note((stop,round(elapsed,2),len(frames),frames[:3],frames[-3:]))
        if stop=='FULL':
            assert frames==list(range(1,121)),frames
        else:
            assert elapsed<2
        yield .2
        assert before==state(),(before,state())
        assert k._end_preview not in bpy.app.handlers.load_pre
        assert ops.remove_rig()=={'FINISHED'}
    bpy.app.handlers.frame_change_post.remove(track)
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
