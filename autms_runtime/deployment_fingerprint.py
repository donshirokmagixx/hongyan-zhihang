"""Read-only fingerprints of the fixed packaged CityEnviron inventory (3.8+).

``complete`` means every declared manifest entry and the fixed launcher were
read consistently within the budgets. It does not certify the currently loaded
map, collision meshes, vehicle dimensions, or flight clearance. Undeclared files
are outside this inventory; no recursive package extraction or RPC is performed.
"""
import hashlib
import json
import math
import os
from pathlib import Path, PureWindowsPath
import time


_ROOT_PARTS = ('A_No_CNN 150K', 'CityEnviron', 'WindowsNoEditor')
_MANIFESTS = ('Manifest_UFSFiles_Win64.txt', 'Manifest_NonUFSFiles_Win64.txt')
_LAUNCHER = 'CityEnviron.exe'
_CHUNK_BYTES = 1024 * 1024
_MAX_MANIFEST_BYTES = 8 * 1024 * 1024
_MAX_REFERENCES = 100000
_MAX_ISSUES = 100


def _canonical_path(value):
    if (not isinstance(value, str) or not value or value != value.strip() or
            any(ord(character) < 32 for character in value)):
        raise ValueError('Path must be a nonempty relative manifest path')
    windows = PureWindowsPath(value)
    value = value.replace('\\', '/')
    parts = value.split('/')
    if (windows.drive or windows.root or value.startswith('/') or
            any(part in ('', '.', '..') or ':' in part for part in parts)):
        raise ValueError('Absolute, drive, traversal, and empty path components are forbidden')
    return '/'.join(parts)


