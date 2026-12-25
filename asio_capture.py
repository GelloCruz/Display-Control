"""Inputs of ASIO drivers, for mixers whose Windows recording device has fewer channels than the hardware.

PortAudio and ASIO drivers must be used from one thread, so every call to them goes through that thread.
An ASIO input is listed as "ASIO: <driver>". It is never added by itself: the user picks it with Add Input."""
import os
import queue
import threading

PREFIX = "ASIO: "
RATE, BLOCK = 48000, 1024       # BLOCK must equal camera_live.CHUNK, or the mix has gaps
ENABLED = os.name == "nt"

rescan_wanted = False           # set by the Refresh devices button
_jobs = queue.Queue()
_lock = threading.Lock()
_thread, _names, _open, _error = None, None, 0, ""


def _worker():
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.ole32.CoInitialize(None)
        os.environ["SD_ENABLE_ASIO"] = "1"          # must be set before the first import
        import sounddevice as sd
        failed = None
    except Exception as e:
        sd, failed = None, e
    while True:
        job, result, done = _jobs.get()
        try:
            if failed:
                raise failed
            result.append((True, job(sd)))
        except Exception as e:
            result.append((False, e))
        done.set()


def _call(job):
    global _thread
    with _lock:
        if _thread is None:
            _thread = threading.Thread(target=_worker, name="ASIO", daemon=True)
            _thread.start()
    result, done = [], threading.Event()
    _jobs.put((job, result, done))
    if not done.wait(15):
        raise RuntimeError("The ASIO driver did not answer")
    ok, value = result[0]
    if not ok:
        raise value
    return value


def _inputs(sd):
    """{listed name: device number} of every ASIO driver that has inputs."""
    apis = sd.query_hostapis()
    return {PREFIX + d["name"]: i for i, d in enumerate(sd.query_devices())
            if "ASIO" in apis[d["hostapi"]]["name"] and d["max_input_channels"] > 0}


def names():
    """Listed ASIO inputs. Read once, and again after Refresh devices when no ASIO stream is open."""
    global _names, _error, rescan_wanted
    if not ENABLED:
        return []

    def scan(sd):
        if _names is not None and not _open:
            sd._terminate()                         # PortAudio only sees new devices after a restart
            sd._initialize()
        return list(_inputs(sd))

    if _names is None or (rescan_wanted and not _open):
        try:
            _names, _error = _call(scan), ""
        except Exception as e:
            _names, _error = [], str(e)
        rescan_wanted = False
    return list(_names)


def capture(name, alive, take):
    """Records every input of one driver and passes blocks to take() until alive() is false."""
    blocks = queue.Queue(maxsize=16)

    def arrived(data, frames, time_info, status):
        try:
            blocks.put_nowait(data.copy())
        except queue.Full:
            pass                                    # drop rather than fall further behind

    def start(sd):
        global _open
        if not _open:                               # a replugged driver is only seen after a restart
            sd._terminate()
            sd._initialize()
        index = _inputs(sd).get(name)
        if index is None:
            raise RuntimeError("ASIO driver not found. Check the cable, then press Refresh devices.")
        stream = sd.InputStream(device=index, channels=sd.query_devices()[index]["max_input_channels"],
                                samplerate=RATE, blocksize=BLOCK, dtype="float32", callback=arrived)
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
        _open += 1
        return stream

    stream = _call(start)

    def stop(sd):
        global _open
        _open -= 1
        stream.close()

    try:
        silent = 0
        while alive():
            try:
                take(blocks.get(timeout=0.5))
                silent = 0
            except queue.Empty:
                silent += 1
                if silent >= 4:
                    raise RuntimeError("The ASIO driver stopped sending audio")
    finally:
        _call(stop)
