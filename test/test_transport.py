"""验证连接身份、会话/步号和 Windows 启动重试边界。"""

import json
import socket
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from comesh.communicate_layer.protocol import ProtocolError, recv_frame, send_frame
from comesh.communicate_layer.topology import Link, load_profile, stage_chain
from comesh.communicate_layer.transport import Channel, Network
from _support import MemoryLog, make_config, message, tcp_pair


class ChannelTests(unittest.TestCase):
    def test_wrong_peer_session_type_or_step_is_rejected(self):
        for change in ({"src": "D"}, {"dst": "A"}, {"run_id": "old"},
                       {"type": "STOP"}, {"step_id": 2}):
            with self.subTest(change=change), tcp_pair() as (sender, receiver):
                channel = Channel(receiver, "C", "B", 1, MemoryLog())
                send_frame(sender, message("PROBE", **change))
                with self.assertRaises(ProtocolError):
                    channel.receive("PROBE", "test", 0)

    def test_control_message_cannot_smuggle_a_payload(self):
        with tcp_pair() as (sender, receiver):
            channel = Channel(receiver, "C", "B", 1, MemoryLog())
            send_frame(sender, message(dtype="f32le", shape=[1, 1]), b"abcd")
            with self.assertRaises(ProtocolError):
                channel.receive("HELLO", "test", 0)

    def test_abandoned_connection_does_not_poison_startup(self):
        nodes, links = load_profile("loopback")
        log = MemoryLog()
        net = Network("B", nodes, links, 3, 1, log)
        net.deadline = time.monotonic() + 3
        try:
            listener = net._listener(Link("P", "B", 0))
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(net._accept, Link("P", "B", 0), listener)
                # 模拟拨号端放弃首次连接；后续正确 HELLO 仍应能建立链路。
                abandoned = socket.create_connection(listener.getsockname(), timeout=1)
                abandoned.close()
                with socket.create_connection(listener.getsockname(), timeout=1) as client:
                    send_frame(client, message(src="P", dst="B", run_id="startup", hello_id="a" * 32))
                    ack = recv_frame(client)
                    self.assertEqual(ack.header["type"], "HELLO_ACK")
                    self.assertEqual(future.result(timeout=2).peer, "P")
            self.assertTrue(any(event["event"] == "handshake_retry" for event in log.events))
        finally:
            net.close()


class TopologyTests(unittest.TestCase):
    def test_profiles_match_course_addresses_and_ports(self):
        local, local_links = load_profile("loopback")
        lan, lan_links = load_profile("lan")
        self.assertEqual(set(local.values()), {"127.0.0.1"})
        self.assertEqual(lan, {"A": "192.168.10.10", "P": "192.168.20.10",
                               "B": "192.168.20.11", "C": "192.168.20.12"})
        self.assertEqual(local_links, lan_links)
        self.assertEqual([link.port for link in local_links], [5000, 5001, 5002, 5004])
        self.assertEqual(stage_chain(local_links), ("B", "C"))

    def test_stage_order_must_match_links(self):
        with tempfile.TemporaryDirectory() as directory:
            path = make_config(Path(directory))
            data = json.loads(path.read_text(encoding="utf-8"))
            data["stages"] = ["C", "B"]
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_profile("loopback", path)

    def test_conflicting_listener_and_offset_overflow_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = make_config(Path(directory))
            data = json.loads(path.read_text(encoding="utf-8"))
            data["links"][1]["port"] = data["links"][0]["port"]
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_profile("loopback", path)
        with self.assertRaises(ValueError):
            load_profile("loopback", port_offset=65535)
