import sys
import threading
import os
from PySide6 import QtCore as C, QtWidgets as W
import pyqtgraph as pg
from microwave import perform, ROOT


class Job(C.QThread):
    point = C.Signal(object)
    report = C.Signal(str)
    panel = C.Signal(object)

    def __init__(self, *args):
        super().__init__()
        self.args = args
        self.cancel = threading.Event()
        self.error = None

    def run(self):
        try:
            self.result = perform(*self.args, self.cancel, self.point.emit, self.report.emit, self.panel.emit)
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


class Window(W.QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Microwave sweep  •  83650B + SR830")
        self.resize(1100, 750)
        self.info = self.job = None
        self.rows = []
        self.setStyleSheet("""
        QWidget {background:#101b2b;color:#e5edf5;font:10pt 'Segoe UI'}
        QLabel#heading {font:600 18pt 'Segoe UI'}
        QLabel#sub {color:#92b1cd}
        QGroupBox {border:1px solid #334963;border-radius:9px;margin-top:12px;padding:14px 8px 6px}
        QGroupBox::title {subcontrol-origin:margin;left:12px;color:#73dcd2}
        QSpinBox,QDoubleSpinBox,QComboBox,QPushButton {padding:6px;background:#1c3048;border:1px solid #36506c;border-radius:5px}
        QPushButton:hover {background:#284662}
        QPushButton#go:enabled {background:#55dcc4;color:#092132;font-weight:bold}
        QPushButton#stop:enabled {background:#ad3949}
        QWidget:disabled {color:#73849a}
        QProgressBar {background:#263954;border:0;height:5px}
        QProgressBar::chunk {background:#55dcc4}
        """)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        head = W.QHBoxLayout()
        layout.addLayout(head)
        title = W.QLabel("Microwave sweep")
        title.setObjectName("heading")
        head.addWidget(title)
        head.addStretch()
        self.pair = W.QCheckBox("Paired sweep  ·  RF off then on")
        head.addWidget(self.pair)
        self.mode = W.QComboBox()
        self.mode.addItems(["Demo  ·  simulated data", "Live  ·  NI GPIB"])
        head.addWidget(self.mode)
        body = W.QHBoxLayout()
        layout.addLayout(body, 1)
        left = W.QVBoxLayout()
        body.addLayout(left)
        def group(name):
            box = W.QGroupBox(name)
            box.setFixedWidth(326)
            left.addWidget(box)
            form = W.QFormLayout(box)
            form.setFieldGrowthPolicy(W.QFormLayout.AllNonFixedFieldsGrow)
            return box, form

        self.devices, form = group("Instruments")
        self.lock, self.source = W.QComboBox(), W.QComboBox()
        for widget, addr, name in [(self.lock, 8, "SR830"), (self.source, 17, "83650B")]:
            widget.addItems([f"GPIB0::{i}::INSTR" for i in range(1, 31)])
            widget.setCurrentIndex(addr - 1)
            form.addRow(name, widget)
            widget.currentTextChanged.connect(self.invalidate)
        self.scan = W.QPushButton("Scan bus")
        self.check = W.QPushButton("Check instruments")
        form.addRow(self.scan, self.check)
        self.identity = W.QLabel()
        self.identity.setWordWrap(True)
        self.identity.setObjectName("sub")
        form.addRow(self.identity)
        self.parameters, form = group("Frequency sweep")
        self.start, self.end = W.QDoubleSpinBox(), W.QDoubleSpinBox()
        self.count, self.extra = W.QSpinBox(), W.QSpinBox()
        for field, value, label in [(self.start, 5.5, "Start  (GHz)"), (self.end, 6.7, "Stop  (GHz)")]:
            field.setDecimals(9)
            field.setRange(.01, 50)
            field.setSingleStep(.001)
            field.setValue(value)
            form.addRow(label, field)
        self.count.setRange(2, 100001)
        self.count.setValue(13)
        self.extra.setRange(0, 3600000)
        form.addRow("Points", self.count)
        self.extra.setSpecialValueText("Auto")
        form.addRow("Before read (ms)", self.extra)
        self.after = W.QSpinBox()
        self.after.setRange(0, 3600000)
        form.addRow("After read (ms)", self.after)
        self.estimate = W.QLabel()
        self.estimate.setWordWrap(True)
        form.addRow(self.estimate)
        for field in (self.count, self.extra, self.start, self.end, self.after):
            field.valueChanged.connect(self.update_state)
        left.addStretch()
        self.go = W.QPushButton("Start sweep")
        self.go.setObjectName("go")
        self.stop = W.QPushButton("Stop sweep")
        self.stop.setObjectName("stop")
        left.addWidget(self.go)
        left.addWidget(self.stop)
        right = W.QVBoxLayout()
        body.addLayout(right, 1)
        bar = W.QHBoxLayout()
        right.addLayout(bar)
        self.caption = W.QLabel()
        bar.addWidget(self.caption)
        bar.addStretch()
        self.channel = W.QComboBox()
        self.channel.addItems(["X  •  In phase", "Y  •  Quadrature", "R  •  Magnitude", "θ  •  Phase"])
        bar.addWidget(self.channel)
        self.generator_status = W.QLabel()
        self.generator_status.setWordWrap(True)
        self.generator_status.setObjectName("sub")
        self.generator_status.setTextFormat(C.Qt.PlainText)
        right.addWidget(self.generator_status)
        self.graph = pg.PlotWidget(background="#101b2b")
        self.graph.setLabel("bottom", "Microwave frequency (GHz)")
        for axis in ("bottom", "left"):
            self.graph.getAxis(axis).setTextPen("#aec4da")
        self.graph.showGrid(x=True, y=True, alpha=.22)
        self.curve = self.graph.plot(pen=pg.mkPen("#55dcc4", width=2), symbol="o",
                                     symbolSize=4, symbolBrush="#55dcc4", symbolPen=None)
        right.addWidget(self.graph, 1)
        self.readout = W.QLabel()
        right.addWidget(self.readout)
        self.progress = W.QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setValue(0)
        right.addWidget(self.progress)
        self.status = W.QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(C.Qt.PlainText)
        right.addWidget(self.status)
        self.path = W.QLabel("CSV files are saved automatically.")
        self.path.setObjectName("sub")
        self.path.setWordWrap(True)
        self.path.setTextInteractionFlags(C.Qt.TextSelectableByMouse)
        right.addWidget(self.path)
        folder = W.QPushButton("Open data folder")
        folder.clicked.connect(self.folder)
        right.addWidget(folder)
        self.go.clicked.connect(lambda: self.launch("run"))
        self.scan.clicked.connect(lambda: self.launch("scan"))
        self.check.clicked.connect(lambda: self.launch("check"))
        self.stop.clicked.connect(self.cancel)
        self.mode.currentIndexChanged.connect(self.switch)
        self.pair.toggled.connect(self.update_state)
        self.channel.currentIndexChanged.connect(self.draw)
        self.timer = C.QTimer(self, interval=125)
        self.timer.timeout.connect(self.draw)
        self.switch()

    def folder(self):
        ROOT.mkdir(exist_ok=True)
        os.startfile(ROOT)

    def switch(self):
        self.after.setValue(1000 if self.mode.currentIndex() else 0)
        self.rows.clear()
        self.readout.clear()
        self.progress.setValue(0)
        self.draw()
        self.invalidate()

    def invalidate(self):
        self.info = None
        self.generator_status.setVisible(bool(self.mode.currentIndex()))
        if self.mode.currentIndex():
            self.generator_status.setText("83650B   •   Set power, modulation and reference on the front panel. Paired mode switches RF automatically.")
            self.identity.setText("Select GPIB replies on SR830 and SCPI / CW on 83650B.")
            self.status.setText("Check both addresses before starting. Set RF power and output manually.")
        else:
            self.info = perform("check", None, None, None, None, None, None)
            self.identity.setText("Simulated instruments • accelerated timing")
            self.status.setText("Demo uses simulated data. No hardware commands.")
        self.update_state()

    def show_generator(self, generator):
        self.generator_status.setText(f"83650B   •   Last panel reading   •   {generator.summary()}")

    def settings(self):
        return (round(self.start.value()*1e9), round(self.end.value()*1e9),
                self.count.value(), self.extra.value(), self.after.value())

    def update_state(self):
        live = bool(self.mode.currentIndex())
        idle = self.job is None
        self.devices.setEnabled(idle and live)
        self.parameters.setEnabled(idle)
        self.mode.setEnabled(idle)
        self.pair.setEnabled(idle)
        self.stop.setEnabled(not idle and self.job.args[0] in ("run", "pair"))
        a, b, n, extra, after = self.settings()
        step = (b-a)/(n-1)
        paired = self.pair.isChecked()
        blocked = live and paired and self.info and self.info[3]
        self.go.setText("Start paired sweep" if paired else "Start sweep")
        self.go.setEnabled(bool(idle and self.info and not blocked and abs(step)>=1))
        message = f"Step   {step/1e6:.8g} MHz" if abs(step)>=1 else "Choose a step of at least 1 Hz."
        if self.info:
            delay = extra/1000 if extra else (self.info[-1] if live else .025)
            total = (delay + after/1000) * n * (2 if paired else 1)
            duration = f"{total:.4g} s"
            if total >= 60:
                minutes, seconds = divmod(round(total), 60)
                hours, minutes = divmod(minutes, 60)
                duration = (f"{hours} h " if hours else "") + f"{minutes} min {seconds} s"
            message += f"\nBefore read   {delay:g} s\nTotal wait   {duration} + I/O"
        if blocked:
            message += "\nTurn RF off and check again."
        self.estimate.setText(message)

    def launch(self, action):
        if self.job:
            return
        addresses = (self.lock.currentText(), self.source.currentText()) if self.mode.currentIndex() else None
        if action == "run":
            if self.pair.isChecked():
                action = "pair"
                if addresses:
                    if not self.info or self.info[3]:
                        return
                    message = (f"After the RF-off sweep, the 83650B will enable RF at "
                               f"{self.info[4].power_dbm:g} dBm and sweep from "
                               f"{self.start.value():g} to {self.end.value():g} GHz. "
                               "RF will switch off before restoring the starting frequency. "
                               "Is your setup ready for this output?")
                    if W.QMessageBox.question(self, "Enable RF during second pass?", message,
                                               W.QMessageBox.Yes | W.QMessageBox.No,
                                               W.QMessageBox.No) != W.QMessageBox.Yes:
                        return
            self.switch_plot()
            self.timer.start()
        else:
            self.invalidate()
        self.status.setText({"run":"Acquiring…", "pair":"Acquiring RF off, then RF on…", "scan":"Scanning GPIB…", "check":"Reading instruments…"}[action])
        self.job = Job(action, addresses, self.settings(), self.info)
        self.job.point.connect(self.record_point)
        self.job.report.connect(self.path.setText)
        self.job.panel.connect(self.show_generator)
        self.job.finished.connect(self.finish)
        self.update_state()
        self.job.start()

    def record_point(self, row):
        if self.rows and row[0] == self.rows[0][0]:
            self.rows.clear()
            self.status.setText("RF-on pass in progress…")
        self.rows.append(row)

    def switch_plot(self):
        self.rows.clear()
        self.readout.clear()
        self.graph.enableAutoRange()
        self.progress.setRange(0, self.count.value())
        self.progress.setValue(0)
        self.draw()

    def cancel(self):
        self.job.cancel.set()
        self.stop.setEnabled(False)
        self.status.setText("Stopping and restoring the original frequency…")

    def finish(self):
        self.timer.stop()
        self.draw()
        job, self.job = self.job, None
        action = job.args[0]
        if job.error:
            if self.mode.currentIndex():
                self.invalidate()
            self.status.setText(job.error)
        elif action == "scan":
            self.status.setText("Detected   " + ", ".join(job.result) if job.result else "No GPIB instruments found. Check the adapter in NI MAX.")
            for box in (self.source, self.lock):
                for address in job.result:
                    if box.findText(address) < 0:
                        box.addItem(address)
        elif action == "check":
            self.info = job.result
            lid, sid, hz, rf, generator, tau, slope, wait = self.info
            self.show_generator(generator)
            self.identity.setText(f"SR830   τ {tau:g} s  •  {slope} dB/oct\n83650B   {hz/1e9:g} GHz  •  RF {'ON' if rf else 'OFF'}")
            self.status.setText(f"{lid}\n{sid}" + ("" if rf else "\nRF off. Single sweep records a baseline."))
        else:
            if job.cancel.is_set():
                self.status.setText("Stopped. Any completed readings are saved.")
            elif action == "pair":
                self.status.setText(f"Complete  •  {len(self.rows)} points per sweep  •  Showing RF on")
            else:
                self.status.setText(f"Complete  •  {len(self.rows)} points saved")
        job.deleteLater()
        self.update_state()

    def draw(self):
        k = self.channel.currentIndex()
        self.caption.setText(("LIVE" if self.mode.currentIndex() else "DEMO") + f"    /    {len(self.rows)} points")
        self.graph.setLabel("left", "XYRθ"[k], units="V" if k<3 else "°")
        self.curve.setData([r[0]/1e9 for r in self.rows], [r[k+1] for r in self.rows])
        if self.rows:
            f,x,y,r,p = self.rows[-1]
            self.readout.setText(f"{f/1e9:.9f} GHz    •    X {x:.5g} V    Y {y:.5g} V    R {r:.5g} V    θ {p:.4g}°")
            self.progress.setValue(len(self.rows))

    def closeEvent(self, event):
        if self.job:
            self.cancel()
            event.ignore()
        else:
            event.accept()


if __name__ == "__main__":
    app = W.QApplication(sys.argv)
    win = Window()
    win.show()
    sys.exit(app.exec())
