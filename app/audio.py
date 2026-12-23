"""Son du PC envoyé au téléphone (capture « loopback » WASAPI : ce que le PC joue sur ses haut-parleurs).
Tant qu'un téléphone écoute, le son du PC est COUPÉ (sinon il sortirait deux fois) ; la capture continue de fonctionner son coupé.
L'état d'origine est gardé dans un fichier : si le serveur s'arrête brutalement, le son du PC est remis au prochain démarrage."""
import asyncio
import json
import logging
import struct
import threading
from pathlib import Path

STATE_FILE = Path(__file__).resolve().parent.parent / ".audio_mute.json"
CHUNK_SECONDS = 0.01   # morceaux de 10 ms : le son part presque aussitôt joué (2048 échantillons ajoutaient 46 ms)
OPUS_RATE = 128_000    # bit/s : ~12 fois moins que le son brut
log = logging.getLogger("uvicorn.error")


class Opus:
    """Compresse le son capturé en Opus « faible délai », par paquets de 10 ms (48 kHz, stéréo)."""

    def __init__(self, rate: int, channels: int):
        import av
        self.av, self.rate, self.channels = av, rate, channels
        self.layout = {1: "mono", 2: "stereo", 4: "quad", 6: "5.1", 8: "7.1"}[channels]
        self.resampler = av.AudioResampler(format="s16", layout="stereo", rate=48_000, frame_size=480)
        self.ctx = av.CodecContext.create("libopus", "w")
        self.ctx.sample_rate, self.ctx.layout, self.ctx.format, self.ctx.bit_rate = 48_000, "stereo", "s16", OPUS_RATE
        self.ctx.options = {"application": "lowdelay", "frame_duration": "10"}
        self.ctx.open()
        self.pts = 0

    def encode(self, pcm: bytes) -> list[bytes]:
        n = len(pcm) // (2 * self.channels)
        if not n:
            return []
        f = self.av.AudioFrame(format="s16", layout=self.layout, samples=n)
        f.planes[0].update(pcm[:n * 2 * self.channels].ljust(f.planes[0].buffer_size, b"\0"))
        f.sample_rate, f.pts = self.rate, None
        out = []
        for g in self.resampler.resample(f):
            g.pts, self.pts = self.pts, self.pts + g.samples
            out += [bytes(p) for p in self.ctx.encode(g)]
        return out


class Numbered:
    """Paquets de son pour l'UDP : numéro, longueur, paquet, puis le paquet précédent en double. Une perte isolée ne s'entend donc pas."""

    def __init__(self):
        self.n, self.before = 0, b""

    def pack(self, data: bytes, twin: bool = True) -> bytes:
        """twin=False : sans le double (réseau déjà chargé)."""
        self.n, before, self.before = self.n + 1, self.before, data
        return struct.pack(">IH", self.n, len(data)) + data + (before if twin else b"")


def _volume():
    import comtypes
    try:
        comtypes.CoInitialize()   # COM doit être initialisé dans CHAQUE thread qui s'en sert (sinon « CoInitialize n'a pas été appelé »)
    except OSError:
        pass                      # déjà initialisé dans un autre mode : c'est bon
    from pycaw.pycaw import AudioUtilities
    return AudioUtilities.GetSpeakers().EndpointVolume


def mute_pc() -> None:
    """Coupe le son du PC (sauf s'il l'était déjà : rien à remettre ensuite)."""
    vol = _volume()
    if vol.GetMute():
        return
    STATE_FILE.write_text(json.dumps({"unmute": True}), encoding="utf-8")   # AVANT de couper
    vol.SetMute(1, None)


def restore_pc() -> None:
    """Remet le son du PC s'il a été coupé par nous."""
    if not STATE_FILE.exists():
        return
    try:
        _volume().SetMute(0, None)
    except Exception:
        return   # on garde le fichier : le prochain démarrage réessaiera
    STATE_FILE.unlink(missing_ok=True)


class Bus:
    """Une seule capture partagée par tous les téléphones qui écoutent ; démarrée au premier, arrêtée au dernier."""

    def __init__(self):
        self._lock = threading.Lock()
        self._subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []
        self._pa = None
        self._stream = None
        self.format: dict | None = None
        self._opus: Opus | None = None
        self._opus_subs: set[int] = set()   # files d'attente des téléphones qui savent lire l'Opus

    def _on_data(self, data, frame_count, time_info, status):
        import pyaudiowpatch as pa
        subs, packets = list(self._subs), []
        if self._opus is not None and self._opus_subs:
            try:
                packets = self._opus.encode(data)
            except Exception:
                log.exception("[son] compression interrompue")   # une exception ici arrêterait la capture
        for loop, q in subs:
            try:
                for d in packets if id(q) in self._opus_subs else (data,):
                    loop.call_soon_threadsafe(self._push, q, d)
            except RuntimeError:
                pass      # serveur en train de s'arrêter
        return (None, pa.paContinue)

    @staticmethod
    def _push(q: asyncio.Queue, data: bytes) -> None:
        if q.full():
            try:
                q.get_nowait()   # téléphone trop lent : on jette le plus ancien plutôt que d'accumuler du retard
            except asyncio.QueueEmpty:
                pass
        q.put_nowait(data)

    def _start(self) -> None:
        import pyaudiowpatch as pa
        self._pa = pa.PyAudio()
        try:
            dev = self._pa.get_default_wasapi_loopback()
            rate, channels = int(dev["defaultSampleRate"]), int(dev["maxInputChannels"])
            self._stream = self._pa.open(format=pa.paInt16, channels=channels, rate=rate, input=True,
                                         input_device_index=dev["index"], frames_per_buffer=max(64, round(rate * CHUNK_SECONDS)),
                                         stream_callback=self._on_data)
        except Exception:
            self._pa.terminate()
            self._pa = None
            raise
        self.format = {"type": "format", "rate": rate, "channels": channels}

    def _stop(self) -> None:
        try:
            if self._stream:
                self._stream.stop_stream()
                self._stream.close()
        finally:
            self._stream = None
            if self._pa:
                self._pa.terminate()
            self._pa = self._opus = None
            self.format = None

    def subscribe(self, loop: asyncio.AbstractEventLoop, q: asyncio.Queue, opus: bool = False) -> dict:
        with self._lock:
            if not self._subs:
                self._start()
                try:
                    mute_pc()
                except Exception:
                    pass   # volume inaccessible : le son sortira aussi sur le PC, mais le téléphone l'entend
            fmt = self.format
            if opus:
                try:
                    if self._opus is None:
                        self._opus = Opus(fmt["rate"], fmt["channels"])
                    self._opus_subs.add(id(q))
                    fmt = {**fmt, "rate": 48_000, "channels": 2, "codec": "opus"}
                except Exception as e:
                    log.info("[son] Opus indisponible, son brut (%s)", e)
            self._subs.append((loop, q))
            return {**fmt, "chunk": round(CHUNK_SECONDS * 1000)}

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs = [s for s in self._subs if s[1] is not q]
            self._opus_subs.discard(id(q))
            if not self._subs:
                self._stop()
                restore_pc()

    def shutdown(self) -> None:
        with self._lock:
            self._subs.clear()
            if self._stream or self._pa:
                self._stop()
            restore_pc()


BUS = Bus()
