"""Son du PC envoyé au téléphone (capture « loopback » WASAPI : ce que le PC joue sur ses haut-parleurs).
Tant qu'un téléphone écoute, le son du PC est COUPÉ (sinon il sortirait deux fois) ; la capture continue de fonctionner son coupé.
L'état d'origine est gardé dans un fichier : si le serveur s'arrête brutalement, le son du PC est remis au prochain démarrage."""
import asyncio
import json
import threading
from pathlib import Path

STATE_FILE = Path(__file__).resolve().parent.parent / ".audio_mute.json"
CHUNK_FRAMES = 2048   # ~46 ms à 44,1 kHz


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

    def _on_data(self, data, frame_count, time_info, status):
        import pyaudiowpatch as pa
        for loop, q in list(self._subs):
            loop.call_soon_threadsafe(self._push, q, data)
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
                                         input_device_index=dev["index"], frames_per_buffer=CHUNK_FRAMES,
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
            self._pa = None
            self.format = None

    def subscribe(self, loop: asyncio.AbstractEventLoop, q: asyncio.Queue) -> dict:
        with self._lock:
            if not self._subs:
                self._start()
                try:
                    mute_pc()
                except Exception:
                    pass   # volume inaccessible : le son sortira aussi sur le PC, mais le téléphone l'entend
            self._subs.append((loop, q))
            return self.format

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs = [s for s in self._subs if s[1] is not q]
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
