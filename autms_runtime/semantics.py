"""Semantic extraction, retrieval and conservative grounding; no control commands."""
import json
import re
import uuid
import urllib.request
import math
from pathlib import Path

from .store import now


def tokens(text):
    words = set(re.findall(r'[a-z0-9_]+', text.lower()))
    han = ''.join(re.findall(r'[\u4e00-\u9fff]', text))
    return words | {han[i:i+2] for i in range(len(han)-1)}


class Knowledge:
    def __init__(self, workspace, assets=None):
        self.workspace = Path(workspace)
        self.assets = Path(assets) if assets else self.workspace / 'research' / 'mainline_20261020' / 'assets'
        catalog = json.loads((self.workspace / 'uav_frontend_workspace' / 'city_environ_poi_catalog.v1.json').read_text(encoding='utf-8-sig'))
        self.pois = catalog['formal_pois']

    def retrieve(self, text, limit=5):
        query = tokens(text)
        docs = [dict(id=p['id'], text=' '.join([p['display_name']] + p.get('aliases', [])),
                     source='formal_poi_catalog', sceneVersion='city_environ_v1', kind='target') for p in self.pois]
        memory = self.assets / 'knowledge.jsonl'
        if memory.exists():
            for line in memory.read_text(encoding='utf-8').splitlines():
                if line.strip():
                    item = json.loads(line)
                    if item.get('reviewed') and item.get('sceneVersion') == 'city_environ_v1':
                        if item.get('validUntil') and item['validUntil'] < now():
                            continue
                        docs.append(item)
        for d in docs:
            content = tokens(d['text'])
            d['retrievalScore'] = len(content & query) / max(1, len(query))
        return sorted([d for d in docs if d['retrievalScore'] > 0], key=lambda d: -d['retrievalScore'])[:limit]

    def known_targets(self, text):
        hits = []
        for poi in self.pois:
            aliases = [poi['display_name']] + poi.get('aliases', [])
            positions = [text.find(a) for a in aliases if a and a in text]
            if positions:
                hits.append((min(positions), poi))
        return [p for _, p in sorted(hits, key=lambda h: h[0])]


def parse_contract(text, knowledge, semantic=None, source='local_fallback'):
    if not isinstance(text, str) or not text.strip() or len(text) > 8000:
        raise ValueError('指令必须为 1–8000 字符。')
    text = text.strip()
    hits = knowledge.known_targets(text)
    constraints, issues = [], []
    landing_pattern = r'(?:不要|禁止|不得|无需|不需要|不需|不允许)降落'
    no_landing = bool(re.search(landing_pattern, text))
    if no_landing:
        constraints.append(dict(kind='no_landing', value=True, state='unknown'))
    positive = re.sub(landing_pattern, '', text)
    if '降落' in positive:
        constraints.append(dict(kind='landing', value=True, state='unknown'))
        if no_landing:
            issues.append('landing_constraint_conflict')
    dwell = re.search(r'(?:停留|悬停|等待)\s*(\d+(?:\.\d+)?)\s*(秒|分钟)', text)
    if dwell:
        constraints.append(dict(kind='dwell', seconds=float(dwell[1]) * (60 if dwell[2] == '分钟' else 1), state='unknown'))
    relations = []
    for word in re.findall(r'左侧|右侧|左边|右边|前方|后方|东侧|西侧|南侧|北侧|旁边|附近', text):
        frame = 'world_cardinal' if word[0] in '东西南北' else ('camera' if re.search(r'以.*(?:画面|镜头|相机).*为准', text) else 'unspecified')
        relations.append(dict(relation=word, referenceFrame=frame, anchor=None, state='unknown'))
        if frame == 'unspecified' and word not in ('旁边', '附近'):
            issues.append('reference_frame_needs_clarification')
    if '避开' in text or '禁入' in text:
        constraints.append(dict(kind='avoid', state='unknown'))
    if re.search(r'不要|不得|禁止|不允许', positive):
        issues.append('unresolved_negative_constraint')
    for marker in ('高度', '限速', '不超过', '至少'):
        if marker in text:
            issues.append('numeric_constraint_requires_review')
    queries = [dict(queryId='query-' + uuid.uuid4().hex, description=p['display_name'],
                    candidatePoiIds=[p['id']], attributes=[], relations=relations) for p in hits]
    if not queries:
        queries = [dict(queryId='query-' + uuid.uuid4().hex, description=text,
                        candidatePoiIds=[], attributes=[], relations=relations)]
    if semantic is not None:
        if not isinstance(semantic, dict) or not isinstance(semantic.get('targets'), list) or not semantic['targets']:
            raise ValueError('LLM 返回缺少 targets。')
        if len(semantic['targets']) > 5:
            raise ValueError('最多支持 5 个子任务，不能静默截断指令。')
        clarifications = semantic.get('clarificationReasons', [])
        if not isinstance(clarifications, list) or any(not isinstance(i, str) for i in clarifications):
            raise ValueError('clarificationReasons 必须为字符串数组。')
        model_constraints = semantic.get('constraints', [])
        if not isinstance(model_constraints, list):
            raise ValueError('constraints 必须为数组。')
        queries = []
        allowed = {p['id'] for p in knowledge.pois}
        for target in semantic['targets']:
            if not isinstance(target, dict) or not isinstance(target.get('description'), str) or not target['description'].strip():
                raise ValueError('无效目标描述。')
            ids = target.get('candidatePoiIds', [])
            if not isinstance(ids, list) or any(not isinstance(i, str) or i not in allowed for i in ids):
                raise ValueError('LLM 返回未知 POI，不能生成飞行坐标。')
            attributes = target.get('attributes', [])
            target_relations = target.get('relations', relations)
            if not isinstance(attributes, list) or any(not isinstance(i, str) for i in attributes):
                raise ValueError('attributes 必须为字符串数组。')
            if not isinstance(target_relations, list):
                raise ValueError('relations 必须为数组。')
            for rel in target_relations:
                if (not isinstance(rel, dict) or not isinstance(rel.get('relation'), str) or
                    rel.get('referenceFrame') not in ('world_cardinal', 'camera', 'body', 'unspecified')):
                    raise ValueError('空间关系必须给出 relation 与 referenceFrame。')
                if rel['referenceFrame'] == 'unspecified':
                    issues.append('reference_frame_needs_clarification')
            queries.append(dict(queryId='query-' + uuid.uuid4().hex, description=target['description'],
                                candidatePoiIds=ids, attributes=attributes, relations=target_relations))
        # Preserve deterministic findings even when the LLM omits them.
        issues.extend(clarifications)
        for c in model_constraints:
            if not isinstance(c, dict) or c.get('kind') not in ('no_landing', 'landing', 'dwell', 'avoid', 'order', 'numeric_limit'):
                raise ValueError('无效约束。')
            if c['kind'] == 'dwell' and (not isinstance(c.get('seconds'), (float, int)) or
                isinstance(c.get('seconds'), bool) or not math.isfinite(c['seconds']) or not 0 < c['seconds'] <= 900):
                raise ValueError('停留时间必须为 0–900 秒内的正数。')
            constraints.append(dict(c, state='unknown'))
        if any(c['kind'] == 'no_landing' for c in constraints) and any(c['kind'] == 'landing' for c in constraints):
            issues.append('landing_constraint_conflict')
    if len(queries) > 1:
        constraints.append(dict(kind='order', state='unknown'))
    return dict(schemaVersion='2.0', missionId='mission-' + uuid.uuid4().hex, taskVersion=1,
                originalText=text,
                sourceMode=source, semanticReviewRequired=semantic is None,
                targets=queries, constraints=constraints, issues=sorted(set(str(i) for i in issues)),
                verificationCriteria=['target_identity', 'required_region_visible', 'fresh_evidence', 'constraints_satisfied'],
                budget=dict(maxObservations=6, maxSeconds=120, maxModelCalls=2),
                retrieval=knowledge.retrieve(text), createdAt=now())


