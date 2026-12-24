import math
import sys
from datetime import datetime
import numpy as np
from PySide6.QtCore import QObject, QThread, Signal, Slot, Qt, QTimer
from PySide6.QtWidgets import *
import pyqtgraph as pg
from config import PRESETS, DEFAULT
from journal import log
from waveforms import generate, divider_sine, SHAPES
from sync import optimize, MAX, auto_record, divider_record
from driver import trigger_commands


def combo(items):
    w = QComboBox()
    w.addItems(list(items))
    return w


def button(layout, title, action, style=""):
    b = QPushButton(title)
    b.setObjectName(style)
    b.clicked.connect(lambda: action())
    layout.addWidget(b)
    return b


def row(parent):
    line = QHBoxLayout()
    parent.addLayout(line)
    return line


def label(layout, title="", style=""):
    w = QLabel(title)
    w.setTextFormat(Qt.PlainText)
    w.setWordWrap(True)
    w.setObjectName(style)
    layout.addWidget(w)
    return w


def fields(parent, specs):
    form = QFormLayout()
    parent.addLayout(form)
    widgets = {}
    for k, name, value in specs:
        w = combo(value) if isinstance(value,list) else QLineEdit(str(value))
        form.addRow(name,w)
        widgets[k] = w
    return widgets


def read(w):
    return w.currentText() if isinstance(w,QComboBox) else w.text().strip()


def put(w,value):
    if isinstance(w,QComboBox):
        w.setCurrentText(str(value))
    else:
        w.setText(str(value))


class Worker(QObject):
    done = Signal(str,object,str)

    @Slot(str,object)
    def work(self,op,args):
        try:
            from driver import AWG
            if not hasattr(self,"awg"):
                self.awg = AWG()
            result = getattr(self.awg,op)(*args)
            self.done.emit(op,result,"")
        except Exception as e:
            log.exception(op)
            self.done.emit(op,None,str(e) or type(e).__name__)


