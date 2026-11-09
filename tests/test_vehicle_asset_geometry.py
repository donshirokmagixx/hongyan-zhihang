"""Small, typed UE4 cooked fixtures; no RPC or external parser dependency."""
import hashlib
import math
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from autms_runtime.vehicle_asset_geometry import _Package,_mesh_geometry,inspect_vehicle_assets

ROOT=Path(__file__).resolve().parents[1]
RELATIVE='A_No_CNN 150K/CityEnviron/WindowsNoEditor/CityEnviron/Plugins/AirSim/Content'


class Cooked:
    def __init__(self):
        self.names=[];self.imports=[];self.exports=[]
        self.fn('None')

    def fn(self,name):
        if name not in self.names: self.names.append(name)
        return struct.pack('<ii',self.names.index(name),0)

    def imp(self,name,outer=0,class_name='Class'):
        self.fn(name);self.fn('/Script/CoreUObject');self.fn(class_name)
        self.imports.append((name,outer,class_name));return -len(self.imports)

    def exp(self,name,cls,raw,outer=0):
        self.fn(name);self.exports.append((name,cls,raw,outer));return len(self.exports)

    def tag(self,name,kind,payload=b'',extra=b''):
        return self.fn(name)+self.fn(kind)+struct.pack('<ii',len(payload),0)+extra+b'\0'+payload

    def struct(self,name,typ,payload):
        return self.tag(name,'StructProperty',payload,self.fn(typ)+b'\0'*16)

    def vector(self,name,value,typ='Vector'):
        return self.struct(name,typ,struct.pack('<'+str(len(value))+'f',*value))

    def objects(self,name,values):
        return self.tag(name,'ArrayProperty',struct.pack('<i',len(values))+struct.pack('<'+str(len(values))+'i',*values),self.fn('ObjectProperty'))

    def obj(self,name,index): return self.tag(name,'ObjectProperty',struct.pack('<i',index))
    def end(self): return self.fn('None')

    def build(self):
        names=b''.join(struct.pack('<i',len(s.encode())+1)+s.encode()+b'\0'+b'\0'*4 for s in self.names)
        no=193;io=no+len(names);eo=io+len(self.imports)*28;depends=eo+len(self.exports)*104
        header=bytearray(depends)
        struct.pack_into('<Iiiiii',header,0,0x9E2A83C1,-7,0,0,0,0)
        struct.pack_into('<ii',header,24,depends,5);header[32:37]=b'None\0'
        struct.pack_into('<I',header,37,0x80000000)
        struct.pack_into('<9i',header,41,len(self.names),no,0,0,len(self.exports),eo,len(self.imports),io,depends)
        header[no:io]=names
        for index,(name,outer,cls) in enumerate(self.imports):
            header[io+index*28:io+(index+1)*28]=self.fn('/Script/CoreUObject')+self.fn(cls)+struct.pack('<i',outer)+self.fn(name)
        chunks=[];offset=0
        for index,(name,cls,raw,outer) in enumerate(self.exports):
            at=eo+index*104
            struct.pack_into('<4i',header,at,cls,0,0,outer)
            header[at+16:at+24]=self.fn(name)
            struct.pack_into('<Iqq',header,at+24,0,len(raw),depends+offset)
            chunks.append(raw);offset+=len(raw)
        return bytes(header),b''.join(chunks)


def mesh_fixture(bad_box=False,nan_vertex=False,nonidentity=False):
    c=Cooked();engine=c.imp('/Script/Engine',class_name='Package')
    mesh=c.imp('StaticMesh',engine);setup=c.imp('BodySetup',engine)
    vertices=[(0.,0.,0.),(10.,0.,0.),(0.,10.,0.),(0.,0.,10.)]
    if nan_vertex: vertices[0]=(float('nan'),0.,0.)
    raw=struct.pack('<12f',*(v for p in vertices for v in p))
    vector_array=c.tag('VertexData','ArrayProperty',struct.pack('<i',4)+c.struct('VertexData','Vector',raw),c.fn('StructProperty'))
    bound=c.struct('ElemBox','Box',struct.pack('<6fB',0,0,0,11 if bad_box else 10,10,10,1))
    transform=c.struct('Transform','Transform',c.vector('Rotation',(0,0,0,1),'Quat')+
        c.vector('Translation',(1 if nonidentity else 0,0,0))+c.vector('Scale3D',(1,1,1))+c.end())
    element=vector_array+bound+transform+c.end()
    convex=c.tag('ConvexElems','ArrayProperty',struct.pack('<i',1)+c.struct('ConvexElems','KConvexElem',element),c.fn('StructProperty'))
    body=c.struct('AggGeom','KAggregateGeom',convex+c.end())+c.vector('BuildScale3D',(1,1,1))+c.end()
    c.exp('BodySetup',setup,body,outer=2)
    rendered=c.struct('ExtendedBounds','BoxSphereBounds',c.vector('Origin',(5,5,5))+c.vector('BoxExtent',(5,5,5))+
        c.tag('SphereRadius','FloatProperty',struct.pack('<f',math.sqrt(75)))+c.end())
    c.exp('Mesh',mesh,c.obj('BodySetup',1)+rendered+c.end())
    return c.build()


