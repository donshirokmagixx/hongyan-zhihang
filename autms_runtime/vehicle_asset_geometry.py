"""Bounded inspection of this UE4 cooked vehicle's serialized geometry.

The parser follows Name/Import/Export tables and typed property tags; it never
searches raw floats or treats absent component properties as known defaults.
Only the audited -7/zero-custom-version, 28-byte import / 104-byte export layout
is supported. Asset-local centimetres do not certify a runtime flight envelope.
"""
import hashlib
import math
from pathlib import Path
import struct

_RELATIVE_ROOT='A_No_CNN 150K/CityEnviron/WindowsNoEditor/CityEnviron/Plugins/AirSim/Content'
_ASSETS=('Blueprints/BP_FlyingPawn','Models/QuadRotor1/Quadrotor1','Models/QuadRotor1/Propeller')
_MAX_HEADER=2*1024*1024
_MAX_EXPORT=16*1024*1024


def _unpack(raw,fmt,offset,end=None):
    size=struct.calcsize(fmt)
    if offset<0 or offset+size>(len(raw) if end is None else end):
        raise ValueError('Truncated cooked asset structure')
    return struct.unpack_from(fmt,raw,offset)


def _finite(values):
    if not all(math.isfinite(v) and abs(v)<=1000000 for v in values):
        raise ValueError('Invalid/bounded cooked geometry values')
    return list(values)


