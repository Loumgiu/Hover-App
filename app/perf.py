"""Mesures du PC pour l'onglet Performances du téléphone (processeur, mémoire, carte graphique, disques, réseau).
Les débits se calculent par différence avec la lecture précédente : la toute première lecture affiche donc zéro."""
import ctypes
import os
import threading
import time

import psutil

_lock = threading.Lock()
_last: tuple[float, dict, dict] | None = None   # (instant, compteurs disque, compteurs réseau)
_nvml = None                                     # bibliothèque NVIDIA : None = pas encore essayé, False = indisponible


class _Utilization(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class _Memory(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


def _gpu() -> dict | None:
    """Carte NVIDIA via la bibliothèque du pilote ; None pour les autres marques."""
    global _nvml
    if _nvml is None:
        try:
            lib = ctypes.WinDLL(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvml.dll"))
            _nvml = lib if lib.nvmlInit_v2() == 0 else False
        except OSError:
            _nvml = False
    if not _nvml:
        return None
    handle = ctypes.c_void_p()
    if _nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)) != 0:
        return None
    name, use, mem = ctypes.create_string_buffer(96), _Utilization(), _Memory()
    temp, enc, period = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
    _nvml.nvmlDeviceGetName(handle, name, 96)
    out = {"name": name.value.decode(errors="replace")}
    if _nvml.nvmlDeviceGetUtilizationRates(handle, ctypes.byref(use)) == 0:
        out["percent"] = use.gpu
    if _nvml.nvmlDeviceGetMemoryInfo(handle, ctypes.byref(mem)) == 0:
        out["mem_used"], out["mem_total"] = mem.used, mem.total
    if _nvml.nvmlDeviceGetTemperature(handle, 0, ctypes.byref(temp)) == 0:
        out["temp"] = temp.value
    if _nvml.nvmlDeviceGetEncoderUtilization(handle, ctypes.byref(enc), ctypes.byref(period)) == 0:
        out["encoder"] = enc.value
    return out


def _disks() -> list[dict]:
    found = []
    for part in psutil.disk_partitions():
        if "cdrom" in part.opts or not part.fstype:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        found.append({"name": part.device.rstrip("\\"), "used": usage.used, "total": usage.total})
    return found


def read() -> dict:
    global _last
    with _lock:
        now = time.perf_counter()
        io = psutil.disk_io_counters()
        disk_now = {"read": io.read_bytes, "write": io.write_bytes} if io else {}
        net_now = {name: (c.bytes_recv, c.bytes_sent) for name, c in psutil.net_io_counters(pernic=True).items()}
        previous, _last = _last, (now, disk_now, net_now)
        cpu = psutil.cpu_percent(interval=None)
    dt = now - previous[0] if previous and now - previous[0] < 10 else 0

    def rate(cur, old):
        return max(0.0, (cur - old) / dt) if dt else 0.0

    nets = []
    for name, st in psutil.net_if_stats().items():
        if not st.isup or "loopback" in name.lower() or name not in net_now:
            continue
        old = previous[2].get(name) if previous else None
        down, up = (rate(net_now[name][0], old[0]), rate(net_now[name][1], old[1])) if old else (0.0, 0.0)
        nets.append({"name": name, "down": round(down * 8), "up": round(up * 8), "link": st.speed if 0 < st.speed != 4294 else None})   # bit/s ; vitesse du lien en Mbit/s (4294 : valeur bidon des cartes virtuelles)
    memory, freq = psutil.virtual_memory(), psutil.cpu_freq()
    return {
        "cpu": {"percent": cpu, "cores": psutil.cpu_count(logical=False), "threads": psutil.cpu_count(), "ghz": round(freq.current / 1000, 2) if freq else None},
        "ram": {"used": memory.total - memory.available, "total": memory.total},
        "gpu": _gpu(),
        "disks": _disks(),
        "disk_io": {k: round(rate(v, previous[1].get(k, v))) if previous else 0 for k, v in disk_now.items()},   # octets par seconde
        "net": nets,
        "uptime": round(time.time() - psutil.boot_time()),
    }
