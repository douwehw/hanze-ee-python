# Real-time Pendulum Dashboard (`assignment-2-python`)

An interactive Python dashboard for acquiring, processing, visualizing, and logging a **100 Hz** pendulum angle data stream. Built with **PyQt6**, **PyQtGraph**, **NumPy**, and Python **multiprocessing**, the application supports both a built-in damped-pendulum simulator and live serial input from an **ESP32** microcontroller.

Developed for *Bachelor Electrical Engineering — Year 2, Assignment 2: Real-time Pendulum Dashboard, Multiprocessing & Data Logging*.

---

## Key Features

- **100 Hz Multiprocessing Acquisition:** Runs data generation or ESP32 serial reading in a dedicated `multiprocessing.Process` so the GUI never stutters or freezes.
- **Packet Parsing & Validation:** Parses `$PEND,<timestamp_ms>,<raw_adc_value>,<status_flag>*<checksum>\r\n` frames and validates headers, field ranges, and checksums before queuing data.
- **Built-in Simulation Mode:** Generates realistic damped-pendulum `$PEND` packets with Start/Stop controls in the GUI so the full pipeline can run without hardware attached.
- **Strict State Management:** Enforces mutually exclusive `CALIBRATING` and `MEASURING` states (passing through `IDLE`), both in the processor logic and via UI button locking.
- **Real-time Dashboard Visualizations:**
  - Custom `QPainter` **digital pendulum** widget tracking the live angle θ.
  - Live **Angle vs. Time (θ vs. t)** plot (`pyqtgraph.PlotWidget`) backed by a fixed-length ring buffer.
  - Live **angle distribution histogram** (`pyqtgraph.BarGraphItem` via `numpy.histogram`).
  - Live **statistics panel** showing current θ, `θ_max`, `θ_min`, and RMS.
- **Interactive Calibration:** Collects raw ADC readings to compute a zero offset, updates active scaling immediately, and saves/reloads calibration from `calibration.json`.
- **Structured Data Logging:** Exports full-resolution 100 Hz measurement streams to `.csv` or `.npz` files without dropping samples between GUI frames.

---

## Repository Structure

```text
assignment-2/
├── src/
│   ├── main.py              # Application entry point & clean process teardown
│   ├── sensor_worker.py     # Multiprocessing ESP32 serial reader/simulator & parser
│   ├── processor.py         # PendulumState enum, DataProcessor, ring buffers & stats
│   ├── logger.py            # DataLogger class for .csv / .npz export
│   └── gui/
│       ├── main_window.py   # PyQt6 MainWindow, PyQtGraph plots & QTimer loop
│       └── pendulum_view.py # Custom PendulumWidget drawing the digital pendulum
├── requirements.txt         # Python dependencies
└── README.md                # Project guide and architecture explanation
```

*(When calibration is saved from the GUI, `calibration.json` is generated at runtime and reloaded automatically on the next launch.)*

---

## Getting Started

### Prerequisites

- Python 3.10+ (uses standard `X | Y` union type annotations)
- Dependencies listed in `requirements.txt`: `PyQt6`, `pyqtgraph`, `numpy`, and `pyserial`

### Installation

```bash
python -m venv .venv

# macOS / Linux
source .venv/bin/activate

# Windows (PowerShell)
.venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

### Running the Dashboard

```bash
python src/main.py
```

Click **Start Simulation** to begin streaming at 100 Hz into the pendulum widget, live plots, and statistics panel.

### Standalone Module Checks

Each core module includes a small `__main__` self-test:

```bash
python src/sensor_worker.py     # Verifies 100 Hz stream, packet builder & parser
python src/processor.py         # Verifies state locking, calibration & statistics
python src/logger.py            # Verifies .csv and .npz file export
python src/gui/pendulum_view.py # Previews the animated PendulumWidget standalone
```

### Switching to a Real ESP32

`src/main.py` defaults to simulation mode (`simulate=True`). To read from an ESP32 over USB/UART instead, update the `SensorWorker` instantiation in `src/main.py`:

```python
worker = SensorWorker(
    data_queue=data_queue,
    simulate=False,
    port="/dev/ttyUSB0",  # e.g., /dev/cu.usbserial-* on macOS or COM3 on Windows
    baudrate=115200,
    zero_offset=processor.zero_offset,
)
```

*(The `pyserial` module is imported lazily inside `_run_serial()` so simulation mode runs without serial hardware connected.)*

---

## Architecture & Control Loop

Data acquisition and GUI rendering run in **two separate OS processes** linked by a `multiprocessing.Queue`:

```text
  [ PROCESS 1: SensorWorker (100 Hz Producer) ]
       │  Every 10 ms (when active):
       │   1. Generate simulated damped-pendulum sample OR read ESP32 serial line
       │   2. Validate "$PEND,<ts>,<adc>,<status>*<checksum>\r\n"
       │   3. Push parsed sample dict into multiprocessing.Queue
       ▼
  ╔════════════════════════════════════╗
  ║       multiprocessing.Queue        ║
  ╚════════════════════════════════════╝
       │  Every 33 ms (~30 FPS QTimer tick in GUI process):
       ▼
  [ PROCESS 2: MainWindow (GUI Consumer & Controller) ]
       ├─► 1. DataProcessor.drain_queue() pulls ALL queued 100 Hz samples
       ├─► 2. MEASURING: converts ADC → θ, writes to ring buffers & DataLogger
       │      CALIBRATING: appends raw_adc to calibration buffer only
       ├─► 3. Updates visuals once per frame:
       │        • PendulumWidget (live angle θ)
       │        • Angle vs. Time PlotWidget (setData)
       │        • Histogram BarGraphItem (30 bins via NumPy)
       │        • Statistics QLabels (current θ, θ_max, θ_min, RMS)
       └─► 4. Cross-process Events/Value synchronize Start, Pause, Stop & zero_offset
