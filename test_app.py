import unittest
import struct
from gui import QApplication,Window,read,put,reference
from driver import wfm,block,waveform_label,trigger_commands
from waveforms import generate


class Format(unittest.TestCase):
    def test_external_load_uses_the_input_clock(self):
        from unittest.mock import Mock
        from driver import AWG
        awg = Mock()
        config = ("External",None,"Internal","Continuous",1,0)
        awg.files = {1:("TEST.WFM",awg.directory.return_value,config)}
        AWG.load(awg,1,"TEST.WFM",config)
        commands = [call.args[0] for call in awg.link.write.call_args_list]
        self.assertIn("AWGControl:CLOCk:SOURce External",commands)
        self.assertIn("AWGControl:RMODe Continuous",commands)
        for cmd in commands:
            self.assertNotIn("FREQUENCY",cmd.upper())
            self.assertNotIn("TRIGGER",cmd.upper())
            self.assertNotIn("OUTPUT",cmd.upper())

    def test_live_reply_format(self):
        self.assertEqual(waveform_label('"/sample.wfm","MAIN"'),"/sample.wfm")
        self.assertEqual(waveform_label('"","MAIN"'),"(no waveform)")

    def test_binary(self):
        y,*_=generate(65e6)
        raw=wfm(y)
        self.assertTrue(raw.startswith(b"MAGIC 1000\r\n#42600"))
        self.assertEqual(len(raw),2618)
        self.assertTrue(block(raw).startswith(b"#42618"))
        self.assertEqual(struct.unpack_from("<fB",raw,23),(y[1],0))
        self.assertFalse(any(raw[22::5]))