class _Package:
    def __init__(self,header,exports):
        if not isinstance(header,bytes) or not isinstance(exports,bytes) or len(header)>_MAX_HEADER or len(exports)>_MAX_EXPORT:
            raise ValueError('Cooked package exceeds supported size')
        if _unpack(header,'<Iiiiii',0)!=(0x9E2A83C1,-7,0,0,0,0):
            raise ValueError('Unsupported cooked package version/custom versions')
        total,folder_size=_unpack(header,'<ii',24)
        if total!=len(header) or not 1<=folder_size<=1024:
            raise ValueError('Invalid cooked header/folder')
        folder=header[32:32+folder_size]
        if len(folder)!=folder_size or folder[-1]!=0:
            raise ValueError('Invalid cooked folder string')
        at=32+folder_size+4  # folder payload, then package flags
        nc,no,gc,go,ec,eo,ic,io,depends=_unpack(header,'<9i',at)
        if (not 1<=nc<=4096 or not 0<=ec<=1024 or not 0<=ic<=1024 or gc!=0 or go!=0 or
                no<at+36 or eo!=io+ic*28 or depends!=eo+ec*104 or depends>len(header)):
            raise ValueError('Unsupported/inconsistent cooked table layout')
        self.header,self.raw=header,exports
        self.names=[]
        p=no
        for _ in range(nc):
            length=_unpack(header,'<i',p)[0];p+=4
            if not 1<=length<=2048 or p+length+4>io:
                raise ValueError('Invalid cooked name entry')
            payload=header[p:p+length]
            if payload[-1]!=0: raise ValueError('Unterminated cooked name')
            try: name=payload[:-1].decode('utf-8')
            except UnicodeError: raise ValueError('Invalid cooked name encoding')
            self.names.append(name);p+=length+4  # serialized non-case/case hashes
        if p!=io: raise ValueError('Name/import table boundary mismatch')
        self.imports=[]
        for index in range(ic):
            p=io+index*28
            cp=self.name(header,p)[0];cn=self.name(header,p+8)[0]
            outer=_unpack(header,'<i',p+16)[0];name=self.name(header,p+20)[0]
            self.imports.append(dict(classPackage=cp,className=cn,outer=outer,name=name,tableOffset=p))
        self.exports=[]
        spans=[]
        for index in range(ec):
            p=eo+index*104
            cls,super_index,template,outer=_unpack(header,'<4i',p)
            name=self.name(header,p+16)[0]
            size,absolute=_unpack(header,'<qq',p+28)
            start=absolute-total
            if size<0 or start<0 or start+size>len(exports):
                raise ValueError('Cooked export lies outside paired uexp')
            spans.append((start,start+size))
            self.exports.append(dict(index=index+1,name=name,classIndex=cls,superIndex=super_index,
                templateIndex=template,outer=outer,start=start,end=start+size,tableOffset=p))
        for first,second in zip(sorted(spans),sorted(spans)[1:]):
            if first[1]>second[0]: raise ValueError('Overlapping cooked exports')

    def name(self,raw,at,end=None):
        index,number=_unpack(raw,'<ii',at,end)
        if not 0<=index<len(self.names) or not 0<=number<=1000000:
            raise ValueError('Invalid cooked FName')
        return self.names[index],number

    def reference(self,index,seen=()):
        if index==0: return None
        if index in seen or len(seen)>16: raise ValueError('Cyclic cooked object reference')
        if index<0:
            if not 0<=-index-1<len(self.imports): raise ValueError('Invalid cooked import reference')
            item=self.imports[-index-1]
        else:
            if not 0<=index-1<len(self.exports): raise ValueError('Invalid cooked export reference')
            item=self.exports[index-1]
        parent=self.reference(item['outer'],seen+(index,)) if item['outer'] else None
        return (parent+'.' if parent else '')+item['name']

    def export(self,name):
        found=[item for item in self.exports if item['name']==name]
        if len(found)!=1: raise ValueError('Missing/ambiguous cooked export: '+name)
        return found[0]

    def tag(self,at,end):
        raw=self.raw
        name,num=self.name(raw,at,end)
        if num!=0: raise ValueError('Unsupported property-name instance')
        if name=='None': return None,at+8
        kind,number=self.name(raw,at+8,end)
        if number!=0: raise ValueError('Unsupported property type instance')
        size,array_index=_unpack(raw,'<ii',at+16,end)
        if size<0 or size>_MAX_EXPORT or array_index!=0:
            raise ValueError('Invalid/bounded property payload')
        p=at+24
        result=dict(name=name,kind=kind,size=size,tagOffset=at)
        if kind=='StructProperty':
            result['struct']=self.name(raw,p,end)[0];p+=8
            _unpack(raw,'<16s',p,end);p+=16
        elif kind=='BoolProperty':
            value=_unpack(raw,'<B',p,end)[0];p+=1
            if value not in (0,1) or size!=0: raise ValueError('Invalid boolean tag')
            result['boolean']=bool(value)
        elif kind in ('ByteProperty','EnumProperty'):
            result['enum']=self.name(raw,p,end)[0];p+=8
        elif kind in ('ArrayProperty','SetProperty'):
            result['inner']=self.name(raw,p,end)[0];p+=8
        elif kind=='MapProperty':
            result['key']=self.name(raw,p,end)[0];result['value']=self.name(raw,p+8,end)[0];p+=16
        elif kind not in ('ObjectProperty','NameProperty','IntProperty','FloatProperty','StrProperty','ClassProperty'):
            raise ValueError('Unsupported cooked property type: '+kind)
        guid=_unpack(raw,'<B',p,end)[0];p+=1
        if guid not in (0,1): raise ValueError('Invalid property GUID flag')
        if guid: _unpack(raw,'<16s',p,end);p+=16
        if p+size>end: raise ValueError('Property escapes export or struct')
        result.update(dataOffset=p,end=p+size)
        return result,p+size

    def properties(self,start,end):
        found={};at=start
        for _ in range(2048):
            tag,at=self.tag(at,end)
            if tag is None: return found,at
            if tag['name'] in found: raise ValueError('Duplicate cooked property')
            found[tag['name']]=tag
        raise ValueError('Cooked property count exceeds bound')

    def floats(self,tag,kind,count):
        if tag['kind']!='StructProperty' or tag.get('struct')!=kind or tag['size']!=count*4:
            raise ValueError('Unexpected typed geometry tag')
        return _finite(_unpack(self.raw,'<'+str(count)+'f',tag['dataOffset'],tag['end']))

    def object_property(self,tag):
        if tag['kind']!='ObjectProperty' or tag['size']!=4:
            raise ValueError('Expected object reference property')
        return _unpack(self.raw,'<i',tag['dataOffset'],tag['end'])[0]

    def object_array(self,tag):
        if tag['kind']!='ArrayProperty' or tag.get('inner')!='ObjectProperty':
            raise ValueError('Expected object reference array')
        count=_unpack(self.raw,'<i',tag['dataOffset'],tag['end'])[0]
        if not 0<=count<=128 or tag['size']!=4+count*4:
            raise ValueError('Invalid object reference array')
        return list(_unpack(self.raw,'<'+str(count)+'i',tag['dataOffset']+4,tag['end']))


