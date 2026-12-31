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
log = out / 'rc155.log'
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
    for i,mode in enumerate(('CAMERA_ORBIT','OBJECT_SPIN')):
        p.mode=mode
        assert ops.auto_turntable()=={'FINISHED'}
        scene.camera=camera
        scene.frame_step=3
        scene.frame_set(53,subframe=.25)
        scene.render.resolution_x=1280 if not i else 641
        scene.render.resolution_y=720 if not i else 361
        scene.render.resolution_percentage=100
        yield .2
        before=state()
        if not i:
            snap('ready155')
            click(region.x+105,region.y+region.height-217)
            yield .9
            picker=next(w for w in bpy.context.window_manager.windows if w!=window)
            assert any(a.type=='FILE_BROWSER' for a in picker.screen.areas)
            for value in ('PRESS','RELEASE'):
                picker.event_simulate(type='ESC',value=value)
            yield .6
            assert len(bpy.context.window_manager.windows)==1 and before==state()
            note("File picker cancel PASS")
        path=out/('RC155'+bpy.app.version_string[:3]+'.mp4')
        with bpy.context.temp_override(area=area,region=region):
            if not i:
                assert ops.save_preview(filepath="")=={'CANCELLED'}
            result=ops.save_preview(filepath=str(path))
            note((mode,result))
            assert result=={'RUNNING_MODAL'}
        counts=[]
        while k._export:
            if len(counts)==12 and not i:
                snap("progress155")
            counts.append(k._export.current)
            yield .08
        note((len(counts),counts[:4],counts[-4:]))
        assert len(set(counts))>4 and path.exists()
        if not i:
            for encode in (False,True):
                cancel=out/'cancel155.mp4'
                with bpy.context.temp_override(area=area,region=region):
                    assert ops.save_preview(filepath=str(cancel))=={'RUNNING_MODAL'}
                while k._export and (not k._export.process if encode else k._export.current<4):
                    yield .01
                assert k._export
                for value in ('PRESS','RELEASE'):
                    window.event_simulate(type='ESC',value=value)
                yield .4
                assert not k._export and not cancel.exists() and before==state()
                note(('ESC PASS',encode))
        yield .2
        assert before==state(),(before,state())
        assert k._stop_export not in bpy.app.handlers.save_pre
        assert k._stop_export not in bpy.app.handlers.load_pre
        assert len(bpy.data.scenes)==1 and not bpy.data.movieclips
        if not i:
            snap('saved155')
            for reason in ('button','edit','switch','save_pre'):
                with bpy.context.temp_override(area=area,region=region):
                    assert ops.save_preview(filepath=str(cancel))=={'RUNNING_MODAL'}
                yield .3
                assert k._export
                if reason=='button':
                    click(region.x+90,region.y+region.height-73)
                elif reason=='edit':
                    obj=p.target or bpy.context.active_object
                    x=obj.location.x
                    obj.location.x+=1
                    bpy.context.view_layer.update()
                elif reason=='switch':
                    other=bpy.data.scenes.new("test_switch")
                    window.scene=other
                else:
                    for fn in list(bpy.app.handlers.save_pre):
                        if fn==k._stop_export: fn(None)
                yield .45
                if reason=='switch':
                    assert window.scene==other
                    window.scene=scene
                    bpy.data.scenes.remove(other)
                if reason=='edit':
                    assert abs(obj.location.x-x-1)<.001
                    obj.location.x=x
                note((reason,k._export is None))
                assert not k._export and not cancel.exists()
            try:
                k._check_space(str(out),65536,65536,999999)
                assert False
            except ValueError: note("space PASS")
        assert ops.remove_rig()=={'FINISHED'}
    note('PASS')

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