class Interface(unittest.TestCase):
    def test_divider_mode(self):
        app=QApplication.instance() or QApplication([])
        w=Window()
        try:
            put(w.clock["mode"],"Triggered")
            put(w.clock["external"],"")
            put(w.pages[0]["freq"],"")
            put(w.output_mode,"Divider")
            self.assertFalse(w.wave_forms[0].isRowVisible(w.pages[0]["freq"]))
            self.assertFalse(w.trigger_form.isRowVisible(w.trigger["source"]))
            self.assertTrue(w.clock_form.isRowVisible(w.estimate))
            self.assertIn("Unknown frequency",w.warning.text())
            put(w.dividers[0],"2/13")
            y,config,d,_=w.preview()
            self.assertEqual((len(y),d["m"]),(260,40))
            self.assertEqual(config,("External",None,"Internal","Continuous",.5,0))
            put(w.estimate,65086871)
            actual=w.preview()
            self.assertEqual(actual[0].tobytes(),y.tobytes())
            self.assertEqual(actual[1],config)
            self.assertIn("+13,364.769231 Hz",w.warning.text())
            self.assertIn("64,999,350.00",w.warning.text())
            w.tabs.setCurrentIndex(1)
            self.assertEqual(w.build()[2]["m"],20)
            put(w.output_mode,"Frequency")
            self.assertEqual(read(w.clock["mode"]),"Triggered")
            self.assertTrue(w.trigger_form.isRowVisible(w.trigger["source"]))
        finally:
            w.close()

    def test_reference_window(self):
        for f in (9999900,10000100):
            self.assertNotIn("OUT OF RANGE",reference(f,1))
        self.assertEqual(reference(10000101,1).count("OUT OF RANGE"),1)
        self.assertEqual(reference(10000000,.5).count("OUT OF RANGE"),1)
        self.assertEqual(reference(9999899,.5).count("OUT OF RANGE"),2)

    def test_measured_laser_reference(self):
        app=QApplication.instance() or QApplication([])
        w=Window()
        try:
            put(w.clock["external"],65086871)
            put(w.clock["origin"],"Measured by user")
            w.preset.setCurrentIndex(2)
            w.apply_preset()
            y,config,d,_=w.build()
            self.assertEqual(config,("External",65086871,"Internal","Continuous",1,0))
            self.assertLess(abs(d["actual"]-10e6),.001)
            self.assertNotIn("OUT OF RANGE",w.warning.text())
        finally:
            w.close()

    def test_clock_and_trigger_controls(self):
        app=QApplication.instance() or QApplication([])
        w=Window()
        try:
            w.preset.setCurrentText("F   65 MHz laser to 10 MHz")
            w.apply_preset()
            self.assertFalse(w.clock_form.isRowVisible(w.clock["internal"]))
            self.assertFalse(w.clock_form.isRowVisible(w.clock["ref"]))
            self.assertTrue(w.clock_form.isRowVisible(w.clock["external"]))
            self.assertFalse(w.trigger_form.isRowVisible(w.trigger["source"]))
            self.assertEqual(w.build()[1],("External",65e6,"Internal","Continuous",.25,0))
            put(w.clock["internal"],"")
            self.assertEqual(len(w.build()[0]),520)
            put(w.clock["mode"],"Triggered")
            self.assertEqual(len(w.build()[1]),6)
            put(w.trigger["source"],"External")
            self.assertTrue(w.trigger_form.isRowVisible(w.trigger["edge"]))
            put(w.trigger["level"],"0.35")
            self.assertRaises(ValueError,w.build)
            put(w.trigger["level"],"0.3")
            self.assertIn("SLOPe POSitive",trigger_commands("Triggered",w.build()[1][6])[-1])
            put(w.clock["mode"],"Gated")
            self.assertFalse(w.trigger_form.isRowVisible(w.trigger["edge"]))
            self.assertTrue(w.trigger_form.isRowVisible(w.trigger["gate"]))
            put(w.trigger["gate"],"Below level")
            self.assertIn("POLarity NEGative",trigger_commands("Gated",w.build()[1][6])[-1])
            put(w.clock["mode"],"Triggered")
            put(w.trigger["source"],"Timer")
            put(w.trigger["period"],5)
            self.assertRaises(ValueError,w.build)
            put(w.trigger["period"],100)
            self.assertIn("TIMer 0.0001",trigger_commands("Triggered",w.build()[1][6])[-1])
            put(w.clock["mode"],"Gated")
            self.assertEqual(read(w.trigger["source"]),"Keep front panel")
            put(w.clock["clock"],"Internal")
            self.assertTrue(w.clock_form.isRowVisible(w.clock["ref"]))
            self.assertFalse(w.clock_form.isRowVisible(w.clock["external"]))
        finally:
            w.close()

    def test_auto_square_and_manual(self):
        from PySide6.QtTest import QTest
        app=QApplication.instance() or QApplication([])
        w=Window()
        try:
            first,second=w.pages
            put(first["shape"],"Square")
            first["freq"].selectAll()
            QTest.keyClicks(first["freq"],"5000")
            QTest.qWait(500)
            self.assertTrue(first["n"].isReadOnly())
            self.assertEqual(read(first["n"]),"13000")
            self.assertIn("5,000 Hz",w.summary.text())
            y=w.build()[0]
            self.assertTrue((y[:6500]==1).all() and (y[6500:]==-1).all())
            put(second["freq"],"10000")
            put(w.clock["internal"],"64000000")
            self.assertEqual([read(x["n"]) for x in w.pages],["12800","6400"])
            self.assertTrue(w.preview_timer.isActive())
            w.auto_boxes[0].setChecked(False)
            put(first["n"],26000)
            put(w.clock["clock"],"External")
            self.assertEqual([read(x["n"]) for x in w.pages],["26000","6500"])
            self.assertFalse(first["n"].isReadOnly())
            w.auto_boxes[0].setChecked(True)
            self.assertEqual(read(first["n"]),"13000")
            put(first["shape"],"CSV")
            put(first["n"],1024)
            put(w.clock["external"],"67000000")
            self.assertEqual(read(first["n"]),"1024")
            put(first["shape"],"Sine")
            self.assertEqual(read(first["n"]),"13400")
            put(first["freq"],1)
            self.assertEqual(read(first["n"]),"")
            self.assertRaises(ValueError,w.build)
        finally:
            w.close()

    def test_presets(self):
        app=QApplication.instance() or QApplication([])
        w=Window()
        try:
            self.assertFalse(w.run.isEnabled())
            for i,n in [(0,520),(1,520),(3,1300),(2,260)]:
                if i==2:
                    put(w.clock["origin"],"Measured by user")
                w.preset.setCurrentIndex(i)
                w.apply_preset()
                app.processEvents()
                self.assertEqual(len(w.build()[0]),n)
                self.assertEqual(len(w.plots[0].listDataItems()),1)
            w.tabs.setCurrentIndex(1)
            self.assertEqual(read(w.pages[1]["n"]),"520")
            self.assertEqual(read(w.pages[0]["n"]),"260")
            put(w.clock["external"],"65000123")
            put(w.laser["limit"],"520")
            put(w.laser["tol"],"0")
            w.optimize_ui()
            self.assertIn("Outside tolerance",w.console.toPlainText())
        finally:
            w.close()
