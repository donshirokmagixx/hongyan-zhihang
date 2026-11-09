"""Disposable package inventories; no real scene hashing, RPC, or control."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autms_runtime.deployment_fingerprint import fingerprint_deployment


class DeploymentFingerprintTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.workspace = Path(self.temporary.name)
        self.root = self.workspace/'A_No_CNN 150K/CityEnviron/WindowsNoEditor'
        self.root.mkdir(parents=True)
        self.assets = {'CityEnviron.exe': b'launcher',
            'CityEnviron/Binaries/Win64/CityEnviron.exe': b'executable',
            'CityEnviron/Content/Maps/City.umap': b'city-map',
            'CityEnviron/Plugins/AirSim/Content/Vehicles/BP_FlyingPawn.uasset': b'vehicle'}
        for name, value in self.assets.items(): self.write(name, value)
        self.ufs = 'Manifest_UFSFiles_Win64.txt'
        self.nonufs = 'Manifest_NonUFSFiles_Win64.txt'
        self.write(self.ufs, self.manifest(list(self.assets)[2:]))
        self.write(self.nonufs, self.manifest([list(self.assets)[1]]))

    def write(self, name, value):
        path = self.root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else value.encode('utf-8'))
        return path

    @staticmethod
    def manifest(paths):
        return ''.join(path+'\t2021-09-14T16:36:18.000Z\n' for path in paths)

    def codes(self, result): return [issue['code'] for issue in result['issues']]

    def test_complete_inventory_includes_manifests_launcher_and_referenced_assets(self):
        result = fingerprint_deployment(self.workspace)
        self.assertTrue(result['complete'])
        self.assertEqual(result['issues'], [])
        entries = {item['relativePath']: item for item in result['files']}
        self.assertEqual(set(entries), set(self.assets) | {self.ufs, self.nonufs})
        self.assertEqual(result['totalBytesHashed'], sum(item['bytes'] for item in entries.values()))
        for name, value in self.assets.items():
            self.assertEqual(entries[name]['sha256'], hashlib.sha256(value).hexdigest())
        self.assertEqual(result['inputManifestHashes'][self.ufs], entries[self.ufs]['sha256'])
        self.assertEqual({k: result['summary'][k] for k in ('exe','umap','vehicle','content')},
                         dict(exe=2, umap=1, vehicle=1, content=2))
        self.assertIn('not loaded-map identity', result['scope'])

    def test_digest_is_deterministic_and_excludes_file_mtimes(self):
        before = fingerprint_deployment(self.workspace)
        target = self.root/'CityEnviron.exe'
        stat = target.stat()
        os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns+10000000))
        after = fingerprint_deployment(self.workspace)
        self.assertEqual(before['inventoryDigest'], after['inventoryDigest'])
        self.assertNotEqual(before['files'][0]['mtimeNs'], after['files'][0]['mtimeNs'])

    def test_same_length_content_tampering_changes_digest(self):
        before = fingerprint_deployment(self.workspace)
        self.write('CityEnviron.exe', b'LAUNCHER')
        after = fingerprint_deployment(self.workspace)
        self.assertTrue(after['complete'])
        self.assertNotEqual(before['inventoryDigest'], after['inventoryDigest'])

    def test_missing_asset_and_missing_manifest_are_incomplete(self):
        (self.root/'CityEnviron/Content/Maps/City.umap').unlink()
        result = fingerprint_deployment(self.workspace)
        self.assertFalse(result['complete'])
        self.assertIn('missing_file', self.codes(result))
        (self.root/self.ufs).unlink()
        result = fingerprint_deployment(self.workspace)
        self.assertFalse(result['complete'])
        self.assertNotIn(self.ufs, result['inputManifestHashes'])

    def test_manifest_dates_are_not_mistaken_for_paths_or_hashes(self):
        self.write(self.ufs, self.manifest(['CityEnviron\\Content\\Maps\\City.umap']))
        result = fingerprint_deployment(self.workspace)
        self.assertTrue(result['complete'])
        self.assertIn('CityEnviron/Content/Maps/City.umap', [f['relativePath'] for f in result['files']])

    def test_absolute_drive_traversal_and_empty_components_are_rejected(self):
        for path in ('../outside', '/absolute', 'C:/absolute', 'C:relative', '\\\\server\\share\\a',
                     'CityEnviron/../escape', 'CityEnviron//empty', './same', 'file:stream'):
            with self.subTest(path=path):
                self.write(self.ufs, self.manifest([path]))
                result = fingerprint_deployment(self.workspace)
                self.assertFalse(result['complete'])
                self.assertIn('manifest_path_invalid', self.codes(result))

    def test_symlink_escape_never_hashes_outside_file(self):
        outside = self.workspace/'outside.bin'
        outside.write_bytes(b'outside secret')
        link = self.root/'linked.bin'
        try: link.symlink_to(outside)
        except (OSError, NotImplementedError): self.skipTest('Symlink creation unavailable')
        self.write(self.ufs, self.manifest(['linked.bin']))
        result = fingerprint_deployment(self.workspace)
        self.assertFalse(result['complete'])
        self.assertIn('path_outside_deployment', self.codes(result))
        self.assertNotIn('linked.bin', [f['relativePath'] for f in result['files']])

    def test_resolved_escape_is_rejected_even_without_symlink_privileges(self):
        outside=self.workspace/'outside.bin'
        outside.write_bytes(b'outside secret')
        self.write(self.ufs,self.manifest(['linked.bin']))
        resolve=Path.resolve
        target=self.root/'linked.bin'
        def resolved(path,*args,**kwargs):
            return outside if path==target else resolve(path,*args,**kwargs)
        with patch.object(Path,'resolve',resolved):
            result=fingerprint_deployment(self.workspace)
        self.assertFalse(result['complete'])
        self.assertIn('path_outside_deployment',self.codes(result))
        self.assertNotIn('linked.bin',[f['relativePath'] for f in result['files']])

    def test_duplicate_references_are_hashed_once_and_case_alias_is_rejected(self):
        path = 'CityEnviron/Content/Maps/City.umap'
        self.write(self.ufs, self.manifest([path, path]))
        result = fingerprint_deployment(self.workspace)
        self.assertTrue(result['complete'])
        self.assertEqual(sum(f['relativePath']==path for f in result['files']), 1)
        self.write(self.ufs, self.manifest([path, path.lower()]))
        result = fingerprint_deployment(self.workspace)
        self.assertFalse(result['complete'])
        self.assertIn('manifest_path_case_alias', self.codes(result))

    def test_byte_and_time_budgets_are_explicit_and_bounded(self):
        result = fingerprint_deployment(self.workspace, max_bytes=1)
        self.assertFalse(result['complete'])
        self.assertIn('byte_budget_exceeded', self.codes(result))
        self.assertLessEqual(result['totalBytesHashed'], 1)
        clock = iter(range(100))
        with patch('autms_runtime.deployment_fingerprint.time.monotonic', side_effect=lambda: next(clock)):
            result = fingerprint_deployment(self.workspace, max_seconds=.5)
        self.assertFalse(result['complete'])
        self.assertIn('time_budget_exceeded', self.codes(result))

    def test_invalid_budgets_and_malformed_manifests_fail_explicitly(self):
        for value in (True, -1, 1.5):
            with self.assertRaises(ValueError): fingerprint_deployment(self.workspace, max_bytes=value)
        for value in (True, 0, -1, float('nan'), float('inf'),10**1000):
            with self.assertRaises(ValueError): fingerprint_deployment(self.workspace, max_seconds=value)
        for value in ('not-tab-separated\n', 'file\t\n', b'\xff\xfe'):
            self.write(self.ufs, value)
            self.assertFalse(fingerprint_deployment(self.workspace)['complete'])

    def test_file_mutation_during_stream_is_not_given_a_successful_digest(self):
        target = self.root/'CityEnviron.exe'
        original = Path.open
        class MutatingStream:
            def __init__(self, stream): self.stream=stream; self.changed=False
            def __enter__(self): self.stream.__enter__(); return self
            def __exit__(self,*args): return self.stream.__exit__(*args)
            def fileno(self): return self.stream.fileno()
            def read(self,size):
                data=self.stream.read(size)
                if data and not self.changed:
                    self.changed=True
                    stat=target.stat()
                    os.utime(target,ns=(stat.st_atime_ns,stat.st_mtime_ns+10000000))
                return data
        def opened(path,*args,**kwargs):
            stream=original(path,*args,**kwargs)
            return MutatingStream(stream) if path==target else stream
        with patch.object(Path,'open',opened): result=fingerprint_deployment(self.workspace)
        self.assertFalse(result['complete'])
        self.assertIn('file_changed',self.codes(result))
        self.assertNotIn('CityEnviron.exe',[f['relativePath'] for f in result['files']])

    def test_unlisted_files_remain_outside_the_declared_inventory(self):
        before=fingerprint_deployment(self.workspace)
        self.write('unlisted-secret.bin',b'unlisted')
        after=fingerprint_deployment(self.workspace)
        self.assertTrue(after['complete'])
        self.assertEqual(before['inventoryDigest'],after['inventoryDigest'])
        self.assertNotIn('unlisted-secret.bin',[f['relativePath'] for f in after['files']])


if __name__=='__main__': unittest.main()
