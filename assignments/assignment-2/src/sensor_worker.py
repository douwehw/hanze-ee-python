import math
import multiprocessing
import queue
import random
import time
from typing import Optional, Union

class SensorWorker(multiprocessing.Process):
    """
    Inherits from `Multiprocessing.Queue`
    Reads serial data from ESP32 at 100Hz (or generates them every 10ms),
    validates header and checksum, parses the packet fields, and places
    parsed data into `Multiprocessing.Queue`
    """

    PACKET_HEADER = "PEND"
    ADC_MIN = 0
    ADC_MAX = 4095
    ADC_LEVELS = 4096.0
    FULL_SCALE_DEG = 360.0

    def __init__(
            self,
            data_queue: multiprocessing.Queue,
            simulate: bool = True,
            port: Optional[str] = None,
            baudrate: int = 115200,
            sample_rate_hz: float = 100.0,
            zero_offset: float = 2048.0
    ) -> None:
        super().__init__(daemon=True)
        self.data_queue = data_queue
        self.simulate = simulate
        self.port = port
        self.baudrate = baudrate
        self.sample_rate_hz = sample_rate_hz

        # Cross-process controls (created before .start() so parent & child share them)
        self._stop_event = multiprocessing.Event()
        self._active_event = multiprocessing.Event()
        self._reset_sim_event = multiprocessing.Event()
        self._zero_offset = multiprocessing.Value("d", float(zero_offset))

    # --------------------------------------
    # Control methods called from GUI / main
    # --------------------------------------
    def start_stream(self, reset_sim: bool = True) -> None:
        """ Start or resume 100hz sample stream."""
        if reset_sim:
            self._reset_sim_event.set()
        self._active_event.set()

    def pause_stream(self) -> None:
        """Pause data stream without shutting down process."""
        self._active_event.clear()

    def is_streaming(self) -> bool:
        """Return True if working is actively emitting data."""
        return self._active_event.is_set()

    def stop(self) -> None:
        """Signal worker loop to exit cleanly."""
        self._active_event.clear()
        self._stop_event.set()

    def set_zero_offset(self, offset_adc: float) -> None:
        """Update the active ADC zero offset used for angle conversion."""
        with self._zero_offset.get_lock():
            self._zero_offset.value = float(offset_adc)

    def get_zero_offset(self) -> float:
        """Return the current ADC zero offset safely."""
        with self._zero_offset.get_lock():
            return float(self._zero_offset.value)

    # ------------------------------------------------------------
    # Static helpers (static so unit tests can call them directly)
    # ------------------------------------------------------------
    @staticmethod
    def compute_checksum(payload: str) -> str:
        """Compute an NMEA-style XOR checksum over the payload string."""
        checksum = 0
        for ch in payload:
            checksum ^= ord(ch)
        return f"{checksum:02X}"

    @classmethod
    def verify_checksum(cls, payload: str, checksum_hex: str) -> bool:
        """Return True if checksum_hex matches the computed XOR checksum"""
        cleaned = checksum_hex.strip().upper()
        if len(cleaned) != 2:
            return False
        return cls.compute_checksum(payload) == cleaned

    @classmethod
    def adc_to_angle(cls, raw_adc: int, zero_offset: float) -> float:
        """Convert raw 12-bit ADC count to calibrated angle in degrees"""
        return (raw_adc - zero_offset) * (cls.FULL_SCALE_DEG / cls.ADC_LEVELS)

    @classmethod
    def angle_to_adc(cls, angle_deg: float, zero_offset: float = 2048.0) -> int:
        """Convert an angle in degrees to a clamped 12-bit ADC integer."""
        raw = round(zero_offset + angle_deg * (cls.ADC_LEVELS / cls.FULL_SCALE_DEG))
        return max(cls.ADC_MIN, min(cls.ADC_MAX, raw))

    @classmethod
    def build_packet(
        cls, timestamp_ms: int, raw_adc: int, status_flag: int = 1
    ) -> str:
        """Build a valid $PEND packet terminated with CRLF."""
        payload = f"{cls.PACKET_HEADER},{timestamp_ms},{raw_adc},{status_flag}"
        checksum = cls.compute_checksum(payload)
        return f"${payload}*{checksum}\r\n"

    @classmethod
    def parse_packet(
        cls, raw_line: Union[str, bytes], zero_offset: float = 2048.0
    ) -> Optional[dict]:
        """Validate and parse a $PEND packet into a sample dictionary

        Returns None if the packet header, structure, checksum, or field ranges
        are invalid.
        """

        if isinstance(raw_line, bytes):
            try:
                line = raw_line.decode("ascii").strip()
            except UnicodeDecodeError:
                return None
        else:
            line = raw_line.strip()

        if not line.startswith("$") or "*" not in line:
            return None

        body, checksum_hex = line[1:].split("*", 1)
        if not cls.verify_checksum(body, checksum_hex):
            return None

        parts = body.split(",")
        if len(parts) != 4 or parts[0] != cls.PACKET_HEADER:
            return None

        try:
            timestamp_ms = int(parts[1])
            raw_adc = int(parts[2])
            status_flag = int(parts[3])
        except ValueError:
            return None

        if timestamp_ms < 0 or not (cls.ADC_MIN <= raw_adc <= cls.ADC_MAX):
            return None

        angle_deg = cls.adc_to_angle(raw_adc, zero_offset)
        return {
            "timestamp_ms": timestamp_ms,
            "raw_adc": raw_adc,
            "angle_deg": angle_deg,
            "status_flag": status_flag,
        }

    # --------------------
    # Simulation generator
    # --------------------
    def generate_simulated_packet(
            self, timestamp_ms: int, elapsed_s: float
    ) -> str:
        """Generate a realistic damped-pendulum $PEND packet."""
        initial_angle_deg = 45.0
        damping = 0.08 # Slow decay so swings stay visible longer
        freq_hz = 0.75 # Natural oscillation frequency (~1.33s period)
        noise_deg = random.gauss(0.0, 0.25)

        angle_deg = (
            initial_angle_deg
            * math.exp(-damping * elapsed_s)
            * math.cos(2.0 * math.pi * freq_hz * elapsed_s)
            + noise_deg
        )
        # Simulate sensor centered at 2048 so calibration offset tests work naturally
        raw_adc = self.angle_to_adc(angle_deg, zero_offset=2048.0)
        return (self.build_packet(timestamp_ms, raw_adc, status_flag=1))

    # ---------------------------------
    # Queue helper & main process loops
    #---------------------------------
    def _enqueue(self, sample: dict) -> None:
        try:
            self.data_queue.put_nowait(sample)
        except queue.Full:
            # Drop sample rather than stalling the 100hz producer
            pass

    def run(self) -> None:
        """Entry point executed inside the child process."""
        if self.simulate:
            self._run_simulation()
        else:
            self._run_serial()

    def _run_simulation(self) -> None:
        interval_s = 1.0 / self.sample_rate_hz
        sim_elapsed_s = 0.0
        next_tick: Optional[float] = None

        while not self._stop_event.is_set():
            if not self._active_event.is_set():
                next_tick = None
                self._stop_event.wait(timeout=0.02)
                continue

            if not self._reset_sim_event.is_set():
                sim_elapsed_s = 0.0
                self._reset_sim_event.clear()
                next_tick = time.perf_counter()

            if next_tick is None:
                next_tick = time.perf_counter()

            sleep_s = next_tick - time.perf_counter()
            if sleep_s > 0:
                self._stop_event.wait(timeout=sleep_s)
                if self._stop_event.is_set() or not self._active_event.is_set():
                    continue

            timestamp_ms = int(round(sim_elapsed_s * 1000.0))
            packet = self.generate_simulated_packet(timestamp_ms, sim_elapsed_s)
            sample = self.parse_packet(packet, zero_offset=self.get_zero_offset())
            if sample is not None:
                self._enqueue(sample)

            sim_elapsed_s += interval_s
            next_tick += interval_s

            # Avoid rapid catch-up bursting if OS pauses execution
            now = time.perf_counter()
            if now - next_tick > interval_s * 5:
                next_tick = now + interval_s

    def _run_serial(self) -> None:
        import serial # Imported here so simulation works even without serial hardware

        if not self.port:
            print("[SensorWorker] Serial mode requested but no port specified.")
            return

        ser = None
        was_active = False
        try:
            ser = serial.Serial(
                port=self.port, baudrate=self.baudrate, timeout=0.05
            )
            while not self._stop_event.is_set():
                if not self._active_event.is_set():
                    was_active = False
                    self._stop_event.wait(timeout=0.02)
                    continue

                if not was_active:
                    ser.reset_input_buffer()
                    was_active = True

                raw_line = ser.readline()
                if not raw_line:
                    continue

                sample = self.parse_packet(
                    raw_line, zero_offset=self.get_zero_offset()
                )
                if sample is not None:
                    self._enqueue(sample)
        except Exception as exc:
            print(f"[SensorWorker] Serial error on {self.port}: {exc}")
        finally:
            if ser is not None and ser.is_open:
                ser.close()

