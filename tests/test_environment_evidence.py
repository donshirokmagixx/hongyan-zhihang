"""Immutable read-only evidence store checks with disposable tiny files."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autms_runtime.environment_evidence import evidence_root,file_digest,latest,publish,summarize,SCOPE

class EnvironmentEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.id='environment-'+'a'*32
        self.folder=evidence_root(self.root)/self.id;self.folder.mkdir(parents=True)
        self.file=self.folder/'collision.binvox';self.file.write_bytes(b'synthetic-only')
        self.dossier=dict(id=self.id,recordedAt='2026-10-26T00:00:00Z',scope=SCOPE,executionEligible=False,
            summary=dict(status='unknown'),sceneProcessIdentity=dict(pid=123,creationTicks='1',executable='test'),
            artifacts=[dict(file='collision.binvox',sha256=file_digest(self.file))])

    def test_missing_record_is_explicit_empty(self):
        self.assertEqual(latest(self.root),dict(evidence=None))

    def test_published_snapshot_has_bound_hash_and_process_generation(self):
        record=publish(self.root,self.dossier)
        with patch('autms_runtime.environment_evidence.generation_alive',return_value=True):
            result=latest(self.root)['evidence']
        self.assertEqual(result['artifactSha256'],record['artifactSha256'])
        self.assertEqual(result['currentProcessAssociation'],'same_process_generation')
        self.assertFalse(result['executionEligible'])

    def test_exited_process_does_not_make_history_current(self):
        publish(self.root,self.dossier)
        with patch('autms_runtime.environment_evidence.generation_alive',return_value=False):
            self.assertEqual(latest(self.root)['evidence']['currentProcessAssociation'],'historical_or_unknown')

    def test_mutated_dossier_or_original_grid_is_rejected(self):
        publish(self.root,self.dossier)
        original=(self.folder/'dossier.json').read_bytes()
        (self.folder/'dossier.json').write_bytes(original+b' ')
        with self.assertRaisesRegex(ValueError,'hash mismatch'): latest(self.root)
        (self.folder/'dossier.json').write_bytes(original)
        self.file.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'source artifact hash'): latest(self.root)

    def test_immutable_dossier_cannot_be_overwritten(self):
        publish(self.root,self.dossier)
        with self.assertRaisesRegex(ValueError,'immutable'): publish(self.root,self.dossier)

    def test_index_path_traversal_and_scope_change_are_rejected(self):
        publish(self.root,self.dossier)
        path=evidence_root(self.root)/'latest.json'
        original=json.loads(path.read_text(encoding='utf-8'))
        for changes in (dict(id='../escape'),dict(scope='flight_authority'),dict(executionEligible=True)):
            path.write_text(json.dumps(dict(original,**changes)),encoding='utf-8')
            with self.assertRaises(ValueError): latest(self.root)

    def test_collision_snapshot_never_promotes_other_readiness_gates(self):
        deployment=dict(complete=True,files=[{}],totalBytesHashed=12)
        probe=dict(registration=dict(state='verified'),gridSummary=dict(cellCount=4,occupiedCellCount=1),
            candidates=[dict(candidateId='takeoff-transition',status='blocked')])
        frozen=copy.deepcopy(probe)
        summary=summarize(deployment,probe,True)
        self.assertEqual(next(g for g in summary['gates'] if g['id']=='collision_snapshot')['state'],'blocked')
        self.assertTrue(all(g['state']=='unknown' for g in summary['gates'] if g['id'] in ('ground_reference','collision_envelope','corridor_review')))
        self.assertEqual(probe,frozen)

if __name__=='__main__': unittest.main()
