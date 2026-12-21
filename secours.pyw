"""Secours : remet l'écran à l'horizontale et les fenêtres à leur taille d'origine, même si Hover est figé ou fermé.
Lancé depuis le menu Démarrer (« Hover : tout remettre comme avant »)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.chdir(os.path.dirname(os.path.abspath(__file__)))

from app import display, winapi

display.restore()
winapi.restore_saved_windows()
