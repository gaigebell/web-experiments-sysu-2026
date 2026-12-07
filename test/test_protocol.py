"""在真实 TCP 上验证帧边界与拒绝非法报文的行为，保留开工包 M0 覆盖。"""

import json
import socket
import struct
import time
import unittest

from comesh.communicate_layer.protocol import MAX_HEADER, MAX_PAYLOAD, ProtocolError, encode_frame, recv_frame, send_frame
from _support import message, tcp_pair


class ProtocolTests(unittest.TestCase):
    def test_fragmented_and_consecutive_frames(self):
        payload = struct.pack("<ff", 1.25, -2.5)
        control = encode_frame(message())
        tensor = encode_frame(message("ACTIVATION", step_id=1, dtype="f32le", shape=[1, 2]), payload)
        with tcp_pair() as (sender, receiver):
            class ShortReads:
                def recv(self, size):
                    return receiver.recv(min(size, 3))
            sender.sendall(control + tensor)
            first, second = recv_frame(ShortReads()), recv_frame(ShortReads())
        self.assertEqual(first.header["type"], "HELLO")
        self.assertEqual(first.wire_bytes, len(control))
        self.assertEqual(second.header["step_id"], 1)
        self.assertEqual(second.payload, payload)
        self.assertEqual(second.wire_bytes, len(tensor))

    def test_same_tcp_connection_carries_return_message(self):
        with tcp_pair() as (sender, receiver):
            sent = send_frame(sender, message())
            self.assertEqual(recv_frame(receiver).wire_bytes, sent)
            send_frame(receiver, message("READY", src="C", dst="B"))
            self.assertEqual(recv_frame(sender).header["type"], "READY")

    def test_oversize_prefix_is_rejected_before_reading_body(self):
        with tcp_pair() as (sender, receiver):
            sender.sendall(struct.pack("!I", MAX_HEADER + 1))
            with self.assertRaises(ProtocolError):
                recv_frame(receiver)

    def test_oversize_payload_is_rejected_before_reading_body(self):
        raw = json.dumps(message(payload_len=MAX_PAYLOAD + 4)).encode()
        with tcp_pair() as (sender, receiver):
            sender.sendall(struct.pack("!I", len(raw)) + raw)
            with self.assertRaises(ProtocolError):
                recv_frame(receiver)

    def test_bad_tensor_size_is_rejected_before_sending(self):
        with self.assertRaises(ProtocolError):
            encode_frame(message("ACTIVATION", dtype="f32le", shape=[1, 2]), b"abcd")

    def test_wrong_version_is_rejected(self):
        with self.assertRaises(ProtocolError):
            encode_frame(message(version=2))

    def test_boolean_step_is_not_an_integer_step(self):
        with self.assertRaises(ProtocolError):
            encode_frame(message(step_id=True))

    def test_partial_frame_followed_by_close(self):
        with tcp_pair() as (sender, receiver):
            sender.sendall(encode_frame(message())[:-1])
            sender.shutdown(socket.SHUT_WR)
            with self.assertRaises(EOFError):
                recv_frame(receiver)

    def test_invalid_json_utf8_and_duplicate_fields(self):
        for raw in (b"\xff", b"{", b'{"version":1,"version":1}'):
            with self.subTest(raw=raw), tcp_pair() as (sender, receiver):
                sender.sendall(struct.pack("!I", len(raw)) + raw)
                with self.assertRaises(ProtocolError):
                    recv_frame(receiver)

    def test_incomplete_frame_has_a_deadline_and_restores_timeout(self):
        with tcp_pair() as (sender, receiver):
            sender.sendall(b"\x00")
            started = time.monotonic()
            with self.assertRaises(TimeoutError):
                recv_frame(receiver, deadline=started + 0.1)
            self.assertLess(time.monotonic() - started, 1)
            self.assertEqual(receiver.gettimeout(), 2)
