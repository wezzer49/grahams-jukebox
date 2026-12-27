"""Offscreen keyboard and mouse tests with a simulated NetworkManager."""

from queue import SimpleQueue
from threading import Event
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

import sk_wifi as wifi


HOME = "Test Wi-Fi"
PASSWORD = "example-test-password"
NETWORKS = [
    dict(name=HOME, signal=80, security="WPA3"),
    dict(name="Other", signal=30, security="WPA2"),
]


class SimulatedSetup:
    ssid = ""
    join_ok = True
    nets = NETWORKS

    def __init__(self):
        self.calls = []

    def current(self):
        self.calls.append("current")
        return self.ssid

    def scan(self, stop):
        self.calls.append("scan")
        return self.nets

    def join(self, ssid, password, security, stop):
        self.calls.append("join")
        self.joined = (ssid, password == PASSWORD, security)
        if self.join_ok:
            self.ssid = ssid
        return self.join_ok


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.network = SimulatedSetup()
        self.stop = Event()

    def run_job(self, job, data=None):
        events = SimpleQueue()
        wifi.work(job, events, self.stop, lambda: self.network, data)
        result = None if events.empty() else events.get()
        self.assertTrue(events.empty())
        self.assertNotIn(PASSWORD, repr(result))
        return result

    def test_status_checks_and_scans_are_read_only(self):
        self.assertEqual(self.run_job("check"), ("current", ""))
        self.network.ssid = HOME
        self.assertEqual(self.run_job("check"), ("current", HOME))
        self.assertEqual(self.run_job("scan"), ("list", NETWORKS))
        self.assertEqual(self.network.calls, ["current", "current", "scan"])

    def test_cancelled_jobs_do_not_attempt_connection(self):
        self.stop.set()
        self.assertIsNone(self.run_job("scan"))
        self.assertIsNone(self.run_job("join", (HOME, PASSWORD, "WPA3")))
        self.assertFalse(self.network.calls)

    def test_worker_errors_do_not_expose_credentials(self):
        with patch.object(self.network, "join", side_effect=ValueError(PASSWORD)):
            self.assertEqual(self.run_job("join", (HOME, PASSWORD, "WPA3"))[0], "error")
        with patch.object(self.network, "scan", side_effect=wifi._NetworkError("Wi-Fi is switched off.")):
            self.assertEqual(self.run_job("scan"), ("error", "Wi-Fi is switched off."))


class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["wifi-tests", "-platform", "offscreen"])

    def setUp(self):
        self.network = SimulatedSetup()
        self.panel = wifi.WifiPanel(network=lambda: self.network)
        self.addCleanup(self.dispose)
        self.panel.resize(600, 360)
        self.panel.show()
        self.wait_idle()

    def dispose(self):
        self.panel.close()
        self.panel.deleteLater()
        QTest.qWait(5)

    def wait_idle(self):
        deadline = time.monotonic() + 4
        while self.panel.busy and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertFalse(self.panel.busy)

    def test_offline_start_then_check_current_network(self):
        p = self.panel
        self.assertEqual(self.network.calls, ["current"])
        self.assertIn("offline", p.note.text())
        self.assertEqual(p.pages.currentIndex(), 0)
        self.assertTrue(p.manual.isVisible())
        available = []
        p.available.connect(available.append)
        self.network.ssid = HOME
        p.retry.click()
        self.wait_idle()
        self.assertEqual(available, [HOME])
        self.assertEqual(p.ssid, HOME)
        self.assertIn(HOME, p.status.text())
        self.assertEqual(self.network.calls, ["current", "current"])

    def test_manual_validation_and_join_without_exposing_password(self):
        p = self.panel
        connected = []
        p.connected.connect(connected.append)
        QTest.mouseClick(p.manual, Qt.MouseButton.LeftButton)
        self.wait_idle()
        self.assertEqual(p.networks.count(), 2)
        self.assertEqual(p.password.echoMode(), QLineEdit.EchoMode.Password)
        p.password.setText(PASSWORD)
        p.networks.setCurrentIndex(1)
        self.assertEqual(p.password.text(), "")
        p.networks.setCurrentIndex(0)
        QTest.keyClick(p.networks.lineEdit(), Qt.Key.Key_Return)
        self.assertTrue(p.password.hasFocus())
        p.password.setText("short")
        p.join_button.click()
        self.assertFalse(p.busy)
        self.assertNotIn("join", self.network.calls)
        self.assertIn("password", p.manual_info.text())
        p.password.setText(PASSWORD)
        QTest.keyClick(p.password, Qt.Key.Key_Return)
        self.assertEqual(p.password.text(), "")
        self.wait_idle()
        self.assertEqual(self.network.joined, (HOME, True, "WPA3"))
        self.assertEqual(connected, [HOME])
        self.assertNotIn(PASSWORD, p.status.text() + p.note.text())
        self.assertEqual(self.network.calls, ["current", "scan", "join"])

    def test_scan_again_or_back_clears_password(self):
        p = self.panel
        self.network.nets = []
        p.manual.click()
        self.wait_idle()
        self.assertEqual(p.networks.count(), 0)
        p.networks.setEditText("Hidden")
        p.password.setText(PASSWORD)
        self.network.nets = NETWORKS
        p.rescan.click()
        self.wait_idle()
        self.assertEqual(p.password.text(), "")
        self.assertEqual(p.networks.count(), 2)
        p.password.setText(PASSWORD)
        p.back.click()
        self.assertTrue(p.manual.isVisible())
        self.assertEqual(p.password.text(), "")
        self.assertEqual(self.network.calls, ["current", "scan", "scan"])

    def test_failed_join_allows_retry_and_hide_clears_password(self):
        p = self.panel
        self.network.join_ok = False
        p.manual.click()
        self.wait_idle()
        p.networks.setEditText("Hidden")
        p.password.setText(PASSWORD)
        p.join_button.click()
        self.wait_idle()
        self.assertEqual(self.network.joined, ("Hidden", True, "WPA2"))
        self.assertTrue(p.join_button.isVisible())
        self.assertEqual(p.networks.currentText(), "Hidden")
        self.assertEqual(p.password.text(), "")
        self.assertNotIn(PASSWORD, p.manual_info.text())
        p.password.setText(PASSWORD)
        p.hide()
        self.assertEqual(p.password.text(), "")
        self.assertFalse(p.poll.isActive())

    def test_cancellation_ignores_late_results(self):
        p = self.panel
        p.manual.click()
        events, stop = p.events, p.stop_event
        p.cancel.click()
        self.assertTrue(stop.is_set())
        self.assertFalse(p.busy)
        events.put(("success", "late message"))
        p.receive()
        self.assertIn("cancelled", p.status.text())
        self.assertTrue(p.manual.isVisible())