```

Separating the 100 Hz producer from the ~30 FPS consumer ensures zero lost measurement samples (every tick drains the full queue) while keeping UI redraws lightweight and responsive.

### Core Classes

| Class | File | Responsibility |
| --- | --- | --- |
| `SensorWorker` | `src/sensor_worker.py` | Inherits from `multiprocessing.Process`. Reads ESP32 serial data or generates simulated `$PEND` packets at 100 Hz, verifies checksums, and pushes parsed dictionaries into `multiprocessing.Queue`. |
| `PendulumState` | `src/processor.py` | `Enum` defining the three operating states: `IDLE`, `CALIBRATING`, and `MEASURING`. |
| `DataProcessor` | `src/processor.py` | Enforces state transitions, computes/persists `zero_offset`, converts raw ADC counts to angle θ, manages fixed-size `collections.deque` ring buffers (default: 1000 samples = 10 s at 100 Hz), and calculates RMS, min/max, and histograms with NumPy. |
| `DataLogger` | `src/logger.py` | Streams measurement samples to `.csv` or buffers typed NumPy arrays and exports `.npz` archives on stop. |
| `PendulumWidget` | `src/gui/pendulum_view.py` | Custom `QWidget` using `QPainter` to draw the support beam, vertical equilibrium reference, swing arc, rod, bob, and numeric angle readout. |
| `MainWindow` | `src/gui/main_window.py` | `QMainWindow` assembling controls, live plots, statistics, state locking, and the 33 ms `QTimer` refresh loop; handles clean worker shutdown in `closeEvent`. |

---

## Data Protocol, Design Decisions & Math

### Packet Format

```text
$PEND,<timestamp_ms>,<raw_adc_value>,<status_flag>*<checksum>\r\n
```

- **Checksum algorithm:** Standard NMEA-style **XOR** checksum over all characters between `$` and `*`, formatted as 2 uppercase hexadecimal characters.
- **Note on illustrative example:** For payload `PEND,104520,2048,1`, the XOR checksum is `0E`, so `$PEND,104520,2048,1*0E\r\n` passes validation. Packets with a mismatched checksum (such as `*4B` in the assignment's illustrative example) are intentionally discarded and return `None` from `parse_packet()`.

### ADC-to-Angle Calibration

Using a 12-bit ADC range (`0–4095`) centered by default at `zero_offset = 2048.0`:

```text
θ (deg) = (raw_adc - zero_offset) × (360.0 / 4096.0)
```

`DataProcessor` recomputes `angle_deg` from `raw_adc` using its active `zero_offset`, so updated calibration parameters take effect immediately for subsequent measurements.

### Simulation Signal

When `simulate=True`, `SensorWorker` generates a damped cosine wave centered at ADC `2048`:

- Initial amplitude: `45.0°`
- Oscillation frequency: `0.75 Hz` (~1.33 s period)
- Exponential damping constant: `0.08`
- Additive Gaussian sensor noise: `σ = 0.25°`

---

## State Management (Mutually Exclusive)

Direct transitions between `CALIBRATING` and `MEASURING` are blocked by `DataProcessor.set_state()` and mirrored by UI locking in `MainWindow._update_ui_state()`:

| State | Active Controls | Locked Controls |
| --- | --- | --- |
| `IDLE` | Start Simulation, Start Calibration, Save Calibration, Format selector | Stop Simulation, Stop Calibration, Set Zero Offset, Start/Stop Logging |
| `CALIBRATING` | Stop Calibration, Set Zero Offset, Save Calibration | Start/Stop Simulation, Format selector, Start/Stop Logging |
| `MEASURING` | Stop Simulation, Start/Stop Logging (format locked once logging starts) | Start/Stop Calibration, Set Zero Offset, Save Calibration |

During `CALIBRATING`, incoming samples update only the calibration buffer (`maxlen=200`) and are excluded from the live plots and logger.

---

## Data Logging Format

Both `.csv` and `.npz` exports record the same four fields for every sample received while logging is active:

| Column / Key | Type | Description |
| --- | --- | --- |
| `timestamp_ms` | `int64` | Packet timestamp in milliseconds |
| `raw_adc` | `int32` | Raw 12-bit ADC count (`0–4095`) |
| `angle_deg` | `float64` | Calibrated angle θ in degrees |
| `status_flag` | `int32` | Packet status flag |

- **CSV:** Written row by row as data arrives (`angle_deg` formatted to 6 decimal places).
- **NPZ:** Buffered in memory and written with `numpy.savez()` when **Stop Logging** is clicked (or automatically if the simulation stops or window closes while logging).

---

## Git Workflow

Commits follow present-tense imperative messages, for example:

```bash
git add README.md
git commit -m "Add README documenting architecture, protocol, and usage"
```
