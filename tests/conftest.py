import pytest


@pytest.fixture(scope='session')
def racine_tk():
    """Une seule racine tkinter, cachée, pour toute la séance : en créer et détruire plusieurs dans le même processus fait échouer tkinter au hasard."""
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()

from app import pin
from app.main import app


@pytest.fixture(autouse=True)
def pin_isole(tmp_path):
    """Chaque test part sans PIN configuré, quel que soit le .pin réel du poste."""
    old = app.state.pin
    app.state.pin = pin.PinGate(tmp_path / "pin.json")
    yield app.state.pin
    app.state.pin = old


@pytest.fixture(autouse=True)
def telephones_isoles(tmp_path):
    """Les tests n'utilisent jamais les vrais téléphones associés, ni le réglage de l'ancien accès par lien."""
    from app import devices
    from app.main import app
    avant, app.state.devices = app.state.devices, devices.Devices(tmp_path / "devices.json")
    yield app.state.devices
    app.state.devices = avant
