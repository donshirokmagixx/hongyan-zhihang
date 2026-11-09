"""Frozen models, explicit versions, no simulator control and no automatic downloads."""
import json
import math
from pathlib import Path
import threading
import time
import uuid

from .artifacts import observation, depth_file, sha256
from .geometry import alignment, unproject


class Busy(ValueError):
    pass


class ModelsUnavailable(ValueError):
    pass


class Models:
    def __init__(self, workspace):
        self.manifest_file = Path(workspace)/'models/perception/manifest.json'
        self.loaded_backend = None
        self.model = None
        self.processor = None
        self.tokenizer = None

    def inventory(self):
        if not self.manifest_file.exists():
            return {}
        return json.loads(self.manifest_file.read_text(encoding='utf-8'))['models']

    def ready(self):
        return {k:dict(configured=True, revision=v['revision'], loaded=self.loaded_backend==k)
                for k,v in self.inventory().items()}

    def load(self, backend):
        spec = self.inventory().get(backend)
        if spec is None:
            raise ModelsUnavailable('未安装固定模型：' + backend)
        if self.loaded_backend == backend:
            return spec
        folder = Path(spec['path'])
        for name, item in spec['artifacts'].items():
            if sha256(folder/name) != item['sha256']:
                raise ValueError('Model artifact hash mismatch: ' + name)
        import torch
        torch.set_num_threads(4)
        # One large model resident at a time on the current 16GB/CPU setup.
        self.model = self.processor = self.tokenizer = None
        self.loaded_backend = None
        if backend == 'openclip':
            import open_clip
            self.model, _, self.processor = open_clip.create_model_and_transforms(
                spec['architecture'], pretrained=str(folder/'open_clip_model.safetensors'), device='cpu')
            self.tokenizer = open_clip.get_tokenizer(spec['architecture'])
        elif backend == 'grounding_dino':
            from transformers import AutoProcessor, AutoModelForZeroShotObjectDetection
            self.processor = AutoProcessor.from_pretrained(str(folder), local_files_only=True)
            self.model = AutoModelForZeroShotObjectDetection.from_pretrained(str(folder), local_files_only=True)
        else:
            raise ValueError('Unknown model backend')
        self.model.eval()
        for param in self.model.parameters():
            param.requires_grad_(False)
        self.loaded_backend = backend
        return spec

    def infer(self, backend, image_path, queries):
        from PIL import Image
        import torch
        spec = self.load(backend)
        with Image.open(image_path) as original:
            image = original.convert('RGB')
        version = backend + ':' + spec['revision']
        with torch.inference_mode():
            if backend == 'openclip':
                image_features = self.model.encode_image(self.processor(image).unsqueeze(0))
                image_features = torch.nn.functional.normalize(image_features, dim=-1)
                candidates = []
                if queries:
                    text_features = torch.nn.functional.normalize(self.model.encode_text(self.tokenizer(queries)), dim=-1)
                    similarities = (image_features@text_features.T)[0].tolist()
                    candidates = sorted([dict(text=q,cosineSimilarity=s) for q,s in zip(queries,similarities)],
                                        key=lambda item:-item['cosineSimilarity'])
                return dict(encoderVersion=version, feature=image_features[0].tolist(),
                            featureDimension=int(image_features.shape[-1]), rankedTextCandidates=candidates,
                            scoreKind='cosine_similarity_not_probability', calibrated=False)
            if not queries:
                raise ValueError('Grounding DINO requires explicit English object prompts')
            inputs = self.processor(images=image,text=' . '.join(queries)+' .',return_tensors='pt')
            outputs = self.model(**inputs)
            result = self.processor.post_process_grounded_object_detection(outputs,
                inputs.input_ids, threshold=.35, text_threshold=.25, target_sizes=[image.size[::-1]])[0]
            return dict(encoderVersion=version, detections=[dict(label=label,score=float(score),box=[float(v) for v in box])
                for label,score,box in zip(result['text_labels'],result['scores'],result['boxes'])],
                scoreKind='uncalibrated_detector_score', calibrated=False)


