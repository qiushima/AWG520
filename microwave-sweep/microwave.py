import csv
import math
import warnings
import time
from contextlib import ExitStack, closing
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

import pyvisa

ROOT = Path(__file__).resolve().parent / "Sweep data"


class GeneratorPanel(NamedTuple):
    power_dbm: float
    reference: str
    automatic: bool

    def summary(self):
        mode = "Auto" if self.automatic else "Manual"
        return f"{self.power_dbm:g} dBm   •   10 MHz   {mode} / {self.reference}"


def read_generator_panel(source):
    """Read the indicated settings. Reference selection alone does not prove lock."""
    power = number(source.query("POW:LEV?"))
    auto = source.query("ROSC:SOUR:AUTO?").strip().upper()
    reference = source.query("ROSC:SOUR?").strip().upper()
    if auto not in ("0", "+0", "OFF", "1", "+1", "ON"):
        raise ValueError("Invalid automatic reference selection response")
    return GeneratorPanel(power, reference, auto in ("1", "+1", "ON"))


def return_to_panel(device):
    # Address this instrument only. Never change REN for the entire bus.
    try:
        device.control_ren(pyvisa.constants.RENLineOperation.address_gtl)
    except pyvisa.errors.VisaIOError as exc:
        warnings.warn(f"Could not return {device.resource_name} to local control. Press LOCAL. {exc}")


def number(value):
    value = float(value)
    if not math.isfinite(value) or abs(value) >= 1e30:
        raise ValueError("Invalid instrument reading")
    return value


