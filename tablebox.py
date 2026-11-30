# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: a table to correct on screen, in rows of boxes (layouts.py says what a table is)."""
import tkinter as tk
from tkinter import ttk

import layouts

WIDEST, NARROWEST = 26, 6       # a column's width in letters; longer words scroll in their box


class TableBox(tk.Frame):
    """table: a layouts table. look: the colours (bg, card, ink, muted, line, yellow, tint). changed():
    called after each change. Enter and the arrows move up and down, Tab moves across. only_boxes: a
    table in a typeset page, without a title or other words of its own (docbox.py). added: rows (their
    boxes with tabs between) a check added, shown in green."""

    def __init__(self, parent, table, look, font, px, changed=lambda: None, only_boxes=False, added=()):
        super().__init__(parent, bg=look["bg"])
        self.look, self.font, self.px, self.changed = look, font, px, changed
        table = table or {"title": "", "heads": False, "rows": [], "notes": ""}
        self.at = (0, 0)            # the box last clicked in: rows and columns are added by it
        self.cells, self.added = [], set(added)
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)
        top = tk.Frame(self, bg=look["bg"])
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, px(5)))
        tk.Label(top, text="Title", bg=look["bg"], fg=look["muted"], font=(font, 9)).pack(side="left")
        self.heads = tk.BooleanVar(self, value=table["heads"])
        tk.Checkbutton(top, text="The first row is headings", variable=self.heads, command=self._heads_clicked,
                       bg=look["bg"], fg=look["ink"], activebackground=look["bg"], activeforeground=look["ink"],
                       selectcolor=look["card"], font=(font, 9), bd=0, highlightthickness=0).pack(
                           side="right", padx=(px(10), 0))
        self.title = self._entry(top, table["title"])
        self.title.pack(side="left", fill="x", expand=True, padx=(px(8), 0), ipady=px(2))

        hold = tk.Frame(self, bg=look["line"], padx=1, pady=1)
        hold.grid(row=1, column=0, columnspan=2, sticky="nsew")
        hold.rowconfigure(0, weight=1)
        hold.columnconfigure(0, weight=1)
        cv = self.canvas = tk.Canvas(hold, bg=look["card"], highlightthickness=0, width=10, height=10)
        cv.grid(row=0, column=0, sticky="nsew")
        down = ttk.Scrollbar(hold, orient="vertical", command=cv.yview)
        down.grid(row=0, column=1, sticky="ns")
        # thin and in the window's colours, and only there when the table is wider than the window
        style, name = ttk.Style(self), "Table.Horizontal.TScrollbar"
        style.layout(name, [("Horizontal.Scrollbar.trough", {"sticky": "we", "children": [
            ("Horizontal.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        style.configure(name, background=look["line"], troughcolor=look["card"], bordercolor=look["card"],
                        lightcolor=look["line"], darkcolor=look["line"], gripcount=0, arrowsize=px(10))
        style.map(name, background=[("active", look["muted"])])
        self.across = ttk.Scrollbar(hold, orient="horizontal", command=cv.xview, style=name)
        cv.configure(yscrollcommand=down.set, xscrollcommand=self._across)
        self.grid_f = tk.Frame(cv, bg=look["line"])
        cv.create_window((0, 0), window=self.grid_f, anchor="nw")
        self.grid_f.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<MouseWheel>", self._wheel)

        low = tk.Frame(self, bg=look["bg"])
        low.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(px(5), 0))
        tk.Label(low, text="Other words\non the page", bg=look["bg"], fg=look["muted"], font=(font, 9),
                 justify="left").pack(side="left")
        self.notes = tk.Text(low, height=2, width=10, wrap="word", undo=True, bg=look["card"], fg=look["ink"],
                             insertbackground=look["ink"], relief="flat", bd=0, highlightthickness=1,
                             highlightbackground=look["line"], highlightcolor=look["muted"], font=(font, 10),
                             padx=px(6), pady=px(3))
        self.notes.insert("1.0", table["notes"])
        self.notes.edit_reset()
        self.notes.pack(side="left", fill="x", expand=True, padx=(px(8), 0))
        self.notes.bind("<KeyRelease>", lambda e: self._typed())
        if only_boxes:
            low.grid_remove()
            self.title.pack_forget()
            for w in top.pack_slaves():
                if isinstance(w, tk.Label):
                    w.pack_forget()
        self._build([list(r) for r in table["rows"]] or [["", ""], ["", ""]])

    def _across(self, first, last):
        self.across.set(first, last)
        if float(first) <= 0.0 and float(last) >= 1.0:
            self.across.grid_remove()
        else:
            self.across.grid(row=1, column=0, sticky="ew")

    # ---------- the boxes ----------
    def _entry(self, parent, text, bold=False):
        k = self.look
        e = tk.Entry(parent, bg=k["card"], fg=k["ink"], insertbackground=k["ink"], relief="flat", bd=0,
                     highlightthickness=1, highlightbackground=k["line"], highlightcolor=k["muted"],
                     font=(self.font, 10, "bold") if bold else (self.font, 10))
        e.insert(0, text)
        e.bind("<KeyRelease>", lambda ev: self._typed())
        return e

    def _build(self, rows, focus=None):
        for w in self.grid_f.winfo_children():
            w.destroy()
        self.cells = []
        for c in range(len(rows[0])):
            wide = max(len(r[c]) for r in rows)
            self.grid_f.columnconfigure(c, minsize=0)
            for r, row in enumerate(rows):
                if c == 0:
                    self.cells.append([])
                e = self._entry(self.grid_f, row[c])
                e.config(width=max(NARROWEST, min(WIDEST, wide + 2)))
                e.grid(row=r, column=c, sticky="nsew", ipady=self.px(3))
                e.bind("<FocusIn>", lambda ev, r=r, c=c: self._focused(r, c))
                e.bind("<MouseWheel>", self._wheel)
                for key, by in (("<Return>", 1), ("<Down>", 1), ("<Up>", -1)):
                    e.bind(key, lambda ev, r=r, c=c, by=by: self._go(r + by, c))
                self.cells[r].append(e)
        # Tab goes across a row, whatever order the boxes were made in
        for row in self.cells:
            for e in row:
                e.lift()
        self._paint()
        if focus:
            self.after_idle(lambda: self._go(*focus))

    def _wheel(self, e):
        if self.grid_f.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")
        return "break"

    def _focused(self, r, c):
        """Remember the box, and bring it into view when it's outside the part that shows."""
        self.at = (r, c)
        if r >= len(self.cells) or c >= len(self.cells[r]):
            return
        e, cv, f = self.cells[r][c], self.canvas, self.grid_f
        f.update_idletasks()
        for start, size, whole, first, seen, move in (
                (e.winfo_y(), e.winfo_height(), f.winfo_height(), cv.canvasy(0), cv.winfo_height(), cv.yview_moveto),
                (e.winfo_x(), e.winfo_width(), f.winfo_width(), cv.canvasx(0), cv.winfo_width(), cv.xview_moveto)):
            if start < first:
                move(start / max(1, whole))
            elif start + size > first + seen:
                move(max(0, start + size - seen) / max(1, whole))

    def _go(self, r, c):
        if 0 <= r < len(self.cells) and 0 <= c < len(self.cells[r]):
            e = self.cells[r][c]
            e.focus_set()
            e.icursor("end")
        return "break"

    def _heads_clicked(self):
        self._paint()
        self.changed()

    def _typed(self):
        self._paint()
        self.changed()

    def _paint(self):
        """Yellow boxes have [?] in them; headings are bold on a tint."""
        k = self.look
        for r, row in enumerate(self.cells):
            head = r == 0 and self.heads.get()
            new = bool(self.added) and "\t".join(e.get() for e in row) in self.added
            for e in row:
                want = (k["yellow"] if "[?]" in e.get() else k["added"] if new else k["tint"] if head else k["card"], head)
                if getattr(e, "painted", None) != want:
                    e.painted = want
                    e.config(bg=want[0], font=(self.font, 10, "bold") if head else (self.font, 10))
        self.title.config(bg=k["yellow"] if "[?]" in self.title.get() else k["card"])

    # ---------- rows and columns ----------
    def rows(self):
        return [[e.get() for e in row] for row in self.cells]

    def _where(self):
        return min(self.at[0], len(self.cells) - 1), min(self.at[1], len(self.cells[0]) - 1)

    def add_row(self):
        """A new row under the box last clicked in."""
        rows, (r, c) = self.rows(), self._where()
        if len(rows) < layouts.MOST_ROWS:
            rows.insert(r + 1, [""] * len(rows[0]))
            self._build(rows, (r + 1, c))
            self.changed()

    def add_column(self):
        """A new column to the right of the box last clicked in."""
        rows, (r, c) = self.rows(), self._where()
        if len(rows[0]) < layouts.MOST_COLS:
            for row in rows:
                row.insert(c + 1, "")
            self._build(rows, (r, c + 1))
            self.changed()

    def words_in(self, what):
        """The words in this "row" or "column" (the window asks before taking them out)."""
        r, c = self._where()
        got = self.rows()[r] if what == "row" else [row[c] for row in self.rows()]
        return " ".join(x.strip() for x in got if x.strip())

    def remove(self, what):
        """Take out the row or column of the box last clicked in. One of each always stays."""
        rows, (r, c) = self.rows(), self._where()
        if what == "row" and len(rows) > 1:
            del rows[r]
            if r == 0:
                self.heads.set(False)       # the headings went with it
        elif what == "column" and len(rows[0]) > 1:
            for row in rows:
                del row[c]
        else:
            return
        self._build(rows, (min(r, len(rows) - 1), min(c, len(rows[0]) - 1)))
        self.changed()

    def get(self):
        """The table as it is now."""
        return layouts.clean_table({"title": self.title.get(), "heads": self.heads.get(), "rows": self.rows(),
                                    "notes": self.notes.get("1.0", "end-1c")})