def _public_field(tag,value):
    return dict(value=value,uexpTagOffset=tag['tagOffset'],uexpDataOffset=tag['dataOffset'],serializedBytes=tag['size'])


def _required(properties,name):
    if name not in properties: raise ValueError('Required cooked geometry property missing: '+name)
    return properties[name]


def _mesh_geometry(package):
    body_setups=[item for item in package.exports if package.reference(item['classIndex'])=='/Script/Engine.BodySetup']
    meshes=[item for item in package.exports if package.reference(item['classIndex'])=='/Script/Engine.StaticMesh']
    if len(body_setups)!=1 or len(meshes)!=1: raise ValueError('Expected one StaticMesh/BodySetup export')
    properties,_=package.properties(body_setups[0]['start'],body_setups[0]['end'])
    build_scale=package.floats(properties['BuildScale3D'],'Vector',3) if 'BuildScale3D' in properties else None
    aggregate=_required(properties,'AggGeom')
    if aggregate.get('struct')!='KAggregateGeom': raise ValueError('Unsupported collision aggregate')
    nested,_=package.properties(aggregate['dataOffset'],aggregate['end'])
    convex=_required(nested,'ConvexElems')
    if convex['kind']!='ArrayProperty' or convex.get('inner')!='StructProperty': raise ValueError('Expected convex struct array')
    count=_unpack(package.raw,'<i',convex['dataOffset'],convex['end'])[0]
    if not 1<=count<=128: raise ValueError('Unsupported convex element count')
    descriptor,at=package.tag(convex['dataOffset']+4,convex['end'])
    if descriptor is None or descriptor.get('struct')!='KConvexElem' or descriptor['end']!=convex['end']:
        raise ValueError('Invalid convex array descriptor')
    at=descriptor['dataOffset'];elements=[];all_vertices=[]
    for _ in range(count):
        values,at=package.properties(at,descriptor['end'])
        vertex=_required(values,'VertexData')
        if vertex['kind']!='ArrayProperty' or vertex.get('inner')!='StructProperty': raise ValueError('Expected typed convex vertex array')
        vc=_unpack(package.raw,'<i',vertex['dataOffset'],vertex['end'])[0]
        if not 4<=vc<=10000: raise ValueError('Invalid/bounded convex vertex count')
        vd,_=package.tag(vertex['dataOffset']+4,vertex['end'])
        if vd is None or vd.get('struct')!='Vector' or vd['size']!=vc*12 or vd['end']!=vertex['end']:
            raise ValueError('Vertex array count/descriptor mismatch')
        vertices=[_finite(_unpack(package.raw,'<3f',vd['dataOffset']+index*12,vd['end'])) for index in range(vc)]
        elem=_required(values,'ElemBox')
        if elem.get('struct')!='Box' or elem['size']!=25: raise ValueError('Unexpected convex AABB type')
        coords=_finite(_unpack(package.raw,'<6f',elem['dataOffset'],elem['end']))
        valid=_unpack(package.raw,'<B',elem['dataOffset']+24,elem['end'])[0]
        lo,hi=coords[:3],coords[3:]
        if valid!=1 or any(a>=b for a,b in zip(lo,hi)): raise ValueError('Invalid convex AABB')
        computed_lo=[min(p[i] for p in vertices) for i in range(3)]
        computed_hi=[max(p[i] for p in vertices) for i in range(3)]
        if any(abs(a-b)>1e-4 for a,b in zip(lo+hi,computed_lo+computed_hi)):
            raise ValueError('Convex vertex bounds do not match serialized ElemBox')
        transform=_required(values,'Transform')
        if transform.get('struct')!='Transform': raise ValueError('Unknown convex transform')
        tv,_=package.properties(transform['dataOffset'],transform['end'])
        q=package.floats(_required(tv,'Rotation'),'Quat',4)
        t=package.floats(_required(tv,'Translation'),'Vector',3)
        s=package.floats(_required(tv,'Scale3D'),'Vector',3)
        if any(abs(a-b)>1e-6 for a,b in zip(q+t+s,[0,0,0,1,0,0,0,1,1,1])):
            raise ValueError('Nonidentity convex transform needs a separate supported decoder')
        elements.append(dict(vertexCount=vc,vertexData=_public_field(vertex,vertices),
            elemBox=_public_field(elem,dict(min=lo,max=hi)),transform=dict(rotationXYZW=q,translationCm=t,scale=s)))
        all_vertices.extend(vertices)
    if at!=descriptor['end']: raise ValueError('Convex array has unparsed trailing content')
    mesh_values,_=package.properties(meshes[0]['start'],meshes[0]['end'])
    # Confirm that the StaticMesh refers to the BodySetup inspected above.
    if 'BodySetup' in mesh_values:
        setup_index=package.object_property(mesh_values['BodySetup'])
        if setup_index!=body_setups[0]['index']: raise ValueError('StaticMesh/BodySetup reference mismatch')
        binding='serialized_StaticMesh_BodySetup_property'
    else:
        if body_setups[0]['outer']!=meshes[0]['index']: raise ValueError('BodySetup is not owned by the inspected StaticMesh')
        binding='BodySetup_export_outer_is_StaticMesh; native_collision_pointer_not_parsed'
    extended=_required(mesh_values,'ExtendedBounds')
    if extended.get('struct')!='BoxSphereBounds': raise ValueError('Unexpected render bounds type')
    rv,_=package.properties(extended['dataOffset'],extended['end'])
    origin=package.floats(_required(rv,'Origin'),'Vector',3)
    extent=package.floats(_required(rv,'BoxExtent'),'Vector',3)
    sphere=_required(rv,'SphereRadius')
    if sphere['kind']!='FloatProperty' or sphere['size']!=4: raise ValueError('Unexpected render sphere type')
    radius=_finite(_unpack(package.raw,'<f',sphere['dataOffset'],sphere['end']))[0]
    if any(v<=0 for v in extent) or radius<=0: raise ValueError('Invalid render dimensions')
    return dict(collision=dict(convexElementCount=count,convexElements=elements,bodySetupBinding=binding,
            buildScale3D=build_scale,
            aabbCm=dict(min=[min(v[i] for v in all_vertices) for i in range(3)],max=[max(v[i] for v in all_vertices) for i in range(3)]),
            maxXYRadiusMeters=max(math.hypot(v[0],v[1]) for v in all_vertices)/100,
            source='BodySetup.AggGeom.ConvexElems; asset local, before runtime transforms'),
        renderBounds=dict(originCm=_public_field(rv['Origin'],origin),boxExtentCm=_public_field(rv['BoxExtent'],extent),
            sphereRadiusCm=_public_field(sphere,radius),source='StaticMesh.ExtendedBounds; distinct from collision geometry'))


