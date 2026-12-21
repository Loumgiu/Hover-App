import io

import run
from app import logsafe


def test_masque_les_secrets_de_l_adresse():
    ligne = 'INFO:     100.64.0.3:5 - "WebSocket /ws/12?token=aB3_-x9Z&session=Qw7e&quality=70&v=2&h264=true" [accepted]'
    assert logsafe.mask(ligne) == 'INFO:     100.64.0.3:5 - "WebSocket /ws/12?token=***&session=***&quality=70&v=2&h264=true" [accepted]'
    assert logsafe.mask("GET /?code=ABCD-1234&c=XYZ HTTP/1.1") == "GET /?code=***&c=*** HTTP/1.1"


def test_masque_les_en_tetes_et_l_adresse_de_demarrage():
    assert "secret123" not in logsafe.mask("x-token: secret123 x-session=secret123 Authorization: Bearer secret123")
    assert "=tok" not in logsafe.mask("  Wi-Fi maison        :  http://192.168.1.20:8000/?token=tok")


def test_les_lignes_normales_ne_changent_pas():
    ligne = 'INFO:     127.0.0.1:1 - "GET /api/windows/66848/thumb HTTP/1.1" 200 OK  [flux] fin : 12 images, pointe à 60 images/s'
    assert logsafe.mask(ligne) == ligne


def test_le_journal_du_fichier_est_assaini(tmp_path):
    sortie = io.StringIO()
    d = run.Dated(sortie)
    d.write('WebSocket /ws/1?token=SECRET&session=SECRET2 [accepted]\nsuite sans secret\n')
    assert "SECRET" not in sortie.getvalue() and "suite sans secret" in sortie.getvalue()


def test_ancien_journal_nettoye(tmp_path):
    f = tmp_path / "hover.log"
    f.write_text('WebSocket /ws/1?token=SECRET&x=1\n', encoding="utf-8")
    logsafe.mask_file(str(f))
    assert f.read_text(encoding="utf-8") == "WebSocket /ws/1?token=***&x=1\n"