def blueprint_fixture(wrong_mesh=False,bad_child=False):
    c=Cooked();engine=c.imp('/Script/Engine',class_name='Package')
    component=c.imp('StaticMeshComponent',engine)
    scs=c.imp('SimpleConstructionScript',engine);node=c.imp('SCS_Node',engine)
    qp=c.imp('/AirSim/Models/QuadRotor1/Quadrotor1',class_name='Package');quad=c.imp('Quadrotor1',qp,'StaticMesh')
    pp=c.imp('/AirSim/Models/QuadRotor1/Propeller',class_name='Package');prop=c.imp('Propeller',pp,'StaticMesh')
    c.exp('BodyMesh_GEN_VARIABLE',component,c.obj('StaticMesh',0 if wrong_mesh else quad)+c.end())
    positions=((25,25,.1),(-25,-25,.1),(25,-25,.1),(-25,25,.1))
    for i,position in enumerate(positions):
        c.exp('Prop'+str(i)+'_GEN_VARIABLE',component,c.obj('StaticMesh',prop)+c.vector('RelativeLocation',position)+c.end())
    c.exp('SimpleConstructionScript',scs,c.objects('RootNodes',[7])+c.end())
    c.exp('RootNode',node,c.obj('ComponentTemplate',1)+c.objects('ChildNodes',[999 if bad_child else 8,9,10,11])+c.end())
    for i in range(4): c.exp('PropNode'+str(i),node,c.obj('ComponentTemplate',i+2)+c.end())
    return c.build()


class VehicleAssetTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        for name,payload in (('Blueprints/BP_FlyingPawn',blueprint_fixture()),('Models/QuadRotor1/Quadrotor1',mesh_fixture()),
                             ('Models/QuadRotor1/Propeller',mesh_fixture())):
            self.write(name,payload)

    def write(self,name,payload):
        for extension,raw in zip(('.uasset','.uexp'),payload):
            path=self.root/RELATIVE/(name+extension);path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)

    def test_small_typed_fixture_binds_mesh_hull_and_blueprint_graph(self):
        result=inspect_vehicle_assets(self.root)
        self.assertAlmostEqual(result['assetLocalRadiusXYMeters'],.1)
        self.assertEqual(result['assetLocal']['body']['collision']['aabbCm'],dict(min=[0.,0.,0.],max=[10.,10.,10.]))
        self.assertTrue(result['blueprint']['constructionGraph']['bodyMeshIsSerializedConstructionRoot'])
        self.assertFalse(result['executionEligible'])
        self.assertEqual(len(result['sourceFiles']),6)
        for item in result['sourceFiles']:
            self.assertEqual(hashlib.sha256((self.root/item['relativePath']).read_bytes()).hexdigest(),item['sha256'])

    def test_absent_component_transform_is_not_assumed_identity(self):
        result=inspect_vehicle_assets(self.root)
        transform=result['blueprint']['bodyComponent']['serializedTransform']
        self.assertTrue(all(v['state']=='not_serialized' and v['value'] is None for v in transform.values()))
        self.assertEqual(result['blueprint']['propellerComponents'][0]['serializedTransform']['RelativeLocation']['state'],'recorded')

    def test_collision_bounds_must_agree_with_actual_vertices(self):
        with self.assertRaisesRegex(ValueError,'do not match'):
            _mesh_geometry(_Package(*mesh_fixture(bad_box=True)))

    def test_nonfinite_vertices_and_unhandled_transforms_are_rejected(self):
        for kwargs in (dict(nan_vertex=True),dict(nonidentity=True)):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError): _mesh_geometry(_Package(*mesh_fixture(**kwargs)))

    def test_unknown_package_version_or_custom_versions_are_rejected(self):
        header,data=mesh_fixture()
        for at,value in ((4,-6),(20,1),(45,999999)):
            corrupted=bytearray(header);struct.pack_into('<i',corrupted,at,value)
            with self.subTest(offset=at),self.assertRaises(ValueError): _Package(bytes(corrupted),data)

    def test_export_payload_and_property_bounds_are_checked(self):
        header,data=mesh_fixture()
        with self.assertRaises(ValueError): _Package(header,data[:-4])
        p=_Package(header,data)
        with self.assertRaises(ValueError): p.properties(0,16)

    def test_wrong_mesh_binding_and_invalid_construction_child_are_rejected(self):
        for kwargs in (dict(wrong_mesh=True),dict(bad_child=True)):
            self.write('Blueprints/BP_FlyingPawn',blueprint_fixture(**kwargs))
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError): inspect_vehicle_assets(self.root)

    def test_fixed_asset_path_cannot_escape_workspace(self):
        with patch('autms_runtime.vehicle_asset_geometry._RELATIVE_ROOT','../outside'),self.assertRaises(ValueError):
            inspect_vehicle_assets(self.root)

    def test_oversized_or_missing_fixed_assets_are_rejected(self):
        path=self.root/RELATIVE/'Models/QuadRotor1/Quadrotor1.uasset'
        path.write_bytes(b'x'*(2*1024*1024+1))
        with self.assertRaises(ValueError): inspect_vehicle_assets(self.root)
        path.unlink()
        with self.assertRaises(ValueError): inspect_vehicle_assets(self.root)

    @unittest.skipUnless((ROOT/RELATIVE/'Blueprints/BP_FlyingPawn.uasset').is_file(),'Packaged AirSim assets not installed')
    def test_real_deployed_asset_geometry_is_read_without_rpc(self):
        result=inspect_vehicle_assets(ROOT)
        body=result['assetLocal']['body']['collision']
        self.assertEqual(body['convexElementCount'],1)
        self.assertEqual(body['convexElements'][0]['vertexCount'],32)
        self.assertAlmostEqual(result['assetLocalRadiusXYMeters'],.613894877489921)
        self.assertTrue(result['blueprint']['constructionGraph']['bodyMeshIsSerializedConstructionRoot'])
        self.assertFalse(result['executionEligible'])

if __name__=='__main__': unittest.main()
