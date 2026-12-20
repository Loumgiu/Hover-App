"""Fenêtre Tk animée en continu (pour mesurer le débit d'images). Usage : python tests/anim_target.py"""
import random
import tkinter as tk

root = tk.Tk()
root.title("RD Anim Cible")
root.geometry("1500x850+60+60")
cv = tk.Canvas(root, bg="black", highlightthickness=0)
cv.pack(fill="both", expand=True)
shapes = []
for _ in range(60):
    x, y = random.randint(0, 1400), random.randint(0, 750)
    s = random.randint(40, 200)
    shapes.append([cv.create_rectangle(x, y, x + s, y + s, fill="#%06x" % random.randint(0, 0xFFFFFF), outline=""),
                   random.choice([-9, -6, 6, 9]), random.choice([-9, -6, 6, 9])])


def tick():
    for sid, dx, dy in shapes:
        cv.move(sid, dx, dy)
        x1, y1, x2, y2 = cv.coords(sid)
        if x1 < 0 or x2 > cv.winfo_width():
            [sh for sh in shapes if sh[0] == sid][0][1] = -dx
        if y1 < 0 or y2 > cv.winfo_height():
            [sh for sh in shapes if sh[0] == sid][0][2] = -dy
    root.after(4, tick)


tick()
root.mainloop()
