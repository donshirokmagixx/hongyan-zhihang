"""Disposable wrapper persistence checks, never real human annotations.

The authoritative parent reader is explicitly mocked with synthetic inputs;
production import/receipt/file handling and pure review validation are exercised.
"""
import copy
from datetime import datetime, timedelta
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch


ROOT=Path(__file__).resolve().parents[1]

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

WORKSPACE=load('synthetic_review_workspace',ROOT/'research/semantic_review_20261106/workspace.py')
_FIXTURES=load('synthetic_review_workspace_fixtures',ROOT/'tests/test_semantic_review.py')


class ReviewWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'workspace';self.root.mkdir()
        self.parent=self.root/'parent';self.parent.mkdir()
        self.output=self.root/'versions'
        self.fixture=_FIXTURES.SemanticReviewTests();self.fixture.setUp()
        self.payload=copy.deepcopy(self.fixture.payload)
        self.payload_path=self.root/'payload.json';self.write_payload()
        self.write(self.root/'criterion.json',self.fixture.criterion)
        self.write(self.parent/'source_index.json',[dict(rowId='row-1',fixture=True)])
        self.write(self.parent/'source_files.json',dict(synthetic='source hashes'))
        self.parent_before=self.hashes(self.parent)
        self.inputs=dict(manifest=self.fixture.manifest,labels=self.fixture.labels,
            target_spec=self.fixture.spec,dimensions=self.fixture.dimensions,
            parent_package_sha256=self.fixture.parent)
        self.parent_reader=Mock(return_value=self.inputs)
        self.now=datetime.fromisoformat(_FIXTURES.NOW)
        self.clock=Mock();self.clock.now.return_value=self.now
        for name,value in [('FOLDER',self.root),('PARENT',self.parent),
                           ('parent_inputs',self.parent_reader),('datetime',self.clock)]:
            handle=patch.object(WORKSPACE,name,value);handle.start();self.addCleanup(handle.stop)

    @staticmethod
    def write(path,value):
        path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')

    def write_payload(self):self.write(self.payload_path,self.payload)

    @staticmethod
    def hashes(folder):
        return {path.relative_to(folder).as_posix():WORKSPACE.file_hash(path)
            for path in folder.rglob('*') if path.is_file()}

    def run_import(self):return WORKSPACE.import_review(self.payload_path,self.output)

    def assert_no_half_version(self):
        self.assertFalse(self.output.exists() and list(self.output.glob('.pending-*')))
        self.assertFalse(self.output.exists() and list(self.output.glob('dataset-*')))
        self.assertEqual(self.parent_before,self.hashes(self.parent))

    def rehash_receipt(self,folder,name):
        receipt=WORKSPACE.read(folder/'version.json')
        receipt['files'][name]=WORKSPACE.file_hash(folder/name)
        self.write(folder/'version.json',receipt)

    def test_draft_repeat_across_clock_changes_preserves_every_saved_byte(self):
        result=self.run_import();folder=Path(result['path']);before=self.hashes(folder)
        self.clock.now.return_value=self.now+timedelta(days=1)
        repeated=self.run_import()
        self.assertFalse(result['repeated']);self.assertTrue(repeated['repeated'])
        self.assertEqual(before,self.hashes(folder))
        self.assertEqual(self.parent_before,self.hashes(self.parent))
        self.assertTrue(all(label['reviewStatus']=='pending' for label in WORKSPACE.read(folder/'labels.json')))
        self.assertTrue(all(label['state']=='unknown' for label in WORKSPACE.read(folder/'label_audit.json')['labels']))
        self.assertFalse(WORKSPACE.read(folder/'review_record.json')['runtimeEvidenceProduced'])
        self.assertEqual(WORKSPACE.read(folder/'manifest.json')['rows'],self.fixture.manifest['rows'])

    def test_same_request_id_with_changed_content_does_not_overwrite(self):
        folder=Path(self.run_import()['path']);before=self.hashes(folder)
        self.payload['annotations'][0]['reason']='Different synthetic explanation'
        self.write_payload()
        with self.assertRaises(ValueError):self.run_import()
        self.assertEqual(before,self.hashes(folder))

    def test_each_core_file_cannot_be_replaced_even_with_updated_receipt_hash(self):
        folder=Path(self.run_import()['path'])
        for name in ('manifest.json','labels.json','target_spec.json','partition_audit.json','label_audit.json','review_record.json'):
            before=(folder/name).read_bytes();receipt_before=(folder/'version.json').read_bytes()
            value=WORKSPACE.read(folder/name)
            if isinstance(value,list):value=[]
            else:value['syntheticTamper']=True
            self.write(folder/name,value);self.rehash_receipt(folder,name)
            with self.subTest(file=name),self.assertRaises(ValueError):self.run_import()
            (folder/name).write_bytes(before);(folder/'version.json').write_bytes(receipt_before)
        self.assertTrue(self.run_import()['repeated'])

    def test_source_indexes_must_still_match_the_actual_parent_bytes(self):
        folder=Path(self.run_import()['path'])
        for name in ('source_index.json','source_files.json'):
            before=(folder/name).read_bytes();receipt_before=(folder/'version.json').read_bytes()
            self.write(folder/name,dict(wrongRun='synthetic-other-run'));self.rehash_receipt(folder,name)
            with self.subTest(file=name),self.assertRaises(ValueError):self.run_import()
            (folder/name).write_bytes(before);(folder/'version.json').write_bytes(receipt_before)
        self.assertEqual(self.parent_before,self.hashes(self.parent))

    def test_wrong_parent_and_image_bindings_fail_before_creating_a_version(self):
        for field in ('parentPackageSha256','parentTargetSpecHash','criterionSha256'):
            payload=copy.deepcopy(self.payload);payload[field]='f'*64;self.write(self.payload_path,payload)
            with self.subTest(field=field),self.assertRaises(ValueError):self.run_import()
            self.assert_no_half_version()
        payload=copy.deepcopy(self.payload);payload['annotations'][0]['imageSha256']='f'*64
        self.write(self.payload_path,payload)
        with self.assertRaises(ValueError):self.run_import()
        self.assert_no_half_version()

    def test_outside_or_equal_output_root_is_rejected_without_writing(self):
        for target in (self.root,self.root.parent/'outside'):
            with self.subTest(target=str(target)),self.assertRaises(ValueError):
                WORKSPACE.import_review(self.payload_path,target)
        self.assertFalse((self.root.parent/'outside').exists())
        self.assert_no_half_version()

    def test_oversized_input_is_rejected_before_the_parent_reader(self):
        self.payload_path.write_bytes(b' '*(1024*1024+1))
        with self.assertRaises(ValueError):self.run_import()
        self.parent_reader.assert_not_called();self.assert_no_half_version()

    def test_duplicate_keys_and_nonfinite_json_do_not_enter_parent_or_version(self):
        for raw in ('{"mode":"draft","mode":"human_review"}','{"value":NaN}'):
            self.payload_path.write_text(raw,encoding='utf-8')
            with self.subTest(raw=raw),self.assertRaises(ValueError):self.run_import()
            self.assert_no_half_version()
        self.parent_reader.assert_not_called()

    def test_destination_appearing_after_writes_is_preserved_and_temp_is_removed(self):
        original=WORKSPACE.save
        destination=self.output/('dataset-'+self.payload['requestId'][7:])
        def save_then_race(path,value):
            original(path,value)
            if path.name=='version.json':
                destination.mkdir();(destination/'sentinel.txt').write_bytes(b'concurrent owner')
        with patch.object(WORKSPACE,'save',side_effect=save_then_race),self.assertRaises(ValueError):
            self.run_import()
        self.assertEqual((destination/'sentinel.txt').read_bytes(),b'concurrent owner')
        self.assertEqual(list(destination.iterdir()),[destination/'sentinel.txt'])
        self.assertEqual(list(self.output.glob('.pending-*')),[])
        self.assertEqual(self.parent_before,self.hashes(self.parent))

    def test_json_write_failure_leaves_no_half_version_and_retry_can_complete(self):
        original=WORKSPACE.save
        def fail_labels(path,value):
            if path.name=='labels.json':raise OSError('synthetic write interruption')
            return original(path,value)
        with patch.object(WORKSPACE,'save',side_effect=fail_labels),self.assertRaises(OSError):self.run_import()
        self.assert_no_half_version()
        self.assertFalse(self.run_import()['repeated'])

    def test_source_copy_failure_is_cleaned_and_does_not_change_the_parent(self):
        original=Path.write_bytes
        def fail_copy(path,data):
            if path.name=='source_index.json' and path.parent.name.startswith('.pending-'):
                raise OSError('synthetic source copy failure')
            return original(path,data)
        with patch.object(Path,'write_bytes',new=fail_copy),self.assertRaises(OSError):self.run_import()
        self.assert_no_half_version()
        self.assertFalse(self.run_import()['repeated'])

    def test_rename_failure_is_cleaned_and_retry_does_not_reuse_half_files(self):
        with patch.object(Path,'rename',side_effect=PermissionError('synthetic rename failure')),self.assertRaises(PermissionError):
            self.run_import()
        self.assert_no_half_version()
        self.assertFalse(self.run_import()['repeated'])

    def test_receipt_mode_authority_file_set_and_raw_digest_tampering_are_rejected(self):
        folder=Path(self.run_import()['path']);original=(folder/'version.json').read_bytes()
        mutations=[lambda value:value.update(mode='human_review'),
                   lambda value:value.update(acceptedAsCompletionEvidence=True),
                   lambda value:value['files'].update({'../outside.json':'0'*64}),
                   lambda value:value['files'].update({'labels.json':'0'*64})]
        for mutate in mutations:
            value=json.loads(original);mutate(value);self.write(folder/'version.json',value)
            with self.subTest(mutation=str(mutate)),self.assertRaises(ValueError):self.run_import()
            (folder/'version.json').write_bytes(original)


if __name__=='__main__':unittest.main()
