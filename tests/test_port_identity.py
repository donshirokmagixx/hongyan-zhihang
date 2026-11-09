"""Native listener lookup: disposable loopback sockets and bounded table fixtures."""
import ctypes
import os
import socket
import struct
import unittest
from unittest.mock import patch

from autms_runtime import port_identity as ports


def table_bytes(*rows):
    """Build the documented Windows DWORD layout independently of the parser."""
    return struct.pack('<I', len(rows)) + b''.join(
        struct.pack('<6I', state, address, socket.htons(port) | high_bits,
                    0, 0, pid)
        for state, address, port, pid, high_bits in rows)


class ListenerTableTests(unittest.TestCase):
    def test_native_layout_network_order_and_unique_pid_across_interfaces(self):
        self.assertEqual(ports._TABLE_OFFSET, 4)
        self.assertEqual(ports._ROW_BYTES, 24)
        raw = table_bytes((2, 0, 41451, 71, 0xabcd0000),
                          (2, 0x0100007f, 41451, 71, 0),
                          (5, 0, 41451, 99, 0),
                          (2, 0, 41452, 99, 0))
        self.assertEqual(ports._listener_pid_from_table(raw, 41451), 71)

    def test_missing_conflicting_or_zero_owner_is_rejected(self):
        for raw in (table_bytes(), table_bytes((5, 0, 42131, 71, 0)),
                    table_bytes((2, 0, 42131, 71, 0), (2, 0, 42131, 72, 0)),
                    table_bytes((2, 0, 42131, 0, 0)),
                    table_bytes((2, 0, 42131, 71, 0), (2, 0, 42131, 0, 0))):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                ports._listener_pid_from_table(raw, 42131)

    def test_truncated_or_excessive_table_is_rejected(self):
        for raw in (b'', b'\0\0\0', struct.pack('<I', 0xffffffff),
                    table_bytes((2, 0, 42131, 71, 0))[:-1],
                    bytes(ports._MAX_TABLE_BYTES + 1)):
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                ports._listener_pid_from_table(raw, 42131)

    def test_invalid_ports_do_not_call_native_api(self):
        with patch.object(ports, '_get_extended_tcp_table') as native:
            for port in (None, True, False, 0, -1, 65536, '41451', 41451.0):
                with self.subTest(port=port), self.assertRaises(ValueError):
                    ports.listener_pid(port)
            native.assert_not_called()

    def test_buffer_growth_retries_with_listener_class_and_ipv4(self):
        raw = table_bytes((2, 0, 42131, 71, 0))
        capacities = []

        def api(buffer, size_ptr, ordered, family, table_class, reserved):
            self.assertEqual((ordered, family, table_class, reserved),
                             (False, socket.AF_INET, 3, 0))
            size = ctypes.cast(size_ptr, ctypes.POINTER(ports._DWORD)).contents
            capacities.append(size.value)
            if len(capacities) == 1:
                size.value = 6000
                return 122
            ctypes.memmove(buffer, raw, len(raw))
            size.value = len(raw)
            return 0

        self.assertEqual(ports._listener_pid_from_table(
            ports._read_listener_table(api), 42131), 71)
        self.assertEqual(capacities, [4096, 8192])

    def test_growth_limit_and_retry_limit_are_enforced(self):
        calls = []

        def oversized(buffer, size_ptr, *args):
            calls.append(1)
            ctypes.cast(size_ptr, ctypes.POINTER(ports._DWORD)).contents.value = (
                ports._MAX_TABLE_BYTES + 1)
            return 122

        with self.assertRaises(ValueError):
            ports._read_listener_table(oversized)
        self.assertEqual(len(calls), 1)
        calls.clear()

        def growing(buffer, size_ptr, *args):
            calls.append(1)
            return 122

        with self.assertRaises(ValueError):
            ports._read_listener_table(growing)
        self.assertEqual(len(calls), ports._MAX_TABLE_ATTEMPTS)

    def test_success_with_impossible_size_is_rejected(self):
        for reported in (0, 3, 4097):
            def api(buffer, size_ptr, *args):
                ctypes.cast(size_ptr, ctypes.POINTER(ports._DWORD)).contents.value = reported
                return 0

            with self.subTest(size=reported), self.assertRaises(ValueError):
                ports._read_listener_table(api)

    @unittest.skipUnless(os.name == 'nt', 'Windows native error translation')
    def test_native_return_code_is_preserved(self):
        with self.assertRaises(OSError) as raised:
            ports._read_listener_table(lambda *args: 5)
        self.assertEqual(raised.exception.winerror, 5)


@unittest.skipUnless(os.name == 'nt', 'Windows IP Helper')
class NativeListenerTests(unittest.TestCase):
    def test_disposable_loopback_listener_is_current_process(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
            # A bound socket is not yet a listening TCP endpoint.
            with self.assertRaises(ValueError):
                ports.listener_pid(port)
            listener.listen(1)
            with patch('subprocess.Popen', side_effect=AssertionError('No child process')):
                self.assertEqual(ports.listener_pid(port), os.getpid())
        with self.assertRaises(ValueError):
            ports.listener_pid(port)


if __name__ == '__main__':
    unittest.main()
