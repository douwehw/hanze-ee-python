from collections import deque
from datetime import datetime, timezone
from enum import Enum
import json
from pathlib import Path
import queue
from typing import Any, Optional, Union

import numpy as np

class PendulumState(Enum):
    """Mutually exclusive operating modes for the pendulum dashboard"""

    IDLE = "IDLE"
    CALIBRATING = "CALIBRATING"
    MEASURING = "MEASURING"

class DataProcessor:
    """Manages operating state, calibration offsets, ring buffers, and
    statistics for incoming pendulum samples
    """

    ADC_LEVELS = 4096.0
    FULL_SCALE_DEG = 360.0

    def __init__(
            self,
            buffer_size: int = 1000,
            cal_buffer_size: int = 200,
            zero_offset: float = 2048.0,
            calibration_file: Union[str, Path] = "calibration.json",
    ) -> None:
        self.state: PendulumState = PendulumState.IDLE
        self.zero_offset: float = float(zero_offset)
        self.calibration_file: Path = Path(calibration_file)

        # Fixed-length ring buffers for real-time plotting (default: 10s at 100Hz)
        self.time_buffer: deque[float] = deque(maxlen=buffer_size)
        self.angle_buffer: deque[float] = deque(maxlen=buffer_size)

        # Seperate buffer used only while calibrating
        self.calibration_buffer: deque[int] = deque(maxlen=cal_buffer_size)

        self.latest_sample: Optional[dict] = None
        self.latest_raw_adc: Optional[int] = None

    def set_state(self, new_state: PendulumState) -> None:
        """Transition to a new operating state.

        CALIBRATING and MEASURING are strictly mutually exclusive:
        you must return to IDLE before switching between them.
        """
        if not isinstance(new_state, PendulumState):
            raise TypeError("new_state must be a PendulumState member.")

        if {self.state, new_state} == {
            PendulumState.CALIBRATING,
            PendulumState.MEASURING,
        }:
            raise ValueError(
                f"Cannot transition directly from {self.state.value} to {new_state.value}. Return to IDLE first."
            )

        self.state = new_state

    def start_calibration(self) -> None:
        """Enter CALIBRATING mode and clear previous calibration readings."""
        self.set_state(PendulumState.CALIBRATING)
        self.calibration_buffer.clear()

    def stop_calibration(self) -> None:
        """Leave CALIBRATING mode and return to IDLE."""
        if self.state == PendulumState.MEASURING:
            raise ValueError("Cannot stop calibration while in MEASURING mode.")
        self.set_state(PendulumState.IDLE)

    def start_measuring(self, clear_buffer: bool = True) -> None:
        """Enter MEASURING mode, optionally clearing the old plot buffers."""
        self.set_state(PendulumState.MEASURING)
        if clear_buffer:
            self.clear_buffers()

    def stop_measuring(self) -> None:
        """Leave MEASURING mode and return to IDLE."""
        if self.state == PendulumState.CALIBRATING:
            raise ValueError("Cannot stop measuring while in CALIBRATING mode.")
        self.set_state(PendulumState.IDLE)

    def clear_buffers(self) -> None:
        """Clear measurement plot buffers and latest processed sample."""
        self.time_buffer.clear()
        self.angle_buffer.clear()
        self.latest_sample = None

    # -------------------
    # Calibration helpers
    # -------------------
    def adc_to_angle(self, raw_adc: int) -> float:
        """Convert a raw 12-bit ADC count to a calibrated angle in degrees."""
        return (raw_adc - self.zero_offset) * (self.FULL_SCALE_DEG / self.ADC_LEVELS)

    def set_zero_offset(self, raw_adc: Optional[float] = None) -> float:
        """Set the active ADC zero offset.

        Uses the provided value if given, otherwise averages collected
        calibration samples, falling back on the latest raw ADC reading.
        """
        if self.state == PendulumState.MEASURING:
            raise ValueError("Calibration settings are locked in MEASURING mode.")

        if raw_adc is not None:
            offset = float(raw_adc)
        elif self.calibration_buffer:
            offset = float(np.mean(self.calibration_buffer))
        elif self.latest_raw_adc is not None:
            offset = float(self.latest_raw_adc)
        else:
            raise ValueError("No calibration samples available yet.")

        self.zero_offset = offset
        return self.zero_offset

    def save_calibration(
            self, filepath: Optional[Union[str, Path]] = None
            ) -> Path:
        """Persist the active zero offset to a JSON file."""
        if self.state == PendulumState.MEASURING:
            raise ValueError("Calibration settings are locked in MEASURING mode.")

        target = Path(filepath) if filepath is not None else self.calibration_file
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "zero_offset": self.zero_offset,
            "saved_at": datetime.now(timezone.utc).isoformat()
        }
        target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return target

    def load_calibration(
            self, filepath: Optional[Union[str, Path]]
    ) -> float:
        """Load zero offset from JSON if present, otherwise keep current value"""
        target = Path(filepath) if filepath is not None else self.calibration_file
        if not target.exists():
            return self.zero_offset

        data = json.loads(target.read_text(encoding="utf-8"))
        self.zero_offset = float(data["zero_offset"])
        return self.zero_offset

    # -----------------------------------
    # Queue ingestion & sample processing
    # -----------------------------------
    def process_sample(self, sample: dict) -> Optional[dict]:
        """Process one parsed dict according to the active state.

        Returns the calibrated measurement dict in MEASURING mode.
        Returns None if in IDLE / CALIBRATING modes.
        """
        if self.state == PendulumState.IDLE:
            return None

        timestamp_ms = int(sample["timestamp_ms"])
        raw_adc = int(sample["raw_adc"])
        status_flag = int(sample["status_flag"])
        self.latest_raw_adc = raw_adc

        if self.state == PendulumState.CALIBRATING:
            self.calibration_buffer.append(raw_adc)
            return None

        # We are in MEASURING mode
        angle_deg = self.adc_to_angle(raw_adc)
        time_s = timestamp_ms / 1000.0
        processed = {
            "timestamp_ms": timestamp_ms,
            "time_s": time_s,
            "raw_adc": raw_adc,
            "angle_deg": angle_deg,
            "status_flag": status_flag,
        }
        self.time_buffer.append(time_s)
        self.angle_buffer.append(angle_deg)
        self.latest_sample = processed
        return processed

    def drain_queue(self, data_queue: Any) -> list[dict]:
        """Drain all currently available samples from a queue without blocking.

        Returns the list of calibrated dicts processed while in MEASURING mode.
        """
        processed_samples: list[dict] = []
        while True:
            try:
                sample = data_queue.get_nowait()
            except queue.Empty:
                break

            result = self.process_sample(sample)
            if result is not None:
                processed_samples.append(result)

        return processed_samples

    # -----------------------
    # Plot data & statistics
    # -----------------------
    def get_plot_data(self) -> tuple[np.ndarray, np.ndarray]:
        """Return (time_s, angle_deg) arrays from ring buffers."""
        return (
            np.asarray(self.time_buffer, dtype=np.float64),
            np.asarray(self.angle_buffer, dtype=np.float64),
        )

    def get_statistics(self) -> dict:
        """Compute live statistics over the current angle angle ring buffer."""
        if not self.angle_buffer:
            return {
                "current": 0.0,
                "min": 0.0,
                "max": 0.0,
                "rms": 0.0,
                "count": 0.0,
            }

        angles = np.asarray(self.angle_buffer, dtype=np.float64)
        return {
            "current": float(angles[-1]),
            "min": float(np.min(angles)),
            "max": float(np.max(angles)),
            "rms": float(np.sqrt(np.mean(np.square(angles)))),
        }

    def get_histogram(self, bins: int = 30) -> tuple[np.ndarray, np.ndarray]:
        """Compute angle distribution histogram as (counts, bin_edges)."""
        if not self.angle_buffer:
            return np.array([], dtype=np.int64), np.array([], dtype=np.float64)

        angles = np.asarray(self.angle_buffer, dtype=np.float64)
        counts, edges = np.histogram(angles, bins=bins)
        return counts, edges

