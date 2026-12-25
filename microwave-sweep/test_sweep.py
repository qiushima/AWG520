import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import csv
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import microwave as m
import sweep_gui as ui


class Instrument:
    def __init__(self, lock):
        self.lock = lock
        self.hz = 6.2e9
        self.commands = []
        self.writes = []
        self.local = []
        self.rf = True
        self.power = "10"
        self.auto = "1"
        self.reference = "EXT"

    def query(self, cmd):
        self.commands.append(cmd)
        if self.lock:
            return {"*IDN?":"Stanford Research Systems,SR830,1,1", "OFLT?":"0",
                    "OFSL?":"3", "SNAP? 1,2,3,4":"1,0,1,0"}[cmd]
        return {"*IDN?":"HEWLETT-PACKARD,83650B,1,1", "FREQ:MODE?":"CW", "POW:STAT?":str(int(self.rf)), "STAT:QUES:COND?":"0",
                "FREQ:CW?":str(self.hz), "*OPC?":"1", "POW:LEV?": self.power,
                "ROSC:SOUR?": self.reference, "ROSC:SOUR:AUTO?": self.auto}[cmd]

    def write(self, cmd):
        assert not self.lock
        self.writes.append(cmd)
        if cmd in ("POW:STAT OFF", "POW:STAT ON"):
            self.rf = cmd.endswith(" ON")
            return
        assert cmd.startswith("FREQ:CW ")
        self.hz = float(cmd.split()[1])

    def control_ren(self, mode):
        self.local.append(mode)

    def close(self):
        pass