def _component(package,name):
    item=package.export(name)
    if package.reference(item['classIndex'])!='/Script/Engine.StaticMeshComponent':
        raise ValueError('Expected StaticMeshComponent template')
    values,_=package.properties(item['start'],item['end'])
    mesh=_required(values,'StaticMesh')
    reference=package.object_property(mesh)
    result=dict(name=name,exportIndex=item['index'],meshReference=_public_field(mesh,package.reference(reference)),serializedTransform={})
    for key,kind in (('RelativeLocation','Vector'),('RelativeRotation','Rotator'),('RelativeScale3D','Vector')):
        result['serializedTransform'][key]=dict(state='recorded',**_public_field(values[key],package.floats(values[key],kind,3))) if key in values else dict(state='not_serialized',value=None)
    collision={}
    if 'bUseDefaultCollision' in values:
        tag=values['bUseDefaultCollision']
        if tag['kind']!='BoolProperty': raise ValueError('Unexpected collision flag type')
        collision['useDefaultCollision']=_public_field(tag,tag['boolean'])
    if 'BodyInstance' in values:
        tag=values['BodyInstance']
        if tag.get('struct')!='BodyInstance': raise ValueError('Unknown component collision structure')
        settings,_=package.properties(tag['dataOffset'],tag['end'])
        if 'CollisionProfileName' in settings:
            field=settings['CollisionProfileName']
            if field['kind']!='NameProperty' or field['size']!=8: raise ValueError('Invalid collision profile name')
            collision['collisionProfileName']=_public_field(field,package.name(package.raw,field['dataOffset'],field['end'])[0])
        if 'PhysMaterialOverride' in settings:
            field=settings['PhysMaterialOverride']
            collision['physicalMaterial']=_public_field(field,package.reference(package.object_property(field)))
    result['serializedCollisionSettings']=collision
    result['effectiveRuntimeCollisionResponsesVerified']=False
    return result