def load_env(file):
    result = {}
    if Path(file).exists():
        for line in Path(file).read_text(encoding='utf-8-sig').splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                k, v = line.split('=', 1)
                result[k.strip()] = v.strip().strip('\"').strip("'")
    return result


def parse_online(text, knowledge, env):
    required = ('TEXT_LLM_API_KEY', 'TEXT_LLM_BASE_URL', 'TEXT_LLM_MODEL_PARSE')
    if not all(env.get(k) for k in required):
        raise ValueError('在线 LLM 配置不完整。可明确选择离线影子解析。')
    system = ('将指令转成 JSON，保留否定、顺序、数值限制和空间参照。返回 targets 数组，'
              '每项含 description、candidatePoiIds、attributes 字符串数组、relations 数组。'
              '关系项含 relation、referenceFrame(world_cardinal/camera/body/unspecified)、anchor。'
              '返回 constraints 数组(kind 为 no_landing/landing/dwell/avoid/order/numeric_limit，dwell 含 seconds)'
              '和 clarificationReasons 字符串数组。'
              '不确定参照时填写 clarificationReasons。不得猜坐标。不得因命中已知地点忽略其他要求。')
    payload = dict(model=env['TEXT_LLM_MODEL_PARSE'], temperature=0,
                   messages=[dict(role='system', content=system), dict(role='user', content=json.dumps(dict(
                       instruction=text, catalog=[dict(id=p['id'], name=p['display_name']) for p in knowledge.pois],
                       retrieved=knowledge.retrieve(text)), ensure_ascii=False))],
                   response_format={'type': 'json_object'})
    req = urllib.request.Request(env['TEXT_LLM_BASE_URL'].rstrip('/') + '/chat/completions',
          data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + env['TEXT_LLM_API_KEY']})
    with urllib.request.urlopen(req, timeout=45) as response:
        data = json.load(response)
    raw = data['choices'][0]['message']['content'].strip()
    if raw.startswith('```'):
        raw = re.sub(r'^```(?:json)?\s*|\s*```$', '', raw)
    contract = parse_contract(text, knowledge, json.loads(raw), 'llm_structured')
    contract['modelUsage'] = dict(model=env['TEXT_LLM_MODEL_PARSE'], usage=data.get('usage'), cost='unknown')
    return contract
