"""Catégorie d'une fenêtre d'après le nom de son programme (modifiable ici)."""

ORDER = ["Navigateurs", "Dev", "Réseaux", "Fichiers", "Outils"]

_BY_CATEGORY = {
    "Navigateurs": ["chrome", "msedge", "firefox", "opera", "opera_gx", "brave", "vivaldi", "iexplore", "arc"],
    "Dev": ["code", "cursor", "devenv", "pycharm64", "idea64", "rider64", "studio64", "windowsterminal",
            "powershell", "pwsh", "cmd", "python", "pythonw", "node", "mintty", "gitkraken", "sublime_text",
            "notepad++", "wt"],
    "Réseaux": ["discord", "slack", "teams", "ms-teams", "whatsapp", "telegram", "signal", "outlook", "olk",
                "thunderbird", "zoom", "skype"],
    "Fichiers": ["explorer", "totalcmd", "totalcmd64", "files", "7zfm"],
}
_LOOKUP = {proc: cat for cat, procs in _BY_CATEGORY.items() for proc in procs}


def categorize(process: str) -> str:
    return _LOOKUP.get((process or "").lower(), "Outils")