def _blueprint(package):
    body=_component(package,'BodyMesh_GEN_VARIABLE')
    props=[_component(package,'Prop'+str(i)+'_GEN_VARIABLE') for i in range(4)]
    if body['meshReference']['value']!='/AirSim/Models/QuadRotor1/Quadrotor1.Quadrotor1' or any(
        p['meshReference']['value']!='/AirSim/Models/QuadRotor1/Propeller.Propeller' for p in props):
        raise ValueError('Blueprint mesh references differ from the audited vehicle')
    scs=package.export('SimpleConstructionScript')
    values,_=package.properties(scs['start'],scs['end'])
    root_tag=_required(values,'RootNodes')
    roots=package.object_array(root_tag)
    nodes={}
    for item in package.exports:
        if package.reference(item['classIndex'])=='/Script/Engine.SCS_Node':
            nv,_=package.properties(item['start'],item['end'])
            template=package.object_property(_required(nv,'ComponentTemplate'))
            children=package.object_array(nv['ChildNodes']) if 'ChildNodes' in nv else []
            nodes[item['index']]=dict(componentTemplateIndex=template,childNodes=children)
    if not roots or any(index not in nodes for index in roots): raise ValueError('Unsupported blueprint construction root graph')
    if len(set(roots))!=len(roots): raise ValueError('Duplicate construction roots')
    parents={}
    for index,node in nodes.items():
        if not 1<=node['componentTemplateIndex']<=len(package.exports): raise ValueError('Construction template is not a package export')
        for child in node['childNodes']:
            if child not in nodes or child in parents: raise ValueError('Invalid/multiply-parented construction node')
            parents[child]=index
    if any(index in parents for index in roots): raise ValueError('Construction root has another parent')
    visiting=set();visited=set()
    def visit(index):
        if index in visiting: raise ValueError('Cyclic construction graph')
        if index in visited: return
        visiting.add(index)
        for child in nodes[index]['childNodes']: visit(child)
        visiting.remove(index);visited.add(index)
    for index in nodes: visit(index)
    root_templates=[nodes[index]['componentTemplateIndex'] for index in roots]
    root_classes=[package.reference(package.exports[index-1]['classIndex']) if 1<=index<=len(package.exports) else None
                  for index in root_templates]
    scene_classes=('/Script/Engine.StaticMeshComponent','/Script/Engine.SceneComponent','/Script/Engine.ChildActorComponent')
    scene_roots=[index for index,cls in zip(root_templates,root_classes) if cls in scene_classes]
    known_hierarchy=all(cls in scene_classes+('/Script/Engine.RotatingMovementComponent',) for cls in root_classes)
    root_component=scene_roots[0] if len(scene_roots)==1 and known_hierarchy else None
    graph=dict(rootNodeIndices=roots,rootComponentTemplateIndices=root_templates,rootTemplateClasses=root_classes,
        rootComponentTemplateIndex=root_component,nodes=nodes,
        bodyMeshIsSerializedConstructionRoot=root_component==body['exportIndex'],
        runtimeConstructionScriptOverridesChecked=False)
    rotating=[]
    for index in range(4):
        name='Rotation'+str(index)+'_GEN_VARIABLE'
        matches=[e for e in package.exports if e['name']==name]
        if not matches: continue
        if len(matches)!=1 or package.reference(matches[0]['classIndex'])!='/Script/Engine.RotatingMovementComponent':
            raise ValueError('Ambiguous rotor movement component')
        values,_=package.properties(matches[0]['start'],matches[0]['end'])
        data=dict(name=name,runtimeUpdatedComponentBindingVerified=False)
        for key,typ in (('RotationRate','Rotator'),('PlaneConstraintNormal','Vector')):
            if key in values: data[key]=_public_field(values[key],package.floats(values[key],typ,3))
        rotating.append(data)
    return dict(bodyComponent=body,propellerComponents=props,constructionGraph=graph,rotationComponents=rotating,
        missingTransformPolicy='not_serialized means inherited/default/constructed value unknown; no identity assumed')


