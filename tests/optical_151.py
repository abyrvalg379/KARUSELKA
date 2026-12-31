"""Optical Center regression. Use a disposable Blender --factory-startup --background process."""
import math
import sys
from pathlib import Path
import bpy
import bmesh
import numpy as np
from mathutils import Matrix, Vector

if not bpy.app.background or '--factory-startup' not in sys.argv:
    raise RuntimeError("Run in a separate factory background process")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension as k
k.register()
s = bpy.context.scene
p = s.karuselka
t = bpy.context.active_object
bm = bmesh.new()
colors = [(0.92,.38,.025),(.048,.065,.09),(.17,.22,.28),(.06,.27,.39),(.72,.06,.02),(.6,.68,.74)]
t.data.materials.clear()
for i, rgb in enumerate(colors):
    mat = bpy.data.materials.new(f"Finish {i}")
    mat.diffuse_color = (*rgb,1)
    if bpy.app.version < (5,0,0):
        mat.use_nodes=True
    shader=mat.node_tree.nodes.get('Principled BSDF')
    shader.inputs['Base Color'].default_value=(*rgb,1)
    t.data.materials.append(mat)

def finish(verts, index):
    for v in verts:
        for f in v.link_faces:
            f.material_index=index

def box(pos, size, index=0, angle=0):
    m=Matrix.Translation(pos) @ Matrix.Rotation(angle,4,'Y') @ Matrix.Diagonal((*size,1))
    finish(bmesh.ops.create_cube(bm,size=1,matrix=m)['verts'],index)

def bar(a,b,r,index=0,n=12):
    a,b=Vector(a),Vector(b)
    m=Matrix.Translation((a+b)*.5) @ (b-a).to_track_quat('Z','Y').to_matrix().to_4x4()
    finish(bmesh.ops.create_cone(bm,cap_ends=True,segments=n,radius1=r,radius2=r,
                                depth=(b-a).length,matrix=m)['verts'],index)

for y in (-1.25,1.25):
    for i in range(9):
        x=-2.6+i*.65
        bar((x,y-.35,.55),(x,y+.35,.55),.45,1,24)
        bar((x,y-.38,.55),(x,y+.38,.55),.33,2,24)
        bar((x,y-.42,.55),(x,y+.42,.55),.12,0,20)
    for i in range(23):
        for z in (.05,1.05):
            box((-2.64+.24*i,y,z),(.22,.94,.10),2)
    for sign in (-1,1):
        for i in range(7):
            a=math.pi*(i+1)/8
            box((sign*(2.64+.5*math.sin(a)),y,.55+.5*math.cos(a)),(.19,.94,.1),2,sign*a)
box((0,0,.98),(4.5,2.1,.55),1)
bar((0,0,1.1),(0,0,1.6),1.2,2,48)
box((-.48,0,1.7),(5.4,3.15,.42))
box((-1.4,.15,2.48),(2.65,2.65,1.35))
for i in range(5):
    box((-3.05,0,2.02+i*.27),(.85,3.24,.24),2)
for i in range(14):
    box((-2.4+i*.12,-1.2,2.55),(.072,.08,.72),1)
box((.9,-1.3,2.3),(1.85,1.16,.85))
box((.9,-1.3,3.24),(1.8,1.12,1.1),3)
for x in (.02,.86,1.78):
    for y in (-1.86,-.74):
        box((x,y,3.24),(.08,.08,1.15))
box((.9,-1.3,3.85),(1.98,1.25,.14))
for i in range(5):
    box((1.5,-1.93,1.25+i*.23),(.5,.18,.06),5)
for x in (1.24,1.76):
    bar((x,-1.95,1.18),(x,-1.95,2.3),.028,2)
for y in (-.48,.78):
    bar((-2.7,y,3.05),(-1.3,y,5.1),.1,2)
    bar((.7,y,2),(-1.3,y,5.1),.12)
    bar((-1.3,y,5.1),(9.7,y,8.5),.03,1)
def joint(i,j):
    return Vector((1.05+.72*i, .15+(-.46 if j in (0,1) else .46),
                   2.45+.49*i+(.42 if j in (1,2) else -.42)))