if __name__ == "__main__":
    import tempfile

    processor = DataProcessor(buffer_size=100)

    # Verify mutual exclusivity
    processor.start_calibration()
    try:
        processor.start_measuring()
        raise AssertionError("Expected ValueError for CALIBRATING -> MEASURING")
    except ValueError as err:
        print("State lock works:" , err)

    # Test calibration averaging & save/load in a temp folder
    for adc in (2098, 2100, 2102):
        processor.process_sample(
            {"timestamp_ms": 0, "raw_adc": adc, "status_flag": 1}
        )
    offset = processor.set_zero_offset()
    print("Calibrated zero offset: ", offset)

    with tempfile.TemporaryDirectory() as tmp:
        cal_path = Path(tmp) / "calibration.json"
        processor.save_calibration(cal_path)
        processor.zero_offset = 0.0
        reloaded = processor.load_calibration(cal_path)
        print("Reloaded zero offset: ", reloaded)

    # Switch IDLE -> MEASURING and drain a queue of mock samples
    processor.stop_calibration()
    processor.start_measuring()

    mock_q: queue.Queue = queue.Queue()
    for i, adc in enumerate((2100, 2356, 2100, 1844)):
        mock_q.put(
            {"timestamp_ms": i * 10, "raw_adc": adc, "status_flag": 1}
        )

    processed = processor.drain_queue(mock_q)
    counts, edges = processor.get_histogram(bins=4)
    print(f"Processed {len(processed)} samples.")
    print("Statistics: ", processor.get_statistics())
    print("Histogram counts: ", counts.tolist())
    print("Histogram edges: ", [round(float(edge), 2) for edge in edges])
