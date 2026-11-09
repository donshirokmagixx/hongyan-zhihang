"""Read IPv4 TCP listener ownership directly from Windows IP Helper.

The result is a snapshot, not a process-generation identity. Callers must still
verify the returned process identity before taking an action on that process.
"""
import ctypes
from functools import lru_cache
import os
import socket


_ERROR_INSUFFICIENT_BUFFER = 122
_TCP_TABLE_OWNER_PID_LISTENER = 3
_MIB_TCP_STATE_LISTEN = 2
_INITIAL_TABLE_BYTES = 4096
_MAX_TABLE_BYTES = 8 * 1024 * 1024
_MAX_TABLE_ATTEMPTS = 5
_DWORD = ctypes.c_uint32


class _TcpRowOwnerPid(ctypes.Structure):
    _fields_ = [(name, _DWORD) for name in (
        'dwState', 'dwLocalAddr', 'dwLocalPort', 'dwRemoteAddr',
        'dwRemotePort', 'dwOwningPid')]


class _TcpTableOwnerPid(ctypes.Structure):
    _fields_ = [('dwNumEntries', _DWORD), ('table', _TcpRowOwnerPid * 1)]


# Let ctypes determine native alignment, including any padding before/between
# rows, instead of assuming the count is immediately followed by packed rows.
_TABLE_OFFSET = _TcpTableOwnerPid.table.offset
_ROW_BYTES = ctypes.sizeof(_TcpRowOwnerPid)


def _validate_port(port):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('A TCP port from 1 to 65535 is required')


@lru_cache(maxsize=1)
def _get_extended_tcp_table():
    api = ctypes.WinDLL('iphlpapi', use_last_error=True).GetExtendedTcpTable
    api.argtypes = [ctypes.c_void_p, ctypes.POINTER(_DWORD), ctypes.c_int,
                    _DWORD, ctypes.c_int, _DWORD]
    api.restype = _DWORD
    return api


def _read_listener_table(api):
    capacity = _INITIAL_TABLE_BYTES
    for _ in range(_MAX_TABLE_ATTEMPTS):
        table = ctypes.create_string_buffer(capacity)
        size = _DWORD(capacity)
        result = api(table, ctypes.byref(size), False, socket.AF_INET,
                     _TCP_TABLE_OWNER_PID_LISTENER, 0)
        if result == 0:
            if not _TABLE_OFFSET <= size.value <= capacity:
                raise ValueError('Invalid IPv4 listener table size')
            return table.raw[:size.value]
        if result != _ERROR_INSUFFICIENT_BUFFER:
            # This API returns its error code; GetLastError is not its result.
            raise ctypes.WinError(result)
        capacity = max(size.value, capacity * 2)
        if capacity > _MAX_TABLE_BYTES:
            raise ValueError('IPv4 listener table exceeds the size limit')
    raise ValueError('IPv4 listener table kept growing during lookup')


def _listener_pid_from_table(table, port):
    """Parse one native MIB_TCPTABLE_OWNER_PID snapshot without OS calls."""
    _validate_port(port)
    if not _TABLE_OFFSET <= len(table) <= _MAX_TABLE_BYTES:
        raise ValueError('Invalid IPv4 listener table size')
    count = _DWORD.from_buffer_copy(table).value
    if count > (len(table) - _TABLE_OFFSET) // _ROW_BYTES:
        raise ValueError('Truncated IPv4 listener table')
    owners = set()
    for index in range(count):
        row = _TcpRowOwnerPid.from_buffer_copy(
            table, _TABLE_OFFSET + index * _ROW_BYTES)
        # Ports occupy only the low 16 bits of the DWORD, in network order.
        if (row.dwState == _MIB_TCP_STATE_LISTEN and
                socket.ntohs(row.dwLocalPort & 0xffff) == port):
            if row.dwOwningPid <= 0:
                raise ValueError('IPv4 listener has no positive process ID')
            owners.add(int(row.dwOwningPid))
    if len(owners) != 1:
        raise ValueError('Expected one IPv4 listener owner for TCP port %s; found %s'
                         % (port, len(owners)))
    return owners.pop()


def listener_pid(port):
    """Return the unique positive PID listening on an IPv4 TCP port.

    Duplicate listening endpoints belonging to one PID are accepted. Missing,
    ambiguous, invalid, or malformed ownership raises ValueError; native API
    failures raise OSError. No shell, connection, or process mutation is used.
    """
    _validate_port(port)
    if os.name != 'nt':
        raise ValueError('IPv4 listener identity requires Windows')
    return _listener_pid_from_table(
        _read_listener_table(_get_extended_tcp_table()), port)