class TestSweep(unittest.TestCase):
    def test_pause_after_each_read(self):
        lock, source = Instrument(True), Instrument(False)
        info = m.check_pair(lock, source)
        log = []
        stop = threading.Event()

        def wait(seconds):
            log.append(("wait", source.hz, seconds))
            return False

        with tempfile.TemporaryDirectory() as folder, patch.object(stop, "wait", wait):
            path = m.acquire(source, lock, info, (6e9, 6.05e9, 2, 0, 1000), stop,
                             lambda row: log.append(("read", row[0])), print, Path(folder))
            with path.open() as file:
                self.assertEqual([r["post_read_s"] for r in csv.DictReader(file)], ["1.0", "1.0"])
        self.assertEqual(log, [
            ("wait", 6e9, info[-1]), ("read", 6e9), ("wait", 6e9, 1.0),
            ("wait", 6.05e9, info[-1]), ("read", 6.05e9), ("wait", 6.05e9, 1.0),
        ])
        self.assertEqual(source.hz, info[2])

    def test_stop(self):
        lock, source = Instrument(True), Instrument(False)
        info = m.check_pair(lock, source)
        self.assertAlmostEqual(info[-1], .0001)
        stop = threading.Event()
        with tempfile.TemporaryDirectory() as folder:
            path = m.acquire(source, lock, info, (6.1e9,6.3e9,3,0), stop,
                             lambda row: stop.set(), print, Path(folder))
            with path.open() as file:
                rows = list(csv.reader(file))
            self.assertEqual(len(rows), 2)
            self.assertEqual(float(rows[1][2]), 6.1e9)
            self.assertEqual(source.hz, 6.2e9)
            self.assertTrue(all("?" in cmd for cmd in lock.commands))

    def test_error(self):
        lock, source = Instrument(True), Instrument(False)
        info = m.check_pair(lock, source)
        lock.query = lambda cmd: "broken"
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(ValueError):
            m.acquire(source, lock, info, (6.1e9,6.3e9,3,0), threading.Event(),
                      print, print, Path(folder))
        self.assertEqual(source.hz, 6.2e9)

    def test_paired(self):
        lock, source = Instrument(True), Instrument(False)
        source.rf = False
        info = m.check_pair(lock, source)
        stop = threading.Event()
        with tempfile.TemporaryDirectory() as folder, patch.object(stop, "wait", return_value=False) as wait:
            path = m.acquire(source, lock, info, (5.5e9, 6.7e9, 13, 15000, 1000), stop,
                             lambda row: None, print, Path(folder), paired=True)
            self.assertEqual([c.args[0] for c in wait.call_args_list], [15.0, 1.0] * 26)
            with path.open() as file:
                data = list(csv.DictReader(file))
            self.assertEqual(len(data), 13)
            self.assertEqual(float(data[0]["frequency_GHz"]), 5.5)
            self.assertEqual(float(data[-1]["frequency_GHz"]), 6.7)
            self.assertEqual(len(list(Path(folder).glob("*.csv"))), 3)
            self.assertFalse(source.rf)
            self.assertEqual(source.hz, info[2])
            self.assertEqual(source.writes[-2], "POW:STAT OFF")
            self.assertEqual(source.writes.index("POW:STAT ON"), 14)
            self.assertFalse(lock.writes)

    def test_cleanup_during_rf_on(self):
        for fail in (True, False):
            lock, source = Instrument(True), Instrument(False)
            source.rf = False
            info = m.check_pair(lock, source)
            stop = threading.Event()
            def save(row):
                if source.rf:
                    if fail:
                        raise IOError("simulated failure")
                    stop.set()
            with tempfile.TemporaryDirectory() as folder:
                def run():
                    return m.acquire(source, lock, info, (5.5e9,6.7e9,2,0,0), stop,
                                     save, print, Path(folder), paired=True)
                if fail:
                    with self.assertRaises(IOError):
                        run()
                else:
                    run()
                self.assertFalse(source.rf)
                self.assertEqual(source.hz, info[2])
                self.assertFalse(list(Path(folder).glob("*comparison.csv")))

    def test_gui(self):
        app = ui.W.QApplication.instance() or ui.W.QApplication([])
        win = ui.Window()
        win.show()
        def click(button):
            self.assertTrue(button.isEnabled())
            button.click()
            end = time.monotonic()+6
            while win.job and time.monotonic()<end:
                app.processEvents()
                time.sleep(.01)
            self.assertIsNone(win.job)
        with tempfile.TemporaryDirectory() as folder, patch.object(m,"acquire",wraps=m.acquire) as acq:
            original = acq._mock_wraps
            acq.side_effect = lambda *args, **kw: original(*args, folder=Path(folder), **kw)
            win.count.setValue(11)
            click(win.go)
            self.assertEqual(len(win.rows),11,win.status.text())
            win.channel.setCurrentIndex(3)
            win.mode.setCurrentIndex(1)
            self.assertFalse(win.go.isEnabled())
            self.assertEqual(win.after.value(), 1000)
            win.after.setValue(1)
            lock, source = Instrument(True), Instrument(False)
            with patch.object(m.pyvisa,"ResourceManager") as rm:
                rm.return_value.open_resource.side_effect = [lock,source]*4
                click(win.check)
                self.assertIn("Auto / EXT", win.generator_status.text())
                # Operator changes panel settings after checking the instruments.
                source.power, source.auto, source.reference = "-4.5", "0", "INT"
                click(win.go)
                self.assertEqual(len(win.rows),11,win.status.text())
                self.assertIn("Manual / INT", win.generator_status.text())
                self.assertIn("-4.5 dBm", win.generator_status.text())
                with Path(win.path.text()).open() as file:
                    saved = list(csv.DictReader(file))
                self.assertEqual(len(saved), 11)
                for row in saved:
                    self.assertEqual(row["power_setpoint_dBm"], "-4.5")
                    self.assertEqual(row["ref_10MHz_source"], "INT")
                    self.assertEqual(row["ref_auto"], "False")
                self.assertEqual(lock.writes, [])
                self.assertEqual(len(source.writes), 12)
                for command in source.writes:
                    self.assertRegex(command, r"^FREQ:CW [0-9.]+ HZ$")
                for device in (lock, source):
                    self.assertEqual(device.local, [m.pyvisa.constants.RENLineOperation.address_gtl]*2)
                self.assertEqual(source.hz,6.2e9)
                self.assertEqual(win.rows[-1][0],6.7e9)
                self.assertEqual(len(list(Path(folder).glob("*.csv"))),2)
                win.pair.setChecked(True)
                self.assertFalse(win.go.isEnabled())
                source.rf = False
                click(win.check)
                with patch.object(ui.W.QMessageBox, "question", return_value=ui.W.QMessageBox.Yes):
                    click(win.go)
                self.assertIn("points per sweep", win.status.text())
                self.assertFalse(source.rf)
        win.close()


if __name__ == "__main__":
    unittest.main()
