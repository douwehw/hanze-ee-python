import csv
from pathlib import Path
from typing import Any, Iterable, Optional, TextIO, Union

import numpy as np

class DataLogger:
    """Writes pendulum measurement series to strutured csv or npz files."""

    SUPPORTED_FORMATS = ("csv", "npz")
    COLUMNS = ("timestamp_ms", "raw_adc", "angle_deg", "status_flag")

    def __init__(self) -> None:
        self._is_logging: bool = False
        self._filepath: Optional[Path] = None
        self._format: Optional[str] = None
        self._sample_count: int = 0

        # CSV state
        self._csv_file: Optional[TextIO] = None
        self._csv_writer: Optional[Any] = None # This is a csv.writer

        # NPZ in-memory buffers (flushed on stop_logging)
        self._timestamps: list[int] = []
        self._raw_adcs: list[int] = []
        self._angles: list[float] = []
        self._statuses: list[int] = []

    @property
    def is_logging(self) -> bool:
        return self._is_logging

    @property
    def sample_count(self) -> int:
        return self._sample_count

    @property
    def filepath(self) -> Optional[Path]:
        return self._filepath

    @property
    def format(self) -> Optional[str]:
        return self._format

    def start_logging(
            self,
            filepath: Union[str, Path],
            file_format: Optional[str] = None,
    ) -> Path:
        """Open a new .csv or .npz logging session."""
        if self._is_logging:
            raise RuntimeError("Logging is already active.")

        path = Path(filepath)
        if file_format is not None:
            fmt = file_format.lower().lstrip(".")
        else:
            fmt = path.suffix.lower().lstrip(".")

        if fmt not in self.SUPPORTED_FORMATS:
            raise ValueError(
                f"Unsupported format '{fmt}', choose one of {self.SUPPORTED_FORMATS}"
            )

        if path.suffix.lower() != f".{fmt}":
            path = path.with_suffix(f".{fmt}")

        path.parent.mkdir(parents=True, exist_ok=True)

        if fmt == "csv":
            self._csv_file = open(path, mode="w", newline="", encoding="utf-8")
            self._csv_writer = csv.writer(self._csv_file)
            self._csv_writer.writerow(self.COLUMNS)
        else:
            self._timestamps = []
            self._raw_adcs = []
            self._angles = []
            self._statuses = []

        self._filepath = path
        self._format = fmt
        self._sample_count = 0
        self._is_logging = True
        return path

    def log_sample(
            self,
            timestamp_ms: int,
            raw_adc: int,
            angle_deg: float,
            status_flag: int,
    ) -> None:
        """Record a single measurement if logging is active"""
        if not self._is_logging:
            return

        ts = int(timestamp_ms)
        adc = int(raw_adc)
        angle = float(angle_deg)
        status = int(status_flag)

        if self._format == "csv" and self._csv_writer is not None:
            self._csv_writer.writerow([ts, adc, f"angle:.6f", status])
        elif self._format == "npz":
            self._timestamps.append(ts)
            self._raw_adcs.append(adc)
            self._angles.append(angle)
            self._statuses.append(status)

        self._sample_count += 1

    def log_samples(self, samples: Iterable[dict]) -> None:
        """Record an iterable of processed sample dicts"""
        if not self._is_logging:
            return

        for sample in samples:
            self.log_sample(
                timestamp_ms=sample["timestamp_ms"],
                raw_adc=sample["raw_adc"],
                angle_deg=sample["angle_deg"],
                status_flag=sample["status_flag"],
            )

    def stop_logging(self) -> Optional[Path]:
        """Flush and finalize the active log file. Returns its path or None"""
        if not self._is_logging:
            return None

        saved_path = self._filepath
        try:
            if self._format == "csv" and self._csv_file is not None:
                self._csv_file.flush()
                self._csv_file.close()
            elif self._format == "npz" and saved_path is not None:
                np.savez(
                    saved_path,
                    timestamp_ms=np.asarray(self._timestamps, dtype=np.int64),
                    raw_adc=np.asarray(self._raw_adcs, dtype=np.int32),
                    angle_deg=np.asarray(self._angles, dtype=np.float64),
                    status_flag=np.asarray(self._statuses, dtype=np.int32),
                )
        finally:
            self._csv_file = None
            self._csv_writer = None
            self._timestamps = []
            self._raw_adcs = []
            self._angles = []
            self._statuses = []
            self._is_logging = False
            self._filepath = None
            self._format = None

        return saved_path

if __name__ == "__main__":
    import tempfile

    sample_batch = [
        {"timestamp_ms": 0, "raw_adc": 2556, "angle_deg": 44.648438, "status_flag": 1},
        {"timestamp_ms": 10, "raw_adc": 2550, "angle_deg": 44.121094, "status_flag": 1},
        {"timestamp_ms": 20, "raw_adc": 2540, "angle_deg": 43.242188, "status_flag": 1},
    ]

    logger = DataLogger()
    with tempfile.TemporaryDirectory() as tmp:
        # CSV test
        csv_path = logger.start_logging(Path(tmp) / "run_1.csv")
        logger.log_samples(sample_batch)
        logger.stop_logging()
        print(f"CSV ({logger.sample_count} rows):")
        print(csv_path.read_text(encoding="utf-8").strip())

        # NPZ test
        npz_path = logger.start_logging(Path(tmp) / "run_1.npz")
        logger.log_samples(sample_batch)
        logger.stop_logging()
        with np.load(npz_path) as data:
            print(f"\nNPZ ({logger.sample_count} rows) keys:", data.files)
            print("angle_deg array:", data["angle_deg"])