def panel(lock):
    index = int(lock.query("OFLT?"))
    slope = int(lock.query("OFSL?"))
    if not 0 <= index < 20 or not 0 <= slope < 4:
        raise ValueError("Unexpected SR830 filter settings")
    tau = (1, 3)[index % 2] * 10.0 ** (index // 2 - 5)
    return tau, (slope + 1) * 6, tau * (5, 7, 9, 10)[slope]


def identify(device):
    return device.query("*IDN?").strip()


def check_pair(lock, source):
    lid = identify(lock)
    if "SR830" not in lid.upper().replace(" ", ""):
        raise ValueError("Check lock-in address. Received " + lid)
    sid = identify(source)
    if "83650B" not in sid.upper().replace(" ", ""):
        raise ValueError("Check generator address")
    if source.query("FREQ:MODE?").strip().upper() not in ("CW", "FIX", "FIXED"):
        raise ValueError("Select fixed CW frequency mode on the generator first.")
    original = number(source.query("FREQ:CW?"))
    if original <= 0:
        raise ValueError("Invalid generator frequency")
    rf = rf_state(source)
    return lid, sid, original, rf, read_generator_panel(source), *panel(lock)


def tune(source, hz):
    source.write(f"FREQ:CW {hz:.3f} HZ")
    if int(source.query("*OPC?")) != 1:
        raise RuntimeError("Generator did not complete frequency change")
    actual = number(source.query("FREQ:CW?"))
    if abs(actual - hz) > 1:
        raise RuntimeError(f"Requested {hz:g} Hz but read {actual:g} Hz")
    return actual


def rf_state(source):
    value = source.query("POW:STAT?").strip().upper()
    if value in ("1", "ON", "+1"):
        return True
    if value in ("0", "OFF", "+0"):
        return False
    raise ValueError(f"Unknown RF output state: {value!r}")


def disable_rf(source):
    for _ in range(2):
        try:
            source.write("POW:STAT OFF")
            if not rf_state(source):
                return
        except Exception:
            time.sleep(.1)
    raise RuntimeError("RF OFF not confirmed. Check the generator immediately. Frequency left in place.")


def compare(paths, output):
    """Pair two completed sweeps by frequency and save differences in native units."""
    with paths[0].open(newline="", encoding="utf-8") as f, paths[1].open(newline="", encoding="utf-8") as g:
        pairs = list(zip(csv.DictReader(f), csv.DictReader(g), strict=True))
    if not all(off["requested_Hz"] == on["requested_Hz"] for off, on in pairs):
        raise ValueError("RF-off and RF-on frequency grids differ")
    channels = ("X_V", "Y_V", "R_V", "theta_deg")
    with output.open("x", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["frequency_GHz", "time_off", "time_on"] +
                        [f"{mode}_{c}" for c in channels for mode in ("off", "on", "on_minus_off")])
        for off, on in pairs:
            row = [float(on["requested_Hz"])/1e9, off["time_local"], on["time_local"]]
            for c in channels:
                row.extend((off[c], on[c], float(on[c]) - float(off[c])))
            writer.writerow(row)


def acquire(source, lock, info, settings, stop, point, report, folder=ROOT, on_panel=None,
            paired=False):
    lid, sid, original, rf, initial, tau, slope, wait = info
    start, end, count, before_ms, *pause = settings
    after_read = pause[0] / 1000 if pause else 1.0
    demo = source is None
    if not demo and paired and rf:
        raise ValueError("Turn RF off before starting a paired sweep.")
    if count < 2 or abs(end - start) < count - 1 or before_ms < 0 or after_read < 0:
        raise ValueError("Invalid frequency grid or delay")
    delay = (.025 if demo else wait) if before_ms == 0 else before_ms / 1000
    folder.mkdir(exist_ok=True, parents=True)
    prefix = ("DEMO_" if demo else "SR830_") + datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    paths = []
    changed = False
    try:
        for enabled in ((False, True) if paired else (rf,)):
            if stop.is_set():
                break
            path = folder / (prefix + ("_RF_ON.csv" if enabled else "_RF_OFF.csv"))
            with path.open("x", newline="", encoding="utf-8") as file:
                paths.append(path)
                report(str(path))
                out = csv.writer(file)
                out.writerow(["time_local", "requested_Hz", "readback_Hz", "X_V", "Y_V", "R_V", "theta_deg",
                              "tau_s", "slope_dB_oct", "delay_s", "lock_in", "source", "original_Hz",
                              "post_read_s", "power_setpoint_dBm", "ref_10MHz_source", "ref_auto",
                              "RF_on", "measured_pre_read_s", "generator_condition"])
                for i in range(count):
                    if stop.is_set():
                        break
                    hz = start + (end - start) * i / (count - 1)
                    actual, generator, condition = hz, initial, ""
                    if not demo:
                        turn_on = paired and enabled and i == 0
                        if rf_state(source) != (enabled and not turn_on):
                            raise RuntimeError("Unexpected RF state. Check generator.")
                        changed = True
                        actual = tune(source, hz)
                        if turn_on:
                            if read_generator_panel(source) != initial or rf_state(source):
                                raise RuntimeError("Generator settings changed. RF-on sweep cancelled.")
                            if stop.is_set():
                                break
                            source.write("POW:STAT ON")
                            if int(source.query("*OPC?")) != 1 or not rf_state(source):
                                raise RuntimeError("Could not verify RF on.")
                    began = time.monotonic()
                    if stop.wait(delay):
                        break
                    if demo:
                        t = (i / (count - 1) - .52) * 18
                        x = .001 * (1 - (.6 if enabled else 0) / (1 + t*t) + .006 * math.sin(i * 4))
                        y = .0005 * t / (1 + t*t) if enabled else 0.0
                        values = x, y, math.hypot(x, y), math.degrees(math.atan2(y, x))
                        elapsed = time.monotonic() - began
                    else:
                        elapsed = time.monotonic() - began
                        values = tuple(map(number, lock.query("SNAP? 1,2,3,4").split(",")))
                        if len(values) != 4:
                            raise ValueError("Incomplete SR830 response")
                        generator = read_generator_panel(source)
                        if on_panel:
                            on_panel(generator)
                        if rf_state(source) != enabled or generator != initial or panel(lock)[:2] != (tau, slope):
                            raise RuntimeError("Instrument settings changed during the sweep.")
                        actual = number(source.query("FREQ:CW?"))
                        if abs(actual - hz) > 1:
                            raise RuntimeError("Frequency changed during measurement.")
                        condition = int(source.query("STAT:QUES:COND?"))
                    out.writerow([datetime.now().isoformat(timespec="milliseconds"), hz, actual, *values,
                                  tau, slope, delay, lid, sid, original, after_read,
                                  *(generator if generator else ("", "", "")), int(enabled), elapsed, condition])
                    file.flush()
                    point((actual, *values))
                    if stop.wait(after_read):
                        break
    finally:
        if changed:
            if paired:
                disable_rf(source)
            try:
                tune(source, original)
            except Exception as exc:
                raise RuntimeError(f"Check generator manually! Could not restore {original} Hz. {exc}") from exc
    if paired and not stop.is_set() and len(paths) == 2:
        output = folder / (prefix + "_comparison.csv")
        compare(paths, output)
        report(str(output))
        return output
    return paths[-1] if paths else None


def perform(action, addresses, settings, expected, stop, point, report, on_panel=None):
    with ExitStack() as stack:
        source = lock = None
        if addresses is None:
            info = ("Demo SR830", "Demo generator", 6.2e9, True, None, .01, 12, .07)
        else:
            rm = stack.enter_context(closing(pyvisa.ResourceManager()))
            if action == "scan":
                return rm.list_resources("GPIB?*::INSTR")
            if addresses[0] == addresses[1]:
                raise ValueError("Choose two different GPIB addresses")
            lock, source = [stack.enter_context(closing(rm.open_resource(
                addr, timeout=5000, write_termination="\n", read_termination=None, send_end=True)))
                for addr in addresses]
            for device in (lock, source):
                stack.callback(return_to_panel, device)
            info = check_pair(lock, source)
        if action == "check":
            return info
        if action not in ("run", "pair"):
            raise ValueError("Unknown operation")
        if action == "pair" and expected != info:
            raise ValueError("Settings changed since confirmation. Check instruments again.")
        if expected is None or info[:4] != expected[:4] or info[5:] != expected[5:]:
            raise ValueError("Instruments or settings changed. Check instruments again.")
        if on_panel and info[4] is not None:
            on_panel(info[4])
        return acquire(source, lock, info, settings, stop, point, report, on_panel=on_panel,
                       paired=action == "pair")
