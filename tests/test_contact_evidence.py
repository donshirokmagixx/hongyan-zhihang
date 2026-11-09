"""Bounded contact archive tests; frozen synthetic sources, no live service."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autms_runtime.contact_evidence import evidence_root,publish,latest,build_dossier,SCOPE
from autms_runtime.environment_evidence import evidence_root as environment_root,file_digest
from test_contact_geometry import fixture,BODY,TARGET,ENVELOPE

class ContactEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.workspace=Path(self.tmp.name)
        self.parent='environment-'+'a'*32;self.identifier='contact-'+'b'*32
        self.parent_folder=environment_root(self.workspace)/self.parent;self.parent_folder.mkdir(parents=True)
        (self.parent_folder/'grid.binvox').write_bytes(b'parent')
        data=dict(id=self.parent,executionEligible=False,scope='current_simulator_diagnostic_only',
            artifacts=[dict(file='grid.binvox',sha256=file_digest(self.parent_folder/'grid.binvox'))])
        raw=json.dumps(data).encode();(self.parent_folder/'dossier.json').write_bytes(raw)
        self.reference=dict(id=self.parent,artifactSha256=hashlib.sha256(raw).hexdigest())
        self.folder=evidence_root(self.workspace)/self.identifier;self.folder.mkdir(parents=True)
        (self.folder/'grid.binvox').write_bytes(b'contact')
        self.dossier=dict(id=self.identifier,recordedAt='2026-10-26T00:00:00Z',scope=SCOPE,executionEligible=False,
            summary=dict(state='unknown'),sourceEnvironment=self.reference,sceneProcessIdentity=dict(pid=1))

    def test_empty_archive_returns_explicit_none(self):
        self.assertEqual(latest(self.workspace),dict(evidence=None))

    def test_frozen_parent_is_not_rebound_by_new_environment_index(self):
        publish(self.workspace,self.dossier,['grid.binvox'])
        (environment_root(self.workspace)/'latest.json').write_text('{"id":"a different environment"}')
        with patch('autms_runtime.contact_evidence.generation_alive',return_value=False):
            result=latest(self.workspace)['evidence']
        self.assertEqual(result['id'],self.identifier)
        self.assertEqual(result['currentProcessAssociation'],'historical_or_unknown')
        self.assertFalse(result['executionEligible'])

    def test_modified_parent_or_contact_grid_is_rejected(self):
        publish(self.workspace,self.dossier,['grid.binvox'])
        (self.parent_folder/'grid.binvox').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'Parent source artifact'): latest(self.workspace)
        (self.parent_folder/'grid.binvox').write_bytes(b'parent')
        (self.folder/'grid.binvox').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'Contact source artifact'): latest(self.workspace)

    def test_record_is_immutable_and_index_cannot_claim_flight(self):
        publish(self.workspace,self.dossier,['grid.binvox'])
        with self.assertRaisesRegex(ValueError,'immutable'):publish(self.workspace,self.dossier,['grid.binvox'])
        path=evidence_root(self.workspace)/'latest.json'
        data=json.loads(path.read_text(encoding='utf-8'));data['executionEligible']=True
        path.write_text(json.dumps(data),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'scope'):latest(self.workspace)

    def test_asset_radius_conflict_retains_numeric_analysis_but_withholds_summary_candidate(self):
        grid=fixture(lambda x,y,z:z>=.25)
        values=grid['cellValues'];encoded=bytearray();bit=values[0];count=0
        for value in values:
            if value!=bit or count==255:encoded.extend((bit,count));bit=value;count=0
            count+=1
        encoded.extend((bit,count))
        n=grid['dimensions'];raw=('#binvox 1\ndim %d %d %d\ntranslate 0 0 0\nscale 1\ndata\n'%(n['x'],n['z'],n['y'])).encode()+encoded
        parent=dict(regionSnapshot=dict(envelope=ENVELOPE,observationCandidates=[dict(position=TARGET)]),regionDigest='synthetic')
        probe=dict(request=grid['request'],bodyAfter=dict(pose=BODY))
        result=build_dossier(self.identifier,self.reference,parent,probe,raw,'offline_parent',dict(assetLocalRadiusXYMeters=.6))
        self.assertEqual(result['analysis']['handoverSuggestion']['state'],'candidate')
        self.assertEqual(result['summary']['handoverSuggestion']['state'],'unknown')
        self.assertIsNone(result['summary']['handoverSuggestion']['minimumTestedRiseMeters'])
        self.assertFalse(result['executionEligible'])
        self.assertEqual(result['summary']['supportCandidate']['terrainSurfaceIntervalNed'],[.25,.5])
        scaled=build_dossier(self.identifier,self.reference,parent,probe,raw,'offline_parent',
            dict(assetLocalRadiusXYMeters=.2),dict(x=3.,y=1.,z=1.))
        self.assertEqual(scaled['summary']['handoverSuggestion']['state'],'unknown')
        self.assertIsNone(scaled['summary']['handoverSuggestion']['result'])

if __name__=='__main__':unittest.main()
