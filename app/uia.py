"""Détection d'un champ de saisie actif dans une fenêtre du PC (UI Automation de Windows).
Sert à ouvrir le clavier du téléphone automatiquement. Tous les appels passent par UN thread dédié (COM l'exige)."""
import threading
from concurrent.futures import ThreadPoolExecutor

_UIA_EDIT, _UIA_DOCUMENT, _UIA_COMBO = 50004, 50030, 50003
_PROP_CONTROL_TYPE, _PROP_KEYBOARD_FOCUSABLE = 30003, 30009
_PATTERN_VALUE = 10002
_local = threading.local()
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="uia")
_broken = False   # comtypes absent ou UI Automation indisponible : la page garde le bouton Clavier manuel


def _client():
    if not hasattr(_local, "uia"):
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as mod
        _local.mod = mod
        _local.uia = comtypes.client.CreateObject(mod.CUIAutomation, interface=mod.IUIAutomation)
    return _local.uia, _local.mod


def _is_editable(el, mod) -> bool:
    ctype = el.GetCurrentPropertyValue(_PROP_CONTROL_TYPE)
    if ctype not in (_UIA_EDIT, _UIA_DOCUMENT, _UIA_COMBO):
        return False
    if not el.GetCurrentPropertyValue(_PROP_KEYBOARD_FOCUSABLE):
        return False
    try:   # un champ en lecture seule (page, document affiché) n'a pas besoin du clavier
        pattern = el.GetCurrentPattern(_PATTERN_VALUE).QueryInterface(mod.IUIAutomationValuePattern)
        if pattern.CurrentIsReadOnly:
            return False
    except Exception:
        pass   # pas de motif « valeur » : zone de texte riche, on la considère modifiable
    return True


def _focused_editable() -> bool:
    uia, mod = _client()
    return _is_editable(uia.GetFocusedElement(), mod)


def focused_editable() -> bool:
    """True si l'élément qui a le focus clavier est un champ de saisie modifiable."""
    global _broken
    if _broken:
        return False
    try:
        return _pool.submit(_focused_editable).result(timeout=2)
    except ImportError:
        _broken = True
        return False
    except Exception:
        return False
