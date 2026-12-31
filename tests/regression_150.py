"""Additional Auto Turntable checks. Run with --factory-startup."""
from pathlib import Path
import math
import sys
import bpy
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension as k
k.register()
s = bpy.context.scene
p = s.karuselka
t = bpy.context.active_object
auto = bpy.ops.karuselka.auto_turntable
remove = bpy.ops.karuselka.remove_rig
ok = {'FINISHED'}
s.render.fps = 30
s.render.fps_base = 1.001
assert p.strategy == 'AUTO'
t.location = (10, -3, 5)
def check():
    assert s.frame_current == 1 and s.frame_end == 150
    assert k._curve(p.pivot).keyframe_points[-1].co.x == 151
    margin = 1
    for frame in range(1,151):
        s.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        for item in graph.object_instances:
            ob = item.object
            if ob.type != 'MESH' or not item.show_self:
                continue
            for vertex in ob.data.vertices:
                x,y,z = world_to_camera_view(s,s.camera,item.matrix_world @ vertex.co)
                margin = min(margin,x,y,1-x,1-y)
                assert z > s.camera.data.clip_start and z < s.camera.data.clip_end
    assert margin >= .0799, margin
    print('FIT', s.render.resolution_x, p.mode, round(math.degrees(p.start_angle)),round(math.degrees(p.elevation)),margin)

for x,y,scale in [(1920,1080,(5,1,.6)),(1080,1920,(1,1,6)),(2048,858,(3,4,.2))]:
    t.scale = scale
    s.render.resolution_x,s.render.resolution_y=x,y
    assert auto()==ok
    angles=p.start_angle,p.elevation
    check()
    assert auto()==ok and angles==(p.start_angle,p.elevation)
    assert remove()==ok
t.scale=(1,1,1)
s.render.resolution_x,s.render.resolution_y=1920,1080
mod=t.modifiers.new('Array','ARRAY')
mod.count=3
bpy.ops.mesh.primitive_cube_add(size=.7,location=(7,2,6))
second=bpy.context.active_object
t.select_set(True)
assert auto()==ok and len(p.subjects)==2
check()
assert remove()==ok
parent=bpy.data.objects.new('Assembly',None)
s.collection.objects.link(parent)
t.parent=second.parent=parent
bpy.ops.object.select_all(action='DESELECT')
parent.select_set(True)
bpy.context.view_layer.objects.active=parent
p.mode='OBJECT_SPIN'
assert auto()==ok and len(p.subjects)==3
check()
assert auto()==ok
assert remove()==ok and parent.parent is None
p.mode='CAMERA_ORBIT'
collection=bpy.data.collections.new('Parts')
collection.objects.link(t)
collection.objects.link(second)
inst=bpy.data.objects.new('Instance',None)
inst.instance_type='COLLECTION'
inst.instance_collection=collection
s.collection.objects.link(inst)
s.collection.objects.unlink(parent)
for ob in (t,second):
    ob.parent=None
    for coll in list(ob.users_collection):
        if coll!=collection:
            coll.objects.unlink(ob)
inst.select_set(True)
bpy.context.view_layer.objects.active=inst
assert auto()==ok
check()
original=p.pivot
bpy.ops.object.select_all(action='DESELECT')
empty=bpy.data.objects.new('Nothing',None)
s.collection.objects.link(empty)
empty.select_set(True)
bpy.context.view_layer.objects.active=empty
assert auto()=={'CANCELLED'} and p.pivot==original and k._active(p)
assert remove()==ok
k.unregister()
print('AUTO PASS')
