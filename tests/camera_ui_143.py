import sys, traceback, math
from pathlib import Path
import bpy
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view
if '--factory-startup' not in sys.argv or '--camera-qa' not in sys.argv:
    raise RuntimeError("Run only in an isolated factory process with -- --camera-qa")
sys.dont_write_bytecode=True
log = Path(__file__).resolve().parents[3] / 'camera143.log'
log.write_text('START\n')
def note(x):
    with log.open("a") as out:
        print(x,file=out)
def tick():
    try:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        import extension as k
        k.register()
        area=next(a for a in bpy.context.screen.areas if a.type=='VIEW_3D')
        region=next(r for r in area.regions if r.type=='UI')
        with bpy.context.temp_override(area=area,region=region):
            space=area.spaces.active
            rv=space.region_3d
            s=bpy.context.scene
            t=bpy.context.active_object
            p=s.karuselka
            t.location=(12,-8,3)
            t.scale=(3,1,1.5)
            ops=bpy.ops.karuselka
            def check(direction):
                bpy.context.view_layer.update()
                offset=(s.camera.matrix_world.translation-p.pivot.location).normalized()
                look=s.camera.matrix_world.to_quaternion()@Vector((0,0,-1))
                assert offset.dot(direction)>.99999 and look.dot(-offset)>.99999,(offset,direction,look)
            assert ops.create_rig()=={'FINISHED'}
            check(Vector((.6830127,-.6830127,.258819)))
            assert p.padding==8
            note('DEFAULT PASS')
            ops.remove_rig()
            for mode in ('CAMERA_ORBIT','OBJECT_SPIN'):
                p.mode=mode
                direction=Vector((.37,-.81,.49)).normalized()
                rv.view_perspective='PERSP'
                rv.view_rotation=(-direction).to_track_quat('-Z','Y')
                space.lens=72
                assert ops.match_viewport()=={'FINISHED'}
                check(direction)
                assert abs(s.camera.data.lens-72)<.01
                for preset in ('SIDE','TOP','HERO','FRONT','THREE_QUARTER'):
                    ops.shot_preset(preset=preset)
                    s.frame_set(1)
                    az,el,_=k._BUILTIN_SHOT_PRESETS[preset]
                    a,b=math.radians(az),math.radians(el)
                    check(Vector((math.cos(a)*math.cos(b),math.sin(a)*math.cos(b),math.sin(b))))
                s.frame_set(67)
                rv.view_perspective='ORTHO'
                rv.view_rotation=(-direction).to_track_quat('-Z','Y')
                assert ops.match_viewport()=={'FINISHED'}
                assert s.frame_current==1 and p.lens==72
                check(direction)
                s.frame_set(37)
                p.radius=1
                t.scale.x*=2
                t.location.x+=4
                pivot=p.pivot
                for x,y in [(1920,1080),(1080,1920),(2048,858)]:
                    s.render.resolution_x,s.render.resolution_y=x,y
                    s.frame_set(37)
                    assert ops.reframe_camera()=={'FINISHED'}
                    assert p.pivot==pivot and s.frame_current==37 and p.radius==0
                    assert (pivot.location-t.location).length<.001,(pivot.location,t.location)
                    for frame in range(1,121):
                        s.frame_set(frame)
                        for corner in t.bound_box:
                            q=world_to_camera_view(s,s.camera,t.matrix_world@Vector(corner))
                            assert .0799<=q.x<=.9201 and .0799<=q.y<=.9201,(frame,q)
                note(mode+' PASS')
                ops.remove_rig()
        k.unregister()
        note('ALL PASS')
    except Exception:
        note(traceback.format_exc())
    bpy.ops.wm.quit_blender()
bpy.app.timers.register(tick,first_interval=1)