class Perception:
    def __init__(self, workspace, store, models=None):
        self.store = store
        self.models = models or Models(workspace)
        self.slot = threading.BoundedSemaphore(1)

    def analyze(self, payload):
        backend = payload.get('backend','openclip')
        if backend not in ('openclip','grounding_dino','geometry'):
            raise ValueError('Unknown backend')
        mode = payload.get('mode','historical')
        if mode not in ('historical','live'):
            raise ValueError('Invalid mode')
        queries = payload.get('queries',[])
        if (not isinstance(queries,list) or len(queries)>16 or
            any(not isinstance(q,str) or not 1<=len(q)<=200 for q in queries)):
            raise ValueError('queries must contain up to 16 short strings')
        if any(any('\u4e00'<=c<='\u9fff' for c in q) for q in queries):
            raise ValueError('当前冻结模型使用英文提示；中文目标需经过显式规范化，不能直接当成已接地。')
        packet,image = observation(self.store,payload.get('missionId'),payload.get('observationId'))
        started = time.monotonic_ns()
        deadline = payload.get('validUntilMonotonicNs')
        if mode == 'live':
            if not isinstance(deadline,int) or isinstance(deadline,bool) or deadline<=started:
                raise ValueError('Live inference requires a future deadline')
            age = started-packet['receivedMonotonicNs']
            if not 0<=age<=5_000_000_000:
                raise ValueError('Live observation is stale')
        if not self.slot.acquire(blocking=False):
            raise Busy('感知服务正在处理一项请求；未排入无界队列。')
        try:
            check = alignment(packet)
            result = {} if backend=='geometry' else self.models.infer(backend,image,queries)
            if 'pixel' in payload:
                import numpy as np
                pixel = payload['pixel']
                if not isinstance(pixel,list) or len(pixel)!=2 or any(type(v) is not int for v in pixel):
                    raise ValueError('pixel must contain two integer indices')
                if not check['eligible']:
                    raise ValueError('RGB/depth alignment does not support geometry: '+','.join(check['reasons']))
                u,v=pixel
                k=packet['intrinsics']
                if not 0<=u<k['width'] or not 0<=v<k['height']:
                    raise ValueError('Pixel outside image')
                depth = np.load(depth_file(self.store,packet), allow_pickle=False)
                if depth.shape!=(k['height'],k['width']):
                    raise ValueError('Depth file dimensions mismatch')
                result['diagnosticWorldPointNed'] = unproject(u,v,float(depth[v,u]),packet)
            finished = time.monotonic_ns()
            expired = mode=='live' and (finished>deadline or finished-packet['receivedMonotonicNs']>5_000_000_000)
            result.update(perceptionId='perception-'+uuid.uuid4().hex, backend=backend, mode=mode,
                missionId=packet['missionId'],runId=packet['runId'],observationId=packet['observationId'],
                taskVersion=packet['taskVersion'],planVersion=packet.get('planVersion'),
                sceneVersion=packet['sceneVersion'],mapVersion=packet['mapVersion'],
                sourceImageSha256=packet['sha256'],sensorTimestampNs=packet['sensorTimestampNs'],
                sourceImageSize={k:packet['intrinsics'][k] for k in ('width','height')},
                clockSessionId=packet['clockSessionId'],startedMonotonicNs=started,
                finishedMonotonicNs=finished, elapsedMs=(finished-started)/1_000_000,
                geometryInputCheck=check,expired=expired,
                executionMode='shadow',controlEligible=False,visualGoalVerified='unknown')
            for key in ('sensorVersion','homeVersion','runConfigId','runConfigDigest','commandVersion','taskIndex'):
                if key in packet:
                    result[key] = packet[key]
            artifact=image.parent/(result['perceptionId']+'.json')
            artifact.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
            result['artifactRef']=str(artifact)
            result['artifactSha256']=sha256(artifact)
            return result
        finally:
            self.slot.release()