def inspect_vehicle_assets(workspace):
    workspace=Path(workspace).resolve()
    root=(workspace/_RELATIVE_ROOT).resolve();root.relative_to(workspace)
    packages={};files=[]
    for name in _ASSETS:
        payload=[]
        for suffix,maximum in (('.uasset',_MAX_HEADER),('.uexp',_MAX_EXPORT)):
            declared=root/(name+suffix)
            path=declared.resolve();path.relative_to(root)
            if declared.is_symlink() or not path.is_file() or not 0<path.stat().st_size<=maximum:
                raise ValueError('Missing/unsafe/oversized fixed vehicle asset')
            before=path.stat();raw=path.read_bytes();after=path.stat()
            if (before.st_size,before.st_mtime_ns,before.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino):
                raise ValueError('Vehicle asset changed while being inspected')
            files.append(dict(relativePath=str(path.relative_to(workspace)),bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest()))
            payload.append(raw)
        packages[name]=_Package(*payload)
    blueprint=_blueprint(packages[_ASSETS[0]])
    body=_mesh_geometry(packages[_ASSETS[1]])
    propeller=_mesh_geometry(packages[_ASSETS[2]])
    return dict(schemaVersion='1.0',state='asset_local_evidence',units='Unreal_centimeters',sourceFiles=files,
        assetLocalRadiusXYMeters=body['collision']['maxXYRadiusMeters'],
        parserScope='bounded UE4 cooked package tables and typed property tags; no float/string guessing',
        blueprint=blueprint,assetLocal=dict(body=body,propeller=propeller),
        assumptions=['One Unreal coordinate unit is interpreted as one centimetre, following the current AirSim source convention.',
            'Recorded asset-local convex geometry precedes Actor/component transforms and runtime collision settings.',
            'BodySetup.BuildScale3D is retained as cooking metadata; it is not blindly multiplied into already serialized vertices.',
            'Render bounds are recorded separately and are not collision or rotor-swept bounds.'],
        unknowns=['runtime_actor_scale_not_queried','runtime_component_transforms_and_construction_overrides_not_checked',
            'native_StaticMesh_collision_pointer_and_cooked_PhysX_shape_usage_not_parsed',
            'rotor_axis_and_full_rotation_sweep_not_measured','deployed_binary_to_source_build_correspondence_not_certified'],
        executionEligible=False,acceptedAsCompletionEvidence=False,controlApplied=False)
