# SR830 and 83650B microwave sweep

This Windows GUI steps the CW frequency of an HP/Agilent 83650B and reads X, Y, R and phase from a Stanford Research Systems SR830 over GPIB. The program opens in **Demo** mode. Use the channel menu to select a live trace. Each reading is saved immediately.

## Setup

Use Python 3.12 and run these commands in PowerShell from the `microwave-sweep` folder.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -v test_sweep
.\.venv\Scripts\python.exe sweep_gui.py
```

After setup, double-click **Start Microwave Sweep.cmd**. Demo mode and the tests use simulated instruments. Live operation also requires a VISA implementation and a GPIB driver such as NI-VISA and NI-488.2.

## Measure

1. Connect both instruments to the same GPIB controller with distinct addresses. Configure the SR830 to reply over GPIB. Choose its sensitivity, time constant, slope, phase and reference on the front panel.
2. Select SCPI and CW mode on the 83650B. Check that the entire frequency range and power are appropriate for the connected equipment. Set power, modulation and clock source manually. The GUI reads the reference selection, which by itself does not verify lock.
3. Choose **Live**, scan the bus and select the addresses. The starting selections are 8 for the SR830 and 17 for the 83650B. Click **Check instruments** and review the readings.
4. Set start, stop and points. Both endpoints are included. The default 5.50 to 6.70 GHz with 13 points gives a 100 MHz step. **Before read (ms)** accepts a fixed delay or Auto (zero). Auto waits 5, 7, 9 or 10 time constants for 6, 12, 18 or 24 dB/oct respectively. **After read (ms)** defaults to 1000 in Live mode.
5. Choose a sweep mode and press Start. Keep the PC awake. Minimize the window to leave the sweep running. Stop or close the window to request cancellation, then wait for cleanup.

### Single sweep

The generator keeps its current RF state. With RF off, the frequency column represents only the generator setting. With RF on, the program changes the CW frequency and leaves RF on when it restores the original frequency.

### Paired sweep

Start with RF off and check **Paired sweep**. Confirm the frequency range and front-panel power. The program collects the RF-off pass, returns to the first point and **enables RF automatically** for the second pass. On completion, cancellation or error, it attempts to switch RF off and verify that state before restoring the starting frequency. A PC crash, cable failure or power interruption can prevent cleanup. Check the physical RF indicator before disconnecting equipment.

To reproduce the 100 MHz timing, set the SR830 to 3 s and 18 dB/oct and enter 15000 ms before and 1000 ms after each reading. The 15 s override is shorter than the 27 s automatic wait. One filtered snapshot is recorded per step. No extra averaging is applied.

## Output

The local `Sweep data` folder is ignored by Git. Raw CSVs record frequency in Hz, X/Y/R in V, phase in degrees, timestamps, timing, power setpoint, reference selection, RF state and the generator condition register. The instrument identification fields may include serial numbers. Review files before sharing.

A completed pair also produces a comparison CSV with RF on minus RF off for each channel at matching frequencies. Phase differences are simple subtraction without unwrapping. The plot shows the current pass. Time drift between sweeps can contribute to the difference.