class Window(QMainWindow):
    request = Signal(str,object)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("AWG520   /   Waveform laboratory")
        self.resize(1240,900)
        self.setStyleSheet("""
        QWidget {font: 10pt 'Segoe UI';color:#152f47}
        QMainWindow,QScrollArea,QTabWidget::pane,#panel {background:#edf3f7;border:none}
        QComboBox QAbstractItemView {background:white;color:#152f47;selection-background-color:#b8e2ed}
        QLineEdit,QComboBox,QPlainTextEdit {background:white;border:1px solid #bccdd9;padding:4px;border-radius:4px}
        QPushButton,QTabBar::tab {background:#dbe7f0;padding:7px 12px;border:0;border-radius:4px}
        QPushButton:hover {background:#bad8e7}
        QPushButton:disabled {color:#8495a2}
        #primary,QTabBar::tab:selected {background:#006e70;color:white}
        #danger {background:#b12736;color:white;font-weight:700}
        #title {font: bold 15pt 'Segoe UI'}
        #info {color:#00686a;font-weight:600}
        #warning {color:#963c12}
        """)
        self.connected = self.busy = self.pending_off = False
        self.uploaded = {}
        self.pages = []
        self.wave_forms = []
        self.auto_boxes = []
        self.point_notes = []
        self.preferred = [None, None]
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.timeout.connect(lambda: self.preview(False))
        self.thread = QThread()
        self.worker = Worker()
        self.worker.moveToThread(self.thread)
        self.request.connect(self.worker.work)
        self.worker.done.connect(self.finished)
        self.thread.start()
        root = QWidget()
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        header = row(main)
        label(header,"AWG520   /   Waveform laboratory","title").setWordWrap(False)
        header.addStretch()
        self.status = label(header,"Disconnected","info")
        self.kill = button(header,"EMERGENCY OUTPUT OFF",lambda:self.send("emergency"),"danger")
        link = row(main)
        self.address = combo([])
        self.address.setEditable(True)
        self.address.setMinimumWidth(190)
        self.address.lineEdit().setPlaceholderText("GPIB address")
        link.addWidget(self.address)
        self.refresh = button(link,"Refresh VISA",lambda:self.send("discover"))
        self.connect_btn = button(link,"Connect",self.connect_device,"primary")
        self.disconnect_btn = button(link,"Disconnect",lambda:self.send("disconnect"))
        self.query = button(link,"Read settings",lambda:self.send("settings"))
        self.idn = label(link,"No instrument identified")
        self.actual = label(main,"Hardware readback   /   unknown")
        body = row(main)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(405)
        scroll.setMaximumWidth(475)
        body.addWidget(scroll)
        panel = QWidget()
        panel.setObjectName("panel")
        scroll.setWidget(panel)
        left = QVBoxLayout(panel)
        self.output_mode = fields(left,[("mode","Design mode",["Frequency","Divider"])])["mode"]
        line = row(left)
        self.preset = combo(PRESETS)
        line.addWidget(self.preset)
        self.use_preset = button(line,"Use preset",self.apply_preset)
        label(left,"SHARED CLOCK   /   BOTH CHANNELS","info")
        self.clock = fields(left,[
            ("clock","Sample source",["Internal","External"]),
            ("internal","Sample rate · Hz",65000000),
            ("external","EXT CLOCK IN · Hz",65000000),
            ("origin","Clock value",["Assumed","Measured by user"]),
            ("ref","10 MHz reference",["Internal","External"]),
            ("mode","Run mode",["Continuous","Triggered","Gated","Enhanced"])])
        self.clock_form = left.itemAt(left.count()-1).layout()
        self.estimate = QLineEdit()
        self.estimate.setPlaceholderText("Optional, preview only")
        self.clock_form.addRow("Clock estimate · Hz",self.estimate)
        self.clock_hint = label(left,"","info")
        self.trigger = fields(left,[
            ("source","Trigger source",["Keep front panel","External","Timer"]),
            ("period","Timer period · µs",100),
            ("impedance","TRIG IN load",["1 kΩ","50 Ω"]),
            ("level","Trigger level · V",0),
            ("edge","Trigger edge",["Rising","Falling"]),
            ("gate","Gate active",["Above level","Below level"])])
        self.trigger_form = left.itemAt(left.count()-1).layout()
        self.run_hint = label(left)
        self.tabs = QTabWidget()
        left.addWidget(self.tabs)
        self.dividers = []
        self.frequency_tools = []
        for ch in (1,2):
            page = QWidget()
            self.tabs.addTab(page,f"CH{ch}")
            form = QVBoxLayout(page)
            names = ["Waveform","Frequency / PRF · Hz","Points","Amplitude · Vpp","DC offset · V",
                     "Phase · °","Width / FWHM · ns","Duty · %","Delay · ns","Burst cycles",
                     "Knots / formula / file","Load at receiver"]
            widgets = fields(form,[(k,name,{"shape":SHAPES,"load":["50 Ω","High Z"]}.get(k,v))
                                  for (k,v),name in zip(DEFAULT.items(),names)])
            self.pages.append(widgets)
            grid = form.itemAt(0).layout()
            self.wave_forms.append(grid)
            points = widgets["n"]
            grid.removeWidget(points)
            auto = QCheckBox("Auto")
            auto.setChecked(True)
            auto.setToolTip("Fit whole cycles to the sample clock. Uncheck to enter points manually.")
            point_row = QHBoxLayout()
            point_row.addWidget(points)
            point_row.addWidget(auto)
            grid.setLayout(2,QFormLayout.FieldRole,point_row)
            info = QLabel()
            info.setWordWrap(True)
            info.setTextFormat(Qt.PlainText)
            grid.insertRow(3,info)
            divider = QLineEdit("13")
            divider.setToolTip("13 means divide by 13. For two cycles every 13 clock ticks, enter 2/13.")
            grid.insertRow(0,"Divisor or ratio",divider)
            self.dividers.append(divider)
            self.auto_boxes.append(auto)
            self.point_notes.append(info)
            widgets["width"].textEdited.connect(lambda _,w=widgets:self.pulse(w,False))
            for key in ("freq","duty"):
                widgets[key].textEdited.connect(lambda _,w=widgets:self.pulse(w,True))
            self.frequency_tools.append([
                button(form,"Set frequency from cycles per record…",self.from_cycles),
                button(form,"Import CSV…",self.csv),
                label(form,"Levels = offset ± Vpp/2. CSV requires one normalized column.")])
            form.addStretch()
        left.addStretch()
        right = QVBoxLayout()
        body.addLayout(right,1)
        self.views = QTabWidget()
        right.addWidget(self.views,1)
        plots = QWidget()
        self.views.addTab(plots,"Waveform preview")
        pv = QVBoxLayout(plots)
        self.summary = label(pv,"","info")
        self.warning = label(pv,"","warning")
        self.plots = []
        for title,x,u,y,unit in [("Calculated samples","Time","s","Voltage","V"),
                                 ("Calculated FFT  ·  one-sided","Frequency","Hz","Peak","V")]:
            plot = pg.PlotWidget(background="#10263a",title=title)
            plot.setLabel("bottom",x,units=u)
            plot.setLabel("left",y,units=unit)
            plot.showGrid(x=True,y=True,alpha=.18)
            pv.addWidget(plot,1)
            self.plots.append(plot)
        laser = QWidget()
        self.views.addTab(laser,"Laser Clock Synchronization")
        lv = QVBoxLayout(laser)
        label(lv,"Continuous sine   /   EXT CLOCK IN","title")
        label(lv,"Use EXT CLOCK IN on the left. Optimizing stages external sampling and continuous playback.")
        self.laser = fields(lv,[("target","Desired · Hz",10000000),("amp","Output · Vpp into 50 Ω",1),
            ("phase","Initial phase · °",0),("limit","Maximum points",MAX),("tol","Allowed error · Hz",100)])
        button(lv,"Optimize and stage on selected channel",self.optimize_ui,"primary")
        self.report = label(lv,"","info")
        label(lv,"Verify XB4 under 50 Ω termination first. AC coupled, 10–900 MHz, 0.25–1 Vpp, 40–60% duty, ≥0.5 ns pulse width. Never connect 1 MHz TTL directly. Triggered bursts do not establish phase continuity. Verify phase noise and coherence independently.","warning")
        lv.addStretch()
        self.stage = label(right,"Local preview only   /   no uploads this session")
        actions = row(right)
        button(actions,"Generate preview",self.preview,"primary")
        self.upload = button(actions,"Upload new file",lambda:self.transfer("upload"))
        self.load = button(actions,"Load + apply",lambda:self.transfer("load"))
        self.run = button(actions,"Run",lambda:self.activate("run"))
        self.stop = button(actions,"Stop",lambda:self.send("stop"))
        outputs = row(right)
        self.switches = []
        for ch in (1,2):
            self.switches.append(button(outputs,f"CH{ch} ON",lambda c=ch:self.activate("on",c)))
            self.switches.append(button(outputs,f"CH{ch} OFF",lambda c=ch:self.send("off",c)))
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(300)
        self.console.setFixedHeight(76)
        main.addWidget(self.console)
        self.tabs.currentChanged.connect(lambda:self.preview())
        self.output_mode.currentTextChanged.connect(self.change_design)
        self.estimate.textChanged.connect(self.dirty)
        self.estimate.textChanged.connect(self.update_both)
        for group in [*self.pages,self.clock,self.laser,self.trigger]:
            for w in group.values():
                (w.currentTextChanged if isinstance(w,QComboBox) else w.textChanged).connect(self.dirty)
        for i,w in enumerate(self.pages):
            self.dividers[i].textChanged.connect(self.dirty)
            self.dividers[i].textChanged.connect(lambda _,idx=i:self.update_points(idx))
            self.auto_boxes[i].toggled.connect(lambda _,idx=i:self.update_points(idx))
            w["shape"].currentTextChanged.connect(lambda _,idx=i:self.update_wave_fields(idx))
            self.update_wave_fields(i)
            for key in ("freq","delay"):
                w[key].textChanged.connect(lambda _,idx=i:self.update_points(idx))
        for key in ("internal","external","clock"):
            field = self.clock[key]
            signal = field.currentTextChanged if isinstance(field,QComboBox) else field.textChanged
            signal.connect(self.update_both)
        for widget in [self.clock["clock"],self.clock["mode"],self.clock["ref"],self.trigger["source"]]:
            widget.currentTextChanged.connect(self.update_modes)
        self.views.currentChanged.connect(self.update_modes)
        self.update_modes()
        self.update_both()
        self.controls()
        self.preview()

    @property
    def dividing(self):
        return read(self.output_mode)=="Divider"

    def change_design(self):
        self.dirty()
        self.preset.setVisible(not self.dividing)
        self.use_preset.setVisible(not self.dividing)
        self.views.setTabVisible(1,not self.dividing)
        self.update_modes()
        for i in range(2):
            self.update_wave_fields(i)
        self.preview()

    def update_wave_fields(self,i):
        w = self.pages[i]
        shape = "Sine" if self.dividing else read(w["shape"])
        grid = self.wave_forms[i]
        grid.setRowVisible(self.dividers[i],self.dividing)
        grid.setRowVisible(3,not self.dividing)  # Points and Auto share a layout.
        for widget in self.frequency_tools[i]:
            widget.setVisible(not self.dividing)
        if shape=="Pulse":
            self.pulse(w,True)
        for key,active in {
            "shape":not self.dividing,
            "freq":not self.dividing,
            "delay":not self.dividing,
            "width":shape in ("Pulse","Gaussian pulse"),
            "duty":shape in ("Square","Pulse"),
            "cycles":shape=="Sine burst",
            "data":shape in ("CSV","Arbitrary","Expression")
        }.items():
            self.wave_forms[i].setRowVisible(w[key],active)
        self.update_points(i)

    def update_modes(self):
        external = read(self.clock["clock"])=="External"
        laser = self.views.currentIndex()==1
        self.clock_form.setRowVisible(self.estimate,self.dividing)
        for key in ("clock","mode"):
            self.clock_form.setRowVisible(self.clock[key],not self.dividing)
        for key in ("internal","ref"):
            self.clock_form.setRowVisible(self.clock[key],not self.dividing and not external)
        for key in ("external","origin"):
            self.clock_form.setRowVisible(self.clock[key],not self.dividing and (external or laser))
        if self.dividing:
            hint = "EXT CLOCK IN · Continuous sine. Enter 13 for ÷13 or 2/13 for two cycles per 13 clock ticks. The estimate only affects preview calculations."
        elif external:
            hint = "EXT CLOCK IN sets sample timing. Enter Hz for calculations only. Reference stays internal."
        elif laser:
            hint = "EXT CLOCK IN is for the optimizer only until you stage its result."
        elif read(self.clock["ref"])=="External":
            hint = "Connect 10 MHz REF IN. Set the internal sample rate above."
        else:
            hint = "Internal clock. No clock cable needed."
        self.clock_hint.setText(hint)
        mode = "Continuous" if self.dividing else read(self.clock["mode"])
        gated = mode=="Gated"
        selector = self.trigger["source"]
        selector.model().item(2).setEnabled(not gated)
        if gated and read(selector)=="Timer":
            selector.setCurrentIndex(0)
        source = read(selector)
        visible = set()
        if mode!="Continuous":
            visible.add("source")
            if source=="External":
                visible.update(("impedance","level","gate" if gated else "edge"))
            elif source=="Timer":
                visible.add("period")
        for key,widget in self.trigger.items():
            self.trigger_form.setRowVisible(widget,key in visible)
        self.run_hint.setText({
            "Continuous":"Repeats the record. No trigger required.",
            "Triggered":"Each trigger plays one complete record. Timer period controls the interval between starts.",
            "Gated":"Playback continues while the gate is active. Check TRIG IN level and termination.",
            "Enhanced":"A single WFM plays like Triggered. Enhanced sequencing requires a sequence file."
        }[mode])

    def trigger_plan(self,mode):
        t = self.trigger
        source = read(t["source"])
        if mode=="Continuous" or source=="Keep front panel":
            return None
        if source=="Timer":
            plan = (source,float(read(t["period"])))
        else:
            direction = t["gate" if mode=="Gated" else "edge"].currentIndex()
            plan = (source,float(read(t["level"])),("POSitive","NEGative")[direction],
                    (1000,50)[t["impedance"].currentIndex()])
        trigger_commands(mode,plan)
        return plan

    def update_both(self):
        # Update the visible channel last so it schedules the final preview.
        current = self.tabs.currentIndex()
        self.update_points(1-current)
        self.update_points(current)

    def plan(self,i):
        w = self.pages[i]
        source = read(self.clock["clock"])
        fs = float(read(self.clock[source.lower()]))
        if source=="External" and not 10e6<=fs<=900e6:
            raise ValueError("EXT CLOCK IN requires 10–900 MHz.")
        freq = float(read(w["freq"]))
        delay = float(read(w["delay"]))*1e-9
        # Keep the original validation record and explicit laser optimizer choices.
        preferred = 520 if (fs,freq)==(65e6,10e6) else None
        pinned = self.preferred[i]
        if pinned and pinned[:2]==(fs,freq):
            preferred = pinned[2]
        return auto_record(fs,freq,delay,preferred)

    def update_points(self,i):
        w,box,info = self.pages[i],self.auto_boxes[i],self.point_notes[i]
        if self.dividing:
            try:
                n,m = divider_record(read(self.dividers[i]))
                info.setStyleSheet("color:#00686a")
                info.setText(f"{m:,} sine cycles in {n:,} samples · continuous")
                if i==self.tabs.currentIndex() and n<=100000:
                    self.preview_timer.start(350)
            except ValueError as e:
                info.setStyleSheet("color:#963c12")
                info.setText(str(e))
            return
        supported = read(w["shape"]) in SHAPES[:4]
        box.setEnabled(supported)
        automatic = supported and box.isChecked()
        w["n"].setReadOnly(automatic)
        info.setStyleSheet("color:#00686a")
        if not automatic:
            info.setText("Manual length · 256 to 4,194,048 points in steps of 4.")
            return
        try:
            n,m,actual = self.plan(i)
            put(w["n"],n)
            error = actual-float(read(w["freq"]))
            msg = f"{m:,} cycle{'s' if m!=1 else ''}  ·  {actual:,.12g} Hz  ·  {m/actual*1e6:,.7g} µs"
            if error:
                msg += f"  ·  Δ {error:+.6g} Hz"
                info.setStyleSheet("color:#963c12")
            info.setText(msg)
            if i==self.tabs.currentIndex() and n<=100000:
                self.preview_timer.start(350)
        except ValueError as e:
            w["n"].clear()
            info.setStyleSheet("color:#963c12")
            info.setText(str(e) if "convert string" not in str(e) else "Enter the frequency, clock and delay.")

    def dirty(self):
        self.preview_timer.stop()
        self.summary.setText("Inputs changed   /   regenerate preview before use")
        self.report.clear()
        self.warning.clear()
        for p in self.plots:
            p.clear()

    @property
    def channel(self):
        return self.tabs.currentIndex()+1

    def pulse(self,w,from_duty):
        try:
            f = float(read(w["freq"]))
            if from_duty and read(w["shape"])=="Pulse":
                put(w["width"],format(float(read(w["duty"]))*1e7/f,".12g"))
            elif not from_duty and read(w["shape"])=="Pulse":
                put(w["duty"],format(float(read(w["width"]))*f/1e7,".12g"))
        except (ValueError,ZeroDivisionError):
            pass

    def from_cycles(self):
        count,ok = QInputDialog.getInt(self,"Coherent record","Whole cycles per record",80,1,MAX//2-1)
        if ok:
            try:
                w = self.pages[self.channel-1]
                fs = float(read(self.clock[read(self.clock["clock"]).lower()]))
                self.auto_boxes[self.channel-1].setChecked(False)
                put(w["freq"],count*fs/int(read(w["n"])))
                self.pulse(w,True)
                self.preview()
            except Exception as e:
                self.note(str(e))

    def csv(self):
        path,_ = QFileDialog.getOpenFileName(self,"Normalized samples","","CSV (*.csv)")
        if path:
            w = self.pages[self.channel-1]
            put(w["shape"],"CSV")
            put(w["data"],path)
            try:
                put(w["n"],len(np.loadtxt(path,delimiter=",",max_rows=MAX+1)))
                self.preview()
            except Exception as e:
                self.note(str(e))

    def apply_preset(self):
        put(self.output_mode,"Frequency")
        d = PRESETS[read(self.preset)]
        if d.get("measured"):
            self.views.setCurrentIndex(1)
            if read(self.clock["origin"])!="Measured by user":
                self.note("Enter measured external Hz and select Measured by user, then apply C.")
                return
            for k,v in dict(target=10000000,amp=1,phase=0,limit=MAX,tol=100).items():
                put(self.laser[k],v)
            self.optimize_ui()
            return
        self.stage_fields(d,d["clock"],d["fs"])
        self.preview()

    def stage_fields(self,d,clock,fs):
        i = self.channel-1
        self.preferred[i] = (fs,d["freq"],d["n"])
        for k,v in DEFAULT.items():
            put(self.pages[self.channel-1][k],d.get(k,v))
        for k,v in {"clock":clock,clock.lower():fs,"mode":"Continuous","ref":"Internal"}.items():
            put(self.clock[k],v)
        if "clock" in d:
            put(self.clock["origin"],"Assumed")
        self.auto_boxes[i].setChecked(True)
        self.update_points(i)

    def optimize_ui(self):
        self.report.clear()
        try:
            fs = float(read(self.clock["external"]))
            a = {k:float(read(v)) for k,v in self.laser.items()}
            target = a["target"]
            if not all(map(math.isfinite,a.values())) or a["tol"]<0:
                raise ValueError("Check numeric values and tolerance.")
            n,m,f = optimize(fs,target,int(read(self.laser["limit"])))
            err = f-target
            self.report.setText(f"Input {fs:,.9f} Hz ({read(self.clock['origin'])})   →   requested {target:,.9f} Hz\n"
                f"Calculated {f:,.9f} Hz   /   {err:+.8g} Hz   /   {err/target*1e6:+.7g} ppm\n"
                f"N {n:,}   ·   M {m:,}   ·   {n/m:.8g} samples/cycle   ·   {n/fs*1e6:.8g} µs\n"
                f"Continuous boundary (integer cycles). Images at {(fs-f)/1e6:.7g} and {(fs+f)/1e6:.7g} MHz. "
                "Pass the tone and attenuate the lower image and above. Measure filtered power.\n"+reference(f,a["amp"]))
            report = self.report.text()
            if abs(err)>a["tol"]:
                raise ValueError("Outside tolerance. No changes staged.")
            generate(fs,n=n,freq=f,amp=a["amp"],phase=a["phase"])
            self.stage_fields(dict(n=n,freq=f,amp=a["amp"],phase=a["phase"]), "External",fs)
            self.report.setText(report+f"\nStaged locally on CH{self.channel}.")
            self.preview(False)
        except Exception as e:
            self.note(str(e))

    def build(self):
        w = self.pages[self.channel-1]
        d = {k:read(v) for k,v in w.items()}
        if self.dividing:
            value = read(self.dividers[self.channel-1])
            y,v,dc,m = divider_sine(value,float(d["amp"]),float(d["offset"]),
                                    float(d["phase"]),d["load"]=="High Z")
            d = dict(shape="Sine",n=str(len(y)),ratio=value,m=m,amp=d["amp"],
                     offset=d["offset"],phase=d["phase"],load=d["load"])
            config = ("External",None,"Internal","Continuous",v,dc)
            return y,config,d,dict(clock="External",ref="Internal",mode="Continuous",origin="Estimated")
        c = {k:read(v) for k,v in self.clock.items()}
        if c["clock"]=="External":
            c["ref"]="Internal"
        fs = float(c[c["clock"].lower()])
        if c["clock"]=="External" and not 10e6<=fs<=900e6:
            raise ValueError("EXT CLOCK IN requires 10–900 MHz.")
        args = {k:float(d[k]) for k in ("amp","offset","freq","delay","phase")}
        if d["shape"] in ("Pulse","Gaussian pulse"):
            args["width"] = float(d["width"])*1e-9
        if d["shape"]=="Square":
            args["duty"] = float(d["duty"])
        if d["shape"]=="Sine burst":
            args["cycles"] = int(d["cycles"])
        args["delay"] *= 1e-9
        if d["shape"] in SHAPES[:4] and self.auto_boxes[self.channel-1].isChecked():
            n,m,actual = self.plan(self.channel-1)
            d["n"] = str(n)
            d["actual"] = actual
            args["freq"] = actual
        y,v,dc = generate(fs,d["shape"],int(d["n"]),
                          data=d["data"],high_z=d["load"]=="High Z",**args)
        config = (c["clock"],fs,c["ref"],c["mode"],v,dc)
        trigger = self.trigger_plan(c["mode"])
        if trigger:
            if trigger[0]=="Timer" and trigger[1]+1e-10 < len(y)*1e6/fs:
                raise ValueError(f"Timer period must allow the full {len(y)*1e6/fs:.8g} µs record.")
            config += (trigger,)
        return y,config,d,c

    def preview(self,show=True):
        self.preview_timer.stop()
        try:
            y,config,d,c = self.build()
            clock,fs,ref,mode,v,dc = config[:6]
            n = len(y)
            volts = y.astype(float)*float(d["amp"])/2+float(d["offset"])
            fft = abs(np.fft.rfft(volts))*2/n
            fft[0] /= 2
            fft[-1] /= 2
            peak = 1+int(np.argmax(fft[1:]))
            if "ratio" in d:
                count = d["m"]
                estimate = read(self.estimate)
                fs = float(estimate) if estimate else None
                if fs is not None and not 10e6<=fs<=900e6:
                    raise ValueError("Leave the estimate blank or enter 10–900 MHz in Hz.")
            else:
                count = float(d.get("actual",d["freq"]))*n/fs
            if fs is None:
                timing = (f"EXT CLOCK IN × {count}/{n}   ·   {n:,} samples\n"
                          "Frequency follows the clock. Enter an optional estimate to display Hz.")
            else:
                note = "Configured" if clock=="Internal" else c["origin"]
                timing = (f"{note} {fs:,.10g} Hz   ·   {n:,} samples\n"
                          f"Record {n/fs*1e6:.7g} µs   ·   repeat {fs/n:,.7g} Hz in continuous mode   ·   AC peak bin {peak*fs/n:,.10g} Hz at {fft[peak]:.5g} Vpk")
            self.summary.setText(f"CH{self.channel}   /   calculated, unmeasured   ·   {timing}\n"
                f"Sample range {volts.min():.5g} to {volts.max():.5g} V at {d['load']}   ·   AWG {v:g} Vpp / {dc:g} V offset")
            coherent = abs(count-round(count))<1e-8
            if mode!="Continuous":
                warning = ("Gate controls playback duration." if mode=="Gated" else
                           f"One trigger plays the full {n/fs*1e6:.7g} µs record. Allow time to rearm.")
            elif d["shape"]=="Sine" and coherent and round(count)>0:
                m = round(count)
                warning = reference(fs*m/n if fs is not None else None,v)
                if d["load"]!="50 Ω" or dc!=0:
                    warning += " For reference use, select 50 Ω and zero offset."
                if clock=="External":
                    low,high = max(10e6,(REF_HZ-REF_TOL)*n/m),min(900e6,(REF_HZ+REF_TOL)*n/m)
                    if low<=high:
                        warning += f"\nFor this record, EXT CLOCK IN must be {low:,.2f}–{high:,.2f} Hz for a 10 MHz reference."
                    else:
                        warning += "\nThis ratio cannot reach the reference window with a supported external clock."
                    if c["origin"]=="Assumed":
                        warning += " Clock assumed. Use measured Hz with preset C."
            else:
                warning = "Not qualified as a continuous microwave reference."
            if not coherent and d["shape"] in SHAPES[:4]:
                warning += " Fractional cycles truncate at the record boundary."
            self.warning.setText(warning)
            self.plots[0].setLabel("bottom","Time" if fs else "Sample index",units="s" if fs else "")
            self.plots[1].setLabel("bottom","Frequency" if fs else "Cycles per sample",units="Hz" if fs else "")
            scale = fs or 1
            for plot,a,dx,color in [(self.plots[0],volts,1/scale,"#56e1ce"),(self.plots[1],fft,scale/n,"#ffbf66")]:
                plot.clear()
                plot.plot(np.arange(len(a))*dx,a,pen=color,autoDownsample=True,
                          symbol="o" if len(a)<=1500 else None,symbolSize=4,symbolBrush=color,symbolPen=None)
                plot.enableAutoRange()
            if show is not False:
                self.views.setCurrentIndex(0)
            return y,config,d,c
        except Exception as e:
            self.dirty()
            self.note(str(e))

    def note(self,msg):
        log.info(msg)
        self.console.appendPlainText(datetime.now().strftime("%H:%M:%S  ")+msg)

    def controls(self):
        self.address.setEnabled(not self.busy and not self.connected)
        for b in (self.refresh,self.connect_btn):
            b.setEnabled(self.address.isEnabled())
        for b in [self.disconnect_btn,self.query,self.upload,self.load,self.run,self.stop,*self.switches]:
            b.setEnabled(self.connected and not self.busy)
        self.kill.setEnabled(self.connected)
        self.status.setText("Working…" if self.busy else "Connected" if self.connected else "Disconnected")

    def connect_device(self):
        self.send("connect",read(self.address))

    def send(self,op,*args):
        if self.busy:
            if op=="emergency":
                self.pending_off = True
                self.note("OFF queued behind current VISA operation. Use front panel immediately.")
            return
        self.busy = True
        self.controls()
        self.request.emit(op,args)

    def finished(self,op,result,error):
        self.busy = False
        if error:
            self.note(f"{op} failed — {error}")
            self.actual.setText("Hardware state unknown. Check front panel.")
        elif op=="discover":
            self.address.clear()
            self.address.addItems(result)
            self.note(f"{len(result)} GPIB resources. Select only the AWG520 address.")
        elif op=="connect":
            self.connected = True
            self.idn.setText(result)
            self.note(result)
        elif op=="disconnect":
            self.connected = False
            self.uploaded.clear()
            self.idn.setText("No instrument identified")
            self.stage.setText("No active session")
            self.actual.setText("Disconnected. Physical outputs unchanged.")
        elif op=="upload":
            ch,name,key = result
            self.uploaded[ch]=(name,key)
            self.stage.setText("   /   ".join(f"CH{k} uploaded {val[0]}" for k,val in self.uploaded.items()))
            self.note(f"CH{ch} stored {name}. Not loaded.")
        else:
            self.actual.setText(result)
            self.note(op+"  "+result)
        self.controls()
        if self.pending_off:
            self.pending_off = False
            self.send("emergency")

    def confirm(self,msg):
        return QMessageBox.question(self,"Confirm physical action",msg,
            QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes

    def transfer(self,op):
        import hashlib
        record = self.preview()
        if record is None:
            return
        y,config,d,c = record
        ch = self.channel
        key = hashlib.sha256(y).digest(),config
        detail = ""
        if "ratio" in d:
            detail = f"Continuous sine at EXT CLOCK IN × {d['m']}/{len(y)}. No rate programmed.\n"
        elif "actual" in d:
            detail = f"Requested {d['freq']} Hz. Calculated {d['actual']:.12g} Hz.\n"
        if op=="upload":
            if self.confirm(detail+f"Write a new {len(y):,}-sample WFM file to the current AWG disk directory? No load or activation."):
                self.send(op,ch,y,key)
            return
        name,old = self.uploaded.get(ch,("",None))
        if old!=key:
            self.note("Upload this exact preview and configuration first.")
            return
        clock,fs,ref,mode,v,dc = config[:6]
        extra = "Confirm external signal compatibility measured at 50 Ω." if "External" in (clock,ref) else ""
        if len(config)>6:
            trigger = config[6]
            if trigger[0]=="Timer":
                extra += f"\nInternal trigger period {trigger[1]:g} µs."
            else:
                _,level,polarity,ohms = trigger
                direction = self.trigger["gate" if mode=="Gated" else "edge"].currentText()
                extra += f"\nTRIG IN will change to {ohms} Ω, {level:g} V, {direction}. Confirm source compatibility."
        elif mode!="Continuous":
            extra += "\nTrigger settings remain as configured on the AWG."
        rate = f" ({fs} Hz)" if fs is not None else ""
        if self.confirm(detail+f"Load {name} on CH{ch} at {v:g} Vpp, offset {dc:g} V into 50 Ω.\n"
                        f"Both channels share {clock} clock{rate}, {ref} reference and {mode} mode.\n"
                        f"{extra}\nConfirm normal output path, no added signals and outputs off. Apply?"):
            self.send(op,ch,name,config)

    def activate(self,op,*args):
        msg = f"Enable CH{args[0]} output" if args else "Run the AWG on both channels"
        if self.confirm(msg+" using the current hardware settings?\nLocal edits are not applied. Check front panel, clock, load, levels and scope connection before proceeding."):
            self.send(op,*args)

    def closeEvent(self,event):
        if self.busy:
            self.note("Wait for VISA to finish before closing.")
            event.ignore()
            return
        if self.connected:
            if not self.confirm("Close and disconnect? Outputs will remain in their current state."):
                event.ignore()
                return
            self.request.emit("disconnect",())
        self.thread.quit()
        self.thread.wait()


REF_HZ, REF_TOL = 10_000_000, 100


def reference(f,v):
    power = 10*math.log10(v*v/.4)
    frequency = "Unknown frequency"
    if f is not None:
        status = "in range" if abs(f-REF_HZ)<=REF_TOL else "OUT OF RANGE"
        frequency = f"{f:,.6f} Hz (Δ {f-REF_HZ:+,.6f} Hz) · {status}"
    level = "in range" if 0<=power<=10 else "OUT OF RANGE"
    return (f"83650B REF IN · {frequency} [10 MHz ±100 Hz]\n"
            f"Ideal sine into 50 Ω · {power:+.3f} dBm · {level} [0 to +10 dBm]. Verify at receiver.")


if __name__=="__main__":
    app = QApplication(sys.argv)
    window = Window()
    if "--laser65" in sys.argv:
        window.preset.setCurrentText("F   65 MHz laser to 10 MHz")
        window.apply_preset()
    window.show()
    sys.exit(app.exec())