if __name__ == "__main__":
    # Quick standalone test: verify 100Hz simulation, pause, and clean shutdown
    data_q: multiprocessing.Queue = multiprocessing.Queue()
    worker = SensorWorker(data_queue=data_q, simulate=True)
    worker.start()

    print("Starting simulated 100Hz stream; measuring 1 second after first sample...")
    worker.start_stream(reset_sim=True)

    recieved = []
    startup_deadline = time.perf_counter() + 1.0
    deadline = None
    while deadline is None or time.perf_counter() < deadline:
        now = time.perf_counter()
        wait_until = startup_deadline if deadline is None else deadline
        if now >= wait_until:
            break

        try:
            item = data_q.get(timeout=min(0.05, wait_until - now))
            recieved.append(item)
            if deadline is None:
                deadline = time.perf_counter() + 1.0
            if len(recieved) % 20 == 1:
                print(item)
        except queue.Empty:
            pass

    worker.pause_stream()
    print(f"Paused. Recieved {len(recieved)} samples in ~1.0 s.")

    # Quick parser check (valid vs corrupted checksum)
    good = SensorWorker.build_packet(104520, 2048, 1)
    bad = "$PEND,104520,2048,1*FF\r\n"
    print("Built packet: ", repr(good))
    print("Parsed valid: ", SensorWorker.parse_packet(good))
    print("Parse corrupt: ", SensorWorker.parse_packet(bad))

    worker.stop()
    worker.join(timeout=2.0)
    print("Worker stopped clealy")
