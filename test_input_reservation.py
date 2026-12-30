"""No device required. Check the final boundary before scrcpy input."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock, patch

import tc_stream


class InputReservation(unittest.TestCase):
    @patch.dict(tc_stream.config, {"yield_lock": "other_job.lock"})
    def test_status_and_controller_overlap(self):
        stream = tc_stream.Live.__new__(tc_stream.Live)
        probing, release, sampling = Event(), Event(), Event()

        def probe(*args):
            probing.set()
            self.assertTrue(release.wait(3))
            return "idle"

        def sample():
            sampling.set()
            stream.check_idle()

        with patch.object(tc_stream, "ad", side_effect=probe) as adb:
            with ThreadPoolExecutor(2) as pool:
                first = pool.submit(stream.check_idle)
                self.assertTrue(probing.wait(3))
                second = pool.submit(sample)
                self.assertTrue(sampling.wait(3))
                release.set()
                first.result()
                second.result()
            self.assertEqual(adb.call_count, 2)

    @patch.dict(tc_stream.config, {"yield_lock": "other_job.lock"})
    def test_reservation_latches_until_new_session(self):
        for method, args in (("click", (1, 2)), ("swipe", (1, 2, 3))):
            stream = tc_stream.Live.__new__(tc_stream.Live)
            stream.ctrl = Mock()
            stream.get = Mock()
            with patch.object(tc_stream, "ad", side_effect=["idle", "", "idle"]) as probe:
                stream.check_idle()
                for _ in range(2):
                    with self.assertRaises(RuntimeError):
                        getattr(stream, method)(*args)
                stream.ctrl.sendall.assert_not_called()
                stream.get.assert_not_called()
                self.assertEqual(probe.call_count, 2)
                tc_stream.Live.__new__(tc_stream.Live).check_idle()

    @patch.dict(tc_stream.config, {"yield_lock": "../bad.lock"})
    def test_invalid_name_never_sent_to_device(self):
        with patch.object(tc_stream, "ad") as probe:
            with self.assertRaises(ValueError):
                tc_stream.Live.__new__(tc_stream.Live).check_idle()
            probe.assert_not_called()

    @patch.dict(tc_stream.config, {}, clear=True)
    def test_unconfigured_does_not_poll(self):
        with patch.object(tc_stream, "ad") as probe:
            tc_stream.Live.__new__(tc_stream.Live).check_idle()
            probe.assert_not_called()
