"""Demand-driven host load sampling for the opt-in desktop worker only."""
import ctypes as c
from functools import lru_cache
from pathlib import Path
import sys
import threading
import time


@lru_cache(maxsize=1)
def _mach_host():
    # Hold one Mach send right for the process, not one for every sample.
    lib = c.CDLL(None)
    lib.mach_host_self.restype = c.c_uint32
    return lib, lib.mach_host_self()


def _darwin():
    lib, host = _mach_host()
    ticks = (c.c_uint32 * 4)()
    count = c.c_uint32(len(ticks))
    if lib.host_statistics(host, 3, ticks, c.byref(count)) or count.value != len(ticks):
        raise OSError("host CPU counters unavailable")
    level = c.c_int()
    size = c.c_size_t(c.sizeof(level))
    found = lib.sysctlbyname(b"kern.memorystatus_vm_pressure_level", c.byref(level),
                             c.byref(size), None, c.c_size_t(0)) == 0
    # HOST_CPU_LOAD_INFO order: user, system, idle, nice. Normal memory pressure is 1.
    return sum(ticks), ticks[2], found and level.value > 1


class _MemoryStatus(c.Structure):
    _fields_ = [("size", c.c_uint32), ("load", c.c_uint32), ("counters", c.c_uint64 * 7)]


def _windows():
    kernel = c.windll.kernel32
    idle, system, user = c.c_uint64(), c.c_uint64(), c.c_uint64()
    if not kernel.GetSystemTimes(c.byref(idle), c.byref(system), c.byref(user)):
        raise OSError("system CPU counters unavailable")
    memory = _MemoryStatus(c.sizeof(_MemoryStatus))
    pressure = bool(kernel.GlobalMemoryStatusEx(c.byref(memory))) and memory.load >= 90
    # Kernel time already includes idle time.
    return system.value + user.value, idle.value, pressure


def _linux():
    with Path("/proc/stat").open() as source:
        # Exclude guest counters already charged to user/nice. Treat I/O wait as busy.
        fields = source.readline().split()
    if len(fields) < 5 or fields[0] != "cpu":
        raise ValueError("bad CPU counters")
    ticks = list(map(int, fields[1:9]))
    memory = {}
    with Path("/proc/meminfo").open() as source:
        for line in source:
            if line.startswith(("MemTotal:", "MemAvailable:")):
                name, value, *_ = line.split()
                memory[name] = int(value)
    pressure = memory.get("MemAvailable:", 1) * 10 <= memory.get("MemTotal:", 0)
    return sum(ticks), ticks[3], pressure


def counters():
    if sys.platform == "darwin":
        return _darwin()
    if sys.platform == "win32":
        return _windows()
    if sys.platform.startswith("linux"):
        return _linux()
    raise OSError("load counters unavailable")


class Stopped(Exception):
    pass


class Capacity:
    """The UI samples only while work is due. Workers sleep at safe boundaries."""
    def __init__(self, read=counters, clock=time.monotonic):
        self.read, self.clock = read, clock
        self.ready = threading.Event()
        self.stopped = False
        self.turbo = False
        self.delay = 500
        self.auto_effort = 1
        self.reason = ""
        self.previous = None
        self.busy = False
        self.quiet_since = None

    def checkpoint(self):
        self.ready.wait()
        if self.stopped:
            raise Stopped()

    def hold(self):
        self.ready.clear()
        self.previous = self.quiet_since = None
        self.reason = ""

    def stop(self):
        self.stopped = True
        self.ready.set()  # Release sleepers, which exit before touching the next block.

    def sample(self):
        """Called on the UI thread. Return milliseconds until the next measurement."""
        now = self.clock()
        try:
            total, idle, pressure = self.read()
        except (OSError, ValueError, AttributeError, IndexError):
            self.hold()
            self.reason = "Автопауза  ·  Нет данных о нагрузке"
            return 10_000
        previous = self.previous
        self.previous = total, idle, now
        if pressure:
            self.busy = True
        elif (previous is None or not 0 < now - previous[2] <= 10 or total <= previous[0]
              or not 0 <= idle - previous[1] <= total - previous[0]):
            # A first sample, a clock discontinuity or a wake from sleep needs a fresh baseline.
            self.ready.clear()
            self.quiet_since = None
            self.reason = "Оцениваем нагрузку…"
            return 500
        else:
            usage = 1 - (idle - previous[1]) / (total - previous[0])
            if usage >= (0.90 if self.turbo else 0.70):
                self.busy = True
            if self.busy and usage < (0.70 if self.turbo else 0.50):
                if self.quiet_since is None:
                    self.quiet_since = now
                elif now - self.quiet_since >= 5:
                    self.busy = False
            else:
                self.quiet_since = None
            if not self.busy:
                self.reason = ""
                self.auto_effort = 20 if usage<0.30 else 10 if usage<0.50 else 2 if usage<0.70 else 1
                self.delay = (10 if self.turbo and usage < 0.50 else 80 if usage < 0.30 else 250 if usage < 0.50 else 750)
                self.ready.set()
                return 500
        self.ready.clear()
        if pressure:
            self.quiet_since = None
        self.reason = "Автопауза  ·  Компьютер занят"
        return 2500
