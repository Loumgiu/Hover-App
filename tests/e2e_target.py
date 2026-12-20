"""Fenêtre cible de test (Tk) : écrit son contenu dans un fichier à Ctrl+S et journalise les clics/molette."""
import sys
import tkinter as tk

out = sys.argv[1]
root = tk.Tk()
root.title("RD Test Cible")
root.geometry("700x400+150+150")
txt = tk.Text(root, font=("Segoe UI", 14), undo=True)
txt.pack(fill="both", expand=True)
log = []


def save(_=None):
    with open(out, "w", encoding="utf-8") as f:
        f.write(txt.get("1.0", "end-1c") + "\n--LOG--\n" + "\n".join(log))
    return "break"


txt.bind("<Control-s>", save)
txt.bind("<Button-1>", lambda e: log.append(f"click_gauche {e.x},{e.y}"))
txt.bind("<Button-3>", lambda e: log.append("click_droit"))
txt.bind("<MouseWheel>", lambda e: log.append(f"molette {e.delta}"))
root.after(100, lambda: txt.focus_force())
root.mainloop()