def _signature(stat):
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def _inventory_digest(files):
    # File mtimes are diagnostic metadata, not content identity or capture time.
    entries = [{key: item[key] for key in ('relativePath', 'bytes', 'sha256')}
               for item in sorted(files, key=lambda item: item['relativePath'])]
    encoded = json.dumps(entries, sort_keys=True, separators=(',', ':'),
                         ensure_ascii=False, allow_nan=False).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def fingerprint_deployment(workspace, max_bytes=8 * 1024 ** 3, max_seconds=45):
    """Hash only the fixed package manifests, launcher, and declared files.

    Manifest lines contain a relative path, a tab, and the packaging date. The
    date is not treated as a content hash. Missing files, unsafe paths, changing
    files, malformed manifests, and exhausted budgets produce bounded issues and
    ``complete=False``. Invalid API budget arguments raise ValueError. SHA-256 is
    streamed; incomplete/unstable files never receive a successful file entry.
    """
    if type(max_bytes) is not int or max_bytes < 0:
        raise ValueError('max_bytes must be a nonnegative integer')
    try:
        valid_seconds=type(max_seconds) in (int,float) and math.isfinite(max_seconds) and max_seconds>0
    except OverflowError:
        valid_seconds=False
    if not valid_seconds:
        raise ValueError('max_seconds must be positive and finite')
    workspace = Path(workspace).resolve()
    declared_root = workspace.joinpath(*_ROOT_PARTS)
    root = declared_root.resolve()
    files, issues, manifest_hashes = [], [], {}
    total_bytes = 0
    issue_count = 0
    stopped = False
    started = time.monotonic()

    def issue(code, relative_path=None, detail=None):
        nonlocal issue_count
        issue_count += 1
        if len(issues) < _MAX_ISSUES:
            item = dict(code=code)
            if relative_path is not None: item['relativePath'] = relative_path
            if detail is not None: item['detail'] = detail
            issues.append(item)

    def expired(relative_path):
        nonlocal stopped
        if stopped: return True
        if time.monotonic() - started >= max_seconds:
            issue('time_budget_exceeded', relative_path)
            stopped = True
        return stopped

    def hash_file(relative_path, retain=False):
        nonlocal total_bytes, stopped
        if expired(relative_path): return None, None
        path = root.joinpath(*relative_path.split('/'))
        try:
            resolved = path.resolve()
            resolved.relative_to(root)
            # A deployment-root symlink changing mid-inventory is not adopted.
            if declared_root.resolve() != root:
                issue('deployment_root_changed', relative_path)
                return None, None
            if not resolved.is_file():
                issue('missing_file', relative_path)
                return None, None
            before = resolved.stat()
            if retain and before.st_size > _MAX_MANIFEST_BYTES:
                issue('manifest_size_exceeded', relative_path)
                return None, None
            if before.st_size > max_bytes - total_bytes:
                issue('byte_budget_exceeded', relative_path)
                stopped = True
                return None, None
            hasher = hashlib.sha256()
            chunks = [] if retain else None
            count = 0
            with resolved.open('rb') as stream:
                if _signature(os.fstat(stream.fileno())) != _signature(before):
                    issue('file_changed', relative_path)
                    return None, None
                while True:
                    if expired(relative_path): return None, None
                    chunk = stream.read(min(_CHUNK_BYTES, max_bytes - total_bytes + 1))
                    if not chunk: break
                    if len(chunk) > max_bytes - total_bytes:
                        issue('byte_budget_exceeded', relative_path)
                        stopped = True
                        return None, None
                    if retain and count+len(chunk)>_MAX_MANIFEST_BYTES:
                        issue('manifest_size_exceeded', relative_path)
                        return None, None
                    total_bytes += len(chunk)
                    count += len(chunk)
                    hasher.update(chunk)
                    if chunks is not None: chunks.append(chunk)
                after_open = os.fstat(stream.fileno())
            after = resolved.stat()
            if (count != before.st_size or _signature(before) != _signature(after_open) or
                    _signature(before) != _signature(after) or path.resolve() != resolved):
                issue('file_changed', relative_path)
                return None, None
            entry = dict(relativePath=relative_path, bytes=count, mtimeNs=before.st_mtime_ns,
                         sha256=hasher.hexdigest())
            files.append(entry)
            return entry, b''.join(chunks) if chunks is not None else None
        except ValueError:
            issue('path_outside_deployment', relative_path)
        except (OSError, RuntimeError) as error:
            issue('file_read_error', relative_path, type(error).__name__)
        return None, None

    try:
        root.relative_to(workspace)
        root_ok = root.is_dir()
        if not root_ok: issue('deployment_root_unavailable')
    except ValueError:
        root_ok = False
        issue('deployment_root_outside_workspace')

    references = {}
    if root_ok:
        for name in _MANIFESTS:
            entry, raw = hash_file(name, retain=True)
            if entry is None: continue
            manifest_hashes[name] = entry['sha256']
            try:
                lines = raw.decode('utf-8-sig').splitlines()
            except UnicodeError:
                issue('manifest_encoding_invalid', name)
                continue
            if len(lines) > _MAX_REFERENCES:
                issue('manifest_entry_limit_exceeded', name)
                continue
            for index, line in enumerate(lines, start=1):
                if not line.strip(): continue
                fields = line.split('\t')
                if len(fields) != 2 or not fields[1].strip():
                    issue('manifest_line_invalid', name, 'line ' + str(index))
                    continue
                try:
                    relative = _canonical_path(fields[0])
                except ValueError:
                    issue('manifest_path_invalid', name, 'line ' + str(index))
                    continue
                key = relative.casefold()
                if key in references and references[key] != relative:
                    issue('manifest_path_case_alias', name, 'line ' + str(index))
                    continue
                if len(references) >= _MAX_REFERENCES and key not in references:
                    issue('manifest_entry_limit_exceeded', name)
                    break
                references[key] = relative
        for relative in (_LAUNCHER,) + _MANIFESTS:
            references.setdefault(relative.casefold(), relative)
        hashed = {item['relativePath'].casefold() for item in files}
        for relative in sorted(references.values()):
            if stopped: break
            if relative.casefold() not in hashed:
                hash_file(relative)
                hashed.add(relative.casefold())

    files.sort(key=lambda item: item['relativePath'])
    lowered = [item['relativePath'].casefold() for item in files]
    summary = dict(exe=sum(path.endswith('.exe') for path in lowered),
        umap=sum(path.endswith('.umap') for path in lowered),
        vehicle=sum(any(part in ('vehicle', 'vehicles') for part in path.split('/')) or
                    any(term in path.rsplit('/', 1)[-1] for term in ('flyingpawn', 'quad')) for path in lowered),
        content=sum('content' in path.split('/') for path in lowered),
        hashedFiles=len(files), expectedFiles=len(references), issueCount=issue_count,
        vehicleCountBasis='path names only; not measured geometry or collision envelope')
    return dict(schemaVersion='1.0', deploymentRoot=str(root), files=files,
        totalBytesHashed=total_bytes, complete=root_ok and issue_count == 0 and len(files) == len(references),
        issues=issues, inputManifestHashes=manifest_hashes, summary=summary,
        inventoryDigest=_inventory_digest(files),
        scope='manifest inventory only; not loaded-map identity, collision review or flight clearance')
