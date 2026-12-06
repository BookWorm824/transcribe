# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: a typeset page to read and correct on screen (documents.py says what its lines are).

It looks like the finished page, and typing works as anywhere. Each line's style is a tag on the whole
line; bold and italic are tags on the words. A table shows as lined-up rows, and "Edit table" opens it
in boxes (tablebox.py)."""
import os
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

import documents
import pagefonts
import tablebox

DOT = "•  "
# size, bold, italic, colour, and other looks for each style; the sizes are for a page with the whole
# width, at pagefonts.DRAWN_AT
LOOK = {"title": (22, True, False, "ink", {"justify": "center", "spacing3": 8}),
        "h1": (16, True, False, "accent", {"spacing1": 12, "spacing3": 4}),
        "h2": (13, True, False, "ink", {"spacing1": 8, "spacing3": 3}),
        "p": (12, False, False, "ink", {"spacing3": 8}),
        "center": (12, False, False, "ink", {"justify": "center", "spacing3": 6}),
        "bullet": (12, False, False, "ink", {"lmargin1": 22, "lmargin2": 38, "spacing3": 3}),
        "num": (12, False, False, "ink", {"lmargin1": 22, "lmargin2": 42, "spacing3": 3}),
        "quote": (12, False, True, "ink", {"lmargin1": 40, "lmargin2": 40, "rmargin": 40, "spacing3": 8}),
        "cap": (10, False, True, "muted", {"spacing3": 8}),
        "note": (10, False, False, "ink", {"spacing3": 3}),
        "head": (9, False, False, "muted", {"spacing3": 3}),
        "foot": (9, False, False, "muted", {"spacing1": 6, "spacing3": 3}),
        "hand": (12, False, True, "hand", {"spacing3": 6}),
        "stamp": (11, True, False, "stamp", {"spacing3": 1}),
        "pic": (11, False, True, "muted", {"justify": "center", "spacing1": 8, "spacing3": 8})}
NEXT = {"title": "p", "h1": "p", "h2": "p", "cap": "p", "pic": "p", "center": "center"}    # after Enter
ALL = (*LOOK, *documents.ROWS)


class DocBox(tk.Frame):
    """lines: documents lines. look: the window's colours (bg, card, ink, muted, accent, line, yellow, tint,
    added, hand, stamp). wide: the page has the whole width. changed(): called after each change.
    ask(question): yes or no, before a table's words are taken out. page_font: (font, size), from
    pagefonts."""

    def __init__(self, parent, lines, look, font, px, wide=True, changed=lambda: None, ask=lambda q: True,
                 page_font=(None, None)):
        super().__init__(parent, bg=look["bg"])
        self.look, self.font, self.px, self.changed, self.ask, self.wide = look, font, px, changed, ask, wide
        self.smaller, self.short = 0 if wide else 1, False
        self.grid_box, self.at = None, None         # the table open in boxes, and (its first line, how many)
        self.boxes, self.fonts, self.added = {}, {}, set()
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)
        bar = self.bar = tk.Frame(self, bg=look["bg"])
        bar.grid(row=0, column=0, sticky="ew", pady=(0, px(5)))
        self.style = ttk.Combobox(bar, state="readonly", width=13, values=list(documents.NAMES.values()))
        self.style.pack(side="left")
        self.style.bind("<<ComboboxSelected>>", self._restyle)
        # the wheel over it scrolls nothing: it would change the line's style without them noticing
        self.style.bind("<MouseWheel>", lambda e: "break")

        def small(text, cmd):
            b = ttk.Button(bar, text=text, style="Small.TButton", command=cmd)
            b.pack(side="left", padx=(px(6), 0))
            return b
        self.bold_btn = small("Bold", lambda: self._mark("b"))
        self.italic_btn = small("Italic", lambda: self._mark("i"))
        self.table_btn = small("Edit table", self.edit_table)
        bar.bind("<Configure>", self._fit_bar)
        self.table_bar = tk.Frame(self, bg=look["bg"])

        def tool(text, cmd):
            b = ttk.Button(self.table_bar, text=text, style="Small.TButton", command=cmd)
            b.pack(side="left", padx=(0, px(6)))
            return b
        self.done_btn = tool("Done with table", self.close_table)
        tool("Add row", lambda: self.grid_box.add_row())
        tool("Add column", lambda: self.grid_box.add_column())
        tool("Remove row", lambda: self._remove("row"))
        tool("Remove column", lambda: self._remove("column"))

        hold = self.hold = tk.Frame(self, bg=look["line"], padx=1, pady=1)
        hold.grid(row=1, column=0, sticky="nsew")
        hold.rowconfigure(0, weight=1)
        hold.columnconfigure(0, weight=1)
        pad = px(40) if wide else px(14)
        t = self.text = tk.Text(hold, wrap="word", undo=True, width=10, height=5, bg=look["card"], fg=look["ink"],
                                insertbackground=look["ink"], relief="flat", bd=0, highlightthickness=0,
                                padx=pad, pady=px(20) if wide else px(10), font=(pagefonts.FONT, 12))
        t.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(hold, orient="vertical", command=t.yview)
        sb.grid(row=0, column=1, sticky="ns")
        t.configure(yscrollcommand=sb.set)
        self._set_fonts(*page_font)
        t.tag_configure("added", background=look["added"])
        t.tag_configure("unsure", background=look["yellow"], foreground=look["ink"])
        t.tag_configure("heard", foreground=look["muted"])     # words still being said (show_heard)
        t.tag_raise("sel")
        t.bind("<KeyRelease>", self._typed)
        t.bind("<ButtonRelease-1>", lambda e: self._where())
        t.bind("<Return>", self._enter)
        t.bind("<<Paste>>", lambda e: self.after_idle(self._typed))
        t.bind("<Control-b>", lambda e: self._mark("b"))
        t.bind("<Control-i>", lambda e: self._mark("i"))
        self.show(lines)
        t.edit_reset()

    def _set_fonts(self, font=None, size=None):
        t, look, px = self.text, self.look, self.px
        family, size = pagefonts.chosen(font, size)
        k = size / pagefonts.DRAWN_AT
        colours = {"ink": look["ink"], "muted": look["muted"], "accent": look["accent"], "hand": look["hand"],
                   "stamp": look["stamp"]}
        t.configure(font=(family, max(6, round((12 - self.smaller) * k))))
        for name, (points, b, i, colour, rest) in LOOK.items():
            points = max(6, round((points - self.smaller - (3 if not self.wide and points > 15 else 0)) * k))
            f = self.fonts[name] = (family, points, *(["bold"] if b else []), *(["italic"] if i else []))
            rest = {key: v if isinstance(v, str) else px(v) for key, v in rest.items()}
            t.tag_configure(name, font=f, foreground=colours[colour], **rest)
            for mark, words in (("b", ("bold",)), ("i", ("italic",)), ("bi", ("bold", "italic"))):
                t.tag_configure(f"{mark}:{name}", font=(family, points, *dict.fromkeys([*f[2:], *words])))
        self.row_font = (family, max(6, round((11 - self.smaller) * k)))
        for name in documents.ROWS:
            f = self.row_font + (("bold",) if name == "th" else ())
            t.tag_configure(name, font=f, background=look["tint"] if name == "th" else look["card"],
                            spacing1=px(3), spacing3=px(3), lmargin1=px(8), lmargin2=px(24))

    def set_font(self, font, size):
        """Show the page in this font and size. Its words, and where they are in it, stay the same."""
        top = self.text.yview()[0]
        self._set_fonts(font, size)
        self.tidy()
        self.text.yview_moveto(top)

    def _fit_bar(self, e):
        """Shorter buttons when they don't all fit (beside the picture, with bigger text)."""
        btns = (self.bold_btn, self.italic_btn, self.table_btn)
        need = self.style.winfo_reqwidth() + sum(b.winfo_reqwidth() + self.px(6) for b in btns)
        if need > e.width > 1 and not self.short:
            self.short = True
            for b, said in zip(btns, ("B", "I", "Table")):
                b.config(text=said, width=len(said) + 1)
            self.style.config(width=10)

    # ---------- putting lines in, and taking them out ----------
    def show(self, lines):
        t = self.text
        t.delete("1.0", "end")
        self.boxes = {}
        for n, (style, words) in enumerate(lines):
            if n:
                t.insert("end-1c", "\n", self._style_tags(lines[n - 1]))
            tags = self._style_tags((style, words))
            if style == "pic":
                t.insert("end-1c", f"[Picture: {documents.box_of(words)[1] or 'no caption'}]", tags)
            elif style in documents.ROWS:
                t.insert("end-1c", words, tags)
            else:
                if style == "bullet":
                    t.insert("end-1c", DOT, tags)
                for said, b, i in documents.runs(words):
                    t.insert("end-1c", said, tags + (("b",) if b else ()) + (("i",) if i else ()))
        self.tidy()
        t.mark_set("insert", "1.0")
        t.see("1.0")
        self._where()

    def _style_tags(self, line):
        style, words = line
        if style != "pic":
            return (style,)
        tag = "pic@" + words.partition("\t")[0]         # where it is goes with the line
        self.boxes[tag] = words.partition("\t")[0]
        return (style, tag)

    def _count(self):
        return int(self.text.index("end-1c").split(".")[0])

    def _style_at(self, n):
        """Line n's style: its first letter's (or, for an empty line, its line end's)."""
        tags = self.text.tag_names(f"{n}.0")
        return next((s for s in ALL if s in tags), "p")

    def _line(self, n):
        t, style = self.text, self._style_at(n)
        said = t.get(f"{n}.0", f"{n}.end")
        if style in documents.ROWS:
            return style, said
        if style == "pic":
            where = next((self.boxes[x] for x in t.tag_names(f"{n}.0") if x in self.boxes), None)
            what = said.strip()
            if what.startswith("[Picture:") and what.endswith("]"):
                what = what[9:-1].strip()
            what = "" if what == "no caption" else what
            return ("pic", f"{where}\t{what}") if where and said.strip() else ("p", said)
        skip = len(DOT) if style == "bullet" and said.startswith(DOT) else 0
        if style == "bullet" and not skip and said.lstrip().startswith("•"):
            skip = len(said) - len(said.lstrip()) + 1
        now, parts = {k: k in t.tag_names(f"{n}.{skip}") for k in ("b", "i", "heard")}, []
        for key, value, _ in t.dump(f"{n}.{skip}", f"{n}.end", text=True, tag=True):
            if key == "text":
                if not now["heard"]:                    # grey words still being said aren't the page's yet
                    parts.append((value, now["b"], now["i"]))
            elif value in ("b", "i", "heard"):
                now[value] = key == "tagon"
        return style, documents.from_runs([(x.replace("\t", " "), b, i) for x, b, i in parts])

    def get(self):
        """The page as it is now, as lines. A table open in boxes is put back first."""
        if self.grid_box is not None:
            lines = documents.clean(self._with_table())
        else:
            lines = documents.clean([self._line(n) for n in range(1, self._count() + 1)])
        return lines

    def tidy(self):
        """Every line has one style, all the way along; each table's columns line up; [?] is yellow and
        what a check added is green."""
        t, count, tables, now = self.text, self._count(), [], []
        for n in range(1, count + 1):
            style, start, end = self._style_at(n), f"{n}.0", f"{n + 1}.0"
            for other in ALL:
                if other != style and t.tag_nextrange(other, start, end):
                    t.tag_remove(other, start, end)
            t.tag_add(style, start, end)
            if style in documents.ROWS:
                if style != "tr" or not now:
                    now = []
                    tables.append(now)
                now.append(n)
            else:
                now = []
        for tag in t.tag_names():
            if tag.startswith(("cols:", "b:", "i:", "bi:")):
                t.tag_remove(tag, "1.0", "end")
        # bold and italic on each style's own font
        for mark, others in (("b", "i"), ("i", "b")):
            ranges = t.tag_ranges(mark)
            for a, z in zip(ranges[::2], ranges[1::2]):
                n, last = int(str(a).split(".")[0]), int(str(z).split(".")[0])
                for k in range(n, last + 1):
                    style = self._style_at(k)
                    if style in LOOK:
                        s = str(a) if k == n else f"{k}.0"
                        e = str(z) if k == last else f"{k}.end"
                        t.tag_add(f"{mark}:{style}", s, e)
        ranges = t.tag_ranges("b")
        for a, z in zip(ranges[::2], ranges[1::2]):
            x = t.tag_nextrange("i", a, z)
            while x:
                style = self._style_at(int(x[0].split(".")[0]))
                if style in LOOK:
                    t.tag_add(f"bi:{style}", x[0], x[1] if t.compare(x[1], "<", z) else z)
                x = t.tag_nextrange("i", x[1], z)
        for tag in t.tag_names():
            if tag.startswith("bi:"):
                t.tag_raise(tag)
        # a table's columns
        f, head = tkfont.Font(root=self, font=self.row_font), tkfont.Font(root=self, font=(*self.row_font, "bold"))
        for k, rows in enumerate(tables):
            wide = {}
            for n in rows:
                measure = head if self._style_at(n) == "th" else f
                for c, said in enumerate(t.get(f"{n}.0", f"{n}.end").split("\t")[:-1]):
                    wide[c] = max(wide.get(c, 0), min(self.px(230), measure.measure(said)))
            stops, x = [], self.px(8)
            for c in sorted(wide):
                x += wide[c] + self.px(22)
                stops.append(x)
            if stops:
                t.tag_configure(f"cols:{k}", tabs=tuple(stops))
                t.tag_add(f"cols:{k}", f"{rows[0]}.0", f"{rows[-1] + 1}.0")
        for tag in ("unsure", "added"):
            t.tag_remove(tag, "1.0", "end")
        at = t.search("[?]", "1.0", "end")
        while at:
            t.tag_add("unsure", at, f"{at}+3c")
            at = t.search("[?]", f"{at}+3c", "end")
        if self.added:
            for n in range(1, count + 1):
                if self._line(n)[1] in self.added:
                    t.tag_add("added", f"{n}.0", f"{n}.end")
        t.tag_raise("unsure")
        t.tag_raise("sel")

    def mark_added(self, words):
        """Show these lines (as documents keeps them) as added by a check."""
        self.added = set(words)
        self.tidy()

    # ---------- typing ----------
    def _typed(self, e=None):
        if e is not None and getattr(e, "keysym", "") in ("Up", "Down", "Left", "Right", "Prior", "Next", "Home", "End",
                                                          "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L"):
            self._where()
            return
        self.tidy()
        self._where()
        self.changed()

    def _now(self):
        return int(self.text.index("insert").split(".")[0])

    def _where(self):
        """Show the style of the line they're on."""
        style = self._style_at(self._now())
        self.style.set(documents.NAMES.get(style, "Picture" if style == "pic" else "Table"))
        self.table_btn.config(state="normal" if style in documents.ROWS else "disabled")

    def _enter(self, e=None):
        t, n = self.text, self._now()
        if t.tag_ranges("sel"):
            t.delete("sel.first", "sel.last")
            n = self._now()
        style = self._style_at(n)
        at_end, col = t.compare("insert", "==", "insert lineend"), int(t.index("insert").split(".")[1])
        if style == "bullet" and t.get(f"{n}.0", f"{n}.end") == DOT:
            t.delete(f"{n}.0", f"{n}.end")          # Enter on an empty bullet ends the list
            self._set(n, n, "p")
        elif style in documents.ROWS:
            # a new row, never half of one
            t.mark_set("insert", "insert lineend")
            t.insert("insert", "\n" + "\t" * t.get(f"{n}.0", f"{n}.end").count("\t"))
            self._set(n + 1, n + 1, "tr")
            t.mark_set("insert", f"{n + 1}.0")
        else:
            new = NEXT.get(style, style) if at_end else style if style != "pic" else "p"
            t.insert("insert", "\n" + (DOT if new == "bullet" and (col or not at_end) else ""))
            self._set(n, n, style)
            self._set(n + 1, n + 1, new)
        t.see("insert")
        self.tidy()
        self._where()
        self.changed()
        return "break"

    def _set(self, first, last, style):
        for n in range(first, last + 1):
            for other in ALL:
                self.text.tag_remove(other, f"{n}.0", f"{n + 1}.0")
            self.text.tag_add(style, f"{n}.0", f"{n + 1}.0")

    def _lines_chosen(self):
        t = self.text
        if t.tag_ranges("sel"):
            first, last = int(t.index("sel.first").split(".")[0]), t.index("sel.last")
            end = int(last.split(".")[0])
            return first, end - 1 if last.endswith(".0") and end > first else end
        return self._now(), self._now()

    def _restyle(self, e=None):
        """Change the chosen lines' style. Table rows and pictures stay what they are."""
        new = next(k for k, v in documents.NAMES.items() if v == self.style.get())
        first, last = self._lines_chosen()
        for n in range(first, last + 1):
            style = self._style_at(n)
            if style in documents.ROWS or style == "pic":
                continue
            dotted = self.text.get(f"{n}.0", f"{n}.end").startswith(DOT)
            if style == "bullet" and new != "bullet" and dotted:
                self.text.delete(f"{n}.0", f"{n}.{len(DOT)}")
            self._set(n, n, new)
            if new == "bullet" and not dotted:
                self.text.insert(f"{n}.0", DOT, ("bullet",))
        self.tidy()
        self.text.focus_set()
        self._where()
        self.changed()

    def _mark(self, mark):
        """Bold or italic on the chosen words (the line they're on, when none are), or off when they all
        are."""
        t = self.text
        chosen = bool(t.tag_ranges("sel"))
        a, z = (t.index("sel.first"), t.index("sel.last")) if chosen else (
            t.index("insert linestart"), t.index("insert lineend"))
        if t.compare(a, "<", z) and (chosen or self._style_at(self._now()) not in (*documents.ROWS, "pic")):
            on, x = False, a
            while t.compare(x, "<", z):
                if t.get(x) != "\n" and mark not in t.tag_names(x):
                    on = True
                    break
                x = t.index(f"{x}+1c")
            (t.tag_add if on else t.tag_remove)(mark, a, z)
            self.tidy()
            self.changed()
        return "break"

    # ---------- words said into the microphone (talking.py) ----------
    def add_spoken(self, parts):
        """Type what was heard where the cursor is, as if typed there: a space between it and the words around
        it, in that line's style. "\n" in parts starts a new paragraph, as Enter does. False while a table is open."""
        t = self.text
        self.show_heard([])
        if self.grid_box is not None:
            return False
        if t.tag_ranges("sel"):
            t.tag_remove("sel", "1.0", "end")
        import talking
        for said in parts:
            if said == "\n":
                self._enter()
                continue
            if said == talking.SCRATCH:                 # "scratch that": what they said last goes
                self._scratch()
                continue
            style = self._style_at(self._now())
            if style in (*documents.ROWS, "pic"):        # never inside a table row or a picture's caption:
                t.mark_set("insert", "insert lineend")     # a new paragraph after it
                t.insert("insert", "\n")
                style = "p"
                self._set(self._now(), self._now(), style)
            said = talking.join(t.get("insert linestart", "insert"), said)   # spaces, and a capital after a full stop
            after = t.get("insert")
            tail = ("" if after in ("", "\n") or after.isspace() or after in talking._TIGHT or said[-1:].isspace()
                    or said[-1:] in talking._OPENS else " ")
            self._said_n = getattr(self, "_said_n", 0) + 1
            a, b = f"said{self._said_n}a", f"said{self._said_n}b"
            t.mark_set(a, "insert")
            t.mark_gravity(a, "left")
            t.insert("insert", said + tail, (style,))
            if tail:
                t.mark_set("insert", "insert-1c")
            t.mark_set(b, "insert")
            t.mark_gravity(b, "left")
            self.said.append((a, b))
            for old in self.said[:-50]:
                t.mark_unset(*old)
            del self.said[:-50]
        t.edit_separator()
        t.see("insert")
        self.tidy()
        self._where()
        self.changed()
        return True

    @property
    def said(self):
        """Where each thing they said was typed, newest last, for "scratch that"."""
        if not hasattr(self, "_said"):
            self._said = []
        return self._said

    def _scratch(self):
        t = self.text
        while self.said:
            a, b = self.said.pop()
            here = t.compare(a, "<", b)
            if here:
                t.delete(a, b)
                t.mark_set("insert", a)
            t.mark_unset(a, b)
            if here:
                return

    def show_heard(self, parts):
        """Words they're still saying, in grey just after the cursor, until add_spoken types them for real
        ([] takes them away). They're not part of the page: not kept, not saved and nothing to undo."""
        import talking
        t = self.text
        was = t.tag_ranges("heard")
        words = " ".join(p for p in parts if p != "\n" and not p.startswith("\x00")).strip()
        if words.endswith(".") and not words.endswith(".."):
            words = words[:-1]                          # still being said: the sentence hasn't ended yet
        if not was and not words:
            return
        t.configure(undo=False)
        try:
            if was:
                t.delete(was[0], was[-1])
            if (words and self.grid_box is None
                    and self._style_at(self._now()) not in (*documents.ROWS, "pic")):
                words = talking.join(t.get("insert linestart", "insert"), words)
                t.mark_set("heard", "insert")
                t.mark_gravity("heard", "left")
                t.insert("insert", words, ("heard", self._style_at(self._now())))
                t.mark_set("insert", "heard")           # the cursor stays where the real words go
                t.see("insert lineend")
        finally:
            t.configure(undo=True)

    # ---------- a table in boxes ----------
    def _table_lines(self):
        """(the first line, how many) of the table they're in, or None."""
        n = self._now()
        if self._style_at(n) not in documents.ROWS:
            return None
        first, last = n, n
        while first > 1 and self._style_at(first) == "tr" and self._style_at(first - 1) in documents.ROWS:
            first -= 1
        while last < self._count() and self._style_at(last + 1) == "tr":
            last += 1
        return first, last - first + 1

    def edit_table(self):
        at = self._table_lines()
        if at is None or self.grid_box is not None:
            return
        self.at = at
        self.before = [self._line(n) for n in range(1, self._count() + 1)]
        rows = self.before[at[0] - 1:at[0] - 1 + at[1]]
        self.grid_box = tablebox.TableBox(self, {"title": "", "heads": rows[0][0] == "th", "notes": "",
                                                 "rows": [r.split("\t") for _, r in rows]},
                                          self.look, self.font, self.px, self.changed, only_boxes=True)
        wide = max(len(r) for r in self.grid_box.cells)
        self.table_was = [[c.get() for c in r] for r in self.grid_box.cells], self.grid_box.heads.get()
        self.hold.grid_remove()
        self.bar.grid_remove()
        self.table_bar.grid(row=0, column=0, sticky="ew", pady=(0, self.px(5)))
        self.grid_box.grid(row=1, column=0, sticky="nsew")
        return wide

    def _with_table(self):
        """Every line, with the table as it is in its boxes."""
        now = [[c.get() for c in r] for r in self.grid_box.cells], self.grid_box.heads.get()
        if now == self.table_was:
            return list(self.before)
        rows = [r for r in now[0] if any(x.strip() for x in r)]
        new = [("tr" if k else "th" if now[1] else "t1", "\t".join(r)) for k, r in enumerate(rows)]
        first, many = self.at
        return self.before[:first - 1] + new + self.before[first - 1 + many:]

    def _remove(self, what):
        said = self.grid_box.words_in(what)
        if not said or self.ask(f"Remove this {what}? It says:\n\n{said[:200]}"):
            self.grid_box.remove(what)

    def close_table(self):
        lines, first = self._with_table(), self.at[0]
        self.grid_box.destroy()
        self.grid_box, self.at = None, None
        self.table_bar.grid_remove()
        self.bar.grid()
        self.hold.grid()
        self.show(documents.clean(lines))
        self.text.mark_set("insert", f"{min(first, self._count())}.0")
        self.text.see("insert")
        self._where()
        self.changed()
