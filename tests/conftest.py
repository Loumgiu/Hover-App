import pytest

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
