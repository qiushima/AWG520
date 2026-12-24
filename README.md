# AWG520 waveform laboratory

Install 64-bit Python 3.12 on Windows. For live instrument control, install NI-488.2 and NI-VISA with the GPIB passport. LabVIEW is optional. Open PowerShell in the project directory and run the following commands. After setup, double-click **Start AWG520.cmd** to launch the GUI.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m unittest -v
.\.venv\Scripts\python gui.py
```

## First connection

1. Restart Windows after driver installation. Check Device Manager for NI GPIB-USB-HS without a warning. Connect and power the AWG. Check its GPIB address on the front panel. Use a dedicated bus and close other controllers.
2. Click **Refresh VISA**, select only the matching GPIB address and click **Connect**. Connect sends only `*IDN?` and rejects other models. The identification includes the firmware string. **Read settings** requests settings separately. The rate field is a setting, not a frequency counter. No other devices receive identification queries.
3. For diagnostics, run `.\.venv\Scripts\python transport.py` to enumerate GPIB resources. Append a listed address to identify only that instrument. Errors and GUI results are logged in awg.log. An empty list after reboot warrants checking Device Manager, the GPIB cable, power and bus addresses before retrying.
4. Test only with a scope first. Check normal analog output, no added signals, correct load, marker connections, filters and front-panel levels. Keep other equipment disconnected from outputs. Stop and switch both channels off before upload or load. Commands affect the real instrument. There is no virtual instrument.

## Operating sequence

Choose **Design mode** before generating the preview.

| Goal | Mode | Settings |
|---|---|---|
| Check whether the output follows the laser clock | Divider | Enter `13` or `1/13` for one sine cycle per 13 ticks. Leave **Clock estimate · Hz** blank. |
| Reproduce the original 65 MHz conversion | Divider | Enter `2/13`. An optional estimate of `65086871` Hz reveals an output of 10,013,364.77 Hz, about 13.365 kHz above target. |
| Generate a reference near 10 MHz | Frequency | Choose **External** as sample source. Enter the measured EXT CLOCK IN rate in Hz, choose **Measured by user**, select **C   Microwave reference** and click **Use preset**. |

Divider uses EXT CLOCK IN and continuous playback for both channels. Each channel has its own ratio. The preview uses sample index and cycles per sample until you enter a clock estimate. Changing the estimate leaves the waveform and hardware settings unchanged. The program fits whole cycles to the shortest legal record and rejects unsupported ratios. Switching design modes only edits the local setup.

For example, with a measured clock of 65,086,871 Hz, preset C fits 176,411 cycles into 1,148,204 samples for a calculated 9,999,999.999983 Hz. Verify the measured frequency and level after filtering at the receiver. Both designs track changes in the physical sample clock proportionally. If the clock center changes, measure again and regenerate the frequency-mode record. A preview within limits cannot confirm hardware lock.

**Start Laser 65 MHz.cmd** opens Preset F with external sampling, an assumed 65 MHz clock and a 10 MHz continuous sine at 0.5 Vpp into a high-impedance scope. Opening the launcher does not connect or enable outputs. This 80-cycle, 520-point record produces 2/13 of the actual incoming rate. The GUI does not measure or correct clock drift.

![65 MHz laser setup](clock-preview.png)

**Clock and trigger controls** apply to both channels. External sampling uses EXT CLOCK IN and leaves the 10 MHz reference selection internal when applied. Internal sampling exposes the sample rate and a choice of internal reference or 10 MHz REF IN. The laser optimizer also exposes the external frequency for planning.

| Run mode | Inputs to supply |
|---|---|
| Continuous | No trigger. The record repeats. |
| Triggered | Choose the timer period in µs or supply TRIG IN impedance, threshold and rising/falling edge. Each trigger starts one record. |
| Gated | Choose the TRIG IN load, threshold and active side of the threshold. |
| Enhanced | For a single waveform, use the same trigger settings as Triggered. Sequence editing is separate. |

Keep front panel leaves trigger settings unchanged. Custom settings are sent only on Load + apply. Check that the trigger source can drive the selected termination before applying. Changing to 50 Ω changes the physical input load. Allow rearm time between triggers. The timer controls record starts, independently of the waveform frequency. These settings do not control the oscilloscope trigger.

**Auto points** is enabled independently on CH1 and CH2 for Sine, Square, Pulse and Gaussian pulse. Enter the frequency in Hz. The GUI calculates whole cycles at the active sample clock and displays the cycle count, calculated frequency and record duration under Points. At 65 MHz, typing 5000 produces 13,000 samples for one 200 µs cycle. If an exact frequency cannot fit, check the displayed Δ in Hz before upload. A frequency too low to fit one cycle requires a lower clock.

Records up to 100,000 points preview automatically after a short typing pause. For larger records click **Generate preview**. Uncheck **Auto** to enter your own length. The cycles-per-record button also switches to manual length. Presets restore Auto. Burst, arbitrary, expression and CSV records use their own lengths. Editing fields never uploads a waveform or changes the instrument.

![Automatic point selection for a 5 kHz square wave](auto-check.png)

- Select CH1 or CH2. **Use preset** edits that channel and shared clock and mode locally. A and B use 520 points, 80 cycles and 0.5 Vpp. A uses internal 65 MHz. B assumes an external 65 MHz. For C enter externally measured Hz and select **Measured by user** before applying. C calculates a continuous nominal 10 MHz sine at 1 Vpp into 50 Ω. D defaults to two 100 kHz periods at 65 MHz with a 1 µs pulse from 0 to 1 V. For desired high and low levels set Vpp to high minus low and offset to their midpoint.
- **Generate preview** computes the record and peak-amplitude FFT. Zoom with the wheel and drag to pan. The FFT represents one repeated record. A fractional number of cycles can produce a discontinuity and multiple spectral lines. Use **Set frequency from cycles per record** for an integer ratio. Changing PRF may require new point and cycle counts. Width is Gaussian FWHM or rectangular pulse duration. Delay shifts the waveform in time. Burst cycles control only sine bursts.
- **Arbitrary** interpolates normalized comma-separated knots. **CSV** imports one numeric column without a header in [−1,1]. **Expression** supports t in seconds after delay, f in Hz, phase in radians, pi, + - * / ** %, sin, cos, abs, exp, sqrt and tanh. Try `sin(2*pi*f*t+phase)`. Use local trusted files. The GUI allows local calculation while disconnected. Long FFTs can briefly delay redraw.
- **Upload new file** writes a random Txxxxxxx.WFM on the current MAIN directory only after checking the catalog and available bytes. It checks the resulting size. It never deletes a file. Avoid concurrent writers. Remove temporary files manually when finished. This action leaves the waveform unselected. The instrument error query consumes an error entry during command checks.
- **Load + apply** requires the matching upload. It sets that channel's file, amplitude and offset plus the shared sample source, internal rate if applicable, 10 MHz reference and run mode. Changing either channel's clock changes both channels. Recheck both before running. Enhanced with a single WFM behaves like triggered mode. Sequence editing is outside this application. A failed transaction may leave partial settings. Check front-panel readback before proceeding.
- **Run** and **CH1 ON** or **CH2 ON** require separate explicit confirmation. They act on settings already in hardware. **Stop** and output OFF are separate commands. **Emergency Output OFF** requests both analog outputs off and stops playback. It cannot preempt an active VISA transfer, guarantee shutdown during a communication failure or replace a physical interlock. Use front-panel controls immediately when needed. Disconnect and exit preserve hardware state.

## Clock and level checks

The [Tektronix datasheet](https://www.tek.com/en/datasheet/awg520) specifies 256–4,194,048 samples in multiples of four and 10–900 MHz external sampling. These conservative limits take precedence over the larger editor and clock figures in the [user manual](https://download.tek.com/manual/071009951.pdf). Internal rate is 50 kHz–1 GHz. EXT CLOCK IN is AC coupled, 50 Ω, 0.25–1 Vpp, 40–60% duty, minimum pulse width 0.5 ns. The separate reference input accepts 10 MHz ±0.1 MHz, 0.2–3 Vpp into 50 Ω. Verify source drive capability before termination and measure XB4 under the intended load. Keep 1 MHz TTL away from the sample clock input.

The synchronization tab minimizes absolute frequency error across valid N using the nearest positive integer M strictly below Nyquist. Exact ties favor shorter records. At 65 MHz both 40/260 and 80/520 give exactly 10 MHz in the model. The first images are at 55 and 75 MHz. Verify filtering, spurs, timing jitter, phase coherence and receiver power experimentally. Triggering ten cycles every microsecond does not guarantee continuity.

The GUI checks the [83650B reference input specifications, page 6](https://testequipment.center/Product_Documents/Agilent-83650B-Specifications-99C31.pdf#page=6) separately for frequency (10 MHz ±100 Hz) and level (0 to +10 dBm into 50 Ω). Verify the receiver documentation before connection. Ideal sine power is Vpp²/(8 × 50) watts. A and B give −2.04 dBm, below that window. C gives +3.98 dBm before losses. The load selector describes the voltage at the chosen receiver. High Z assumes twice the terminated voltage, so the program halves the AWG settings. Switching physical loads changes actual voltage. Normal output accepts 20 mV–2 Vpp and ±1 V DC in 1 mV steps into 50 Ω.

## Protocol references

The original [Tektronix 071-0100-00 archival copy](https://w140.com/tekwiki/images/c/ca/071-0100-00.pdf) documents AWG control, source, output, mass memory and waveform format. The [Tektronix 070-A810-50 manual](https://download.tek.com/manual/070A81050.pdf) explicitly covers AWG520 and documents AWGControl:CLOCk:SOURce for sample source selection. SOURce1:ROSCillator:SOURce selects the separate reference. Older firmware may reject the sample source query. Load probes it before making changes. WFM uses MAGIC 1000, CRLF, an IEEE block of little-endian float32 samples and zero marker bytes, no optional clock trailer. MMEMory:DATA wraps the complete file in a second definite-length block.