for i in range(12):
    for j in range(4):
        col=4 if i in (0,11) else 0
        bar(joint(i,j),joint(i+1,j),.065,col)
        bar(joint(i,j),joint(i,(j+1)%4),.045,col)
        bar(joint(i,j),joint(i+1,(j+1)%4),.036,col)
bar((9.7,-.45,8.36),(9.7,.75,8.36),.31,1,24)
for x in (9.55,9.85):
    bar((x,.15,8.38),(x,.15,3.95),.024,1)
box((9.7,.15,3.84),(.55,.38,.48),4)
for i in range(14):
    def hook(j):
        a=j*math.pi/10
        return (9.7-.25*math.sin(a),.15,3.36+.25*math.cos(a))
    bar(hook(i),hook(i+1),.061,1)
bm.to_mesh(t.data)
bm.free()
t.data.update()
t.name='Crawler crane'
t.location=(5,-3,1)
t.rotation_euler.z=.33
bpy.context.view_layer.update()
print('MODEL',len(t.data.vertices),len(t.data.polygons))
points=np.ones((len(t.data.vertices),4))
points[:,:3]=np.array([v.co[:] for v in t.data.vertices])
s.render.resolution_percentage=100
s.render.engine='CYCLES'
s.cycles.samples=6
s.cycles.use_denoising=True
if bpy.app.version < (5, 0, 0):
    s.world.use_nodes=True
s.world.node_tree.nodes.get('Background').inputs[0].default_value=(.55,.62,.75,1)
s.world.node_tree.nodes.get('Background').inputs[1].default_value=.65
light=bpy.data.objects['Light']
light.data.type='SUN'
light.data.energy=3
light.rotation_euler=(.5,-.4,-.6)
ops=bpy.ops.karuselka
def check(mode,w,h,angle,fit='AUTO',pa=1):
    p.mode=mode
    r=s.render
    r.resolution_x,r.resolution_y=w,h
    r.pixel_aspect_x=pa
    assert ops.auto_turntable()=={'FINISHED'}
    cam=s.camera
    cam.data.sensor_fit=fit
    if angle is not None:
        p.elevation=math.radians(angle)
    print("CASE",mode,w,h,fit,pa,round(math.degrees(p.start_angle)),round(math.degrees(p.elevation)))
    for enabled in (False,True):
        p.optical_center=enabled
        bpy.context.view_layer.update()
        shift=cam.data.shift_y
        projection=np.array(cam.calc_matrix_camera(bpy.context.evaluated_depsgraph_get(),
                            x=w,y=h,scale_x=pa,scale_y=1))
        margins=[]
        for frame in range(1,122):
            s.frame_set(frame)
            assert abs(shift-cam.data.shift_y)<1e-7
            m=projection @ np.array(cam.matrix_world.inverted() @ t.matrix_world)
            clip=points @ m.T
            assert clip[:,3].min()>cam.data.clip_start and clip[:,3].max()<cam.data.clip_end
            xy=clip[:,:2]/clip[:,3:]*.5+.5
            margins.append([*xy.min(axis=0),*(1-xy.max(axis=0))])
        assert np.allclose(margins[0],margins[-1],atol=1e-5)
        limits=np.min(margins,axis=0)
        print('SHIFT',round(shift,6),'edges L B R T',np.round(limits*100,3),'delta',round(abs(limits[1]-limits[3])*100,3))
        assert min(limits)>.0799
        if enabled:
            assert abs(limits[1]-limits[3])<.002
        else:
            assert shift==0
        if '--preview' in sys.argv and angle is None:
            s.frame_set(61)
            r.filepath=str(Path(__file__).resolve().parents[3] / ('centered.png' if enabled else 'original.png'))
            bpy.ops.render.render(write_still=True)
    p.center='CURSOR'
    assert cam.data.shift_y==0
    p.center='BOUNDS'
    assert ops.reframe_camera()=={'FINISHED'}
    assert ops.remove_rig()=={'FINISHED'}
check('CAMERA_ORBIT',1280,720,None)
check('OBJECT_SPIN',1080,1920,-18)
check('CAMERA_ORBIT',2048,858,32,'VERTICAL')
check('OBJECT_SPIN',1080,1080,15,'HORIZONTAL',1.33)
k.unregister()
print('OPTICAL PASS')
