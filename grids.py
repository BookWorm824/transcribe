# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: tables with printed lines, read by where everything is on the paper (the owner, 2026-11-30:
"its not keeping the data in the right spots so i need you to train it").

Asked for a whole page of a crowded form, the AI reads most numbers but loses its place: headings over
the wrong columns, blank columns dropped, a row made up by copying the next one, or most rows run
together. So where things are comes from the page, not the AI. The columns are between the printed
lines. With one row to each printed line, and nothing written across them, so are the rows; otherwise
they're between the places across the page that cross the least writing. A few rows at a time, the AI
is shown the table with its rows and columns numbered, and fills in one box for each. It can't skip,
add or shift one. Each heading is read in its own box too. Small simple tables, and ones whose rows
can't be told, are read the usual way.

Nothing from anyone's own pages belongs in this file or its tests."""
import json
import re

W = 1700                # how wide a page is made to look for its lines
MOST_COLUMNS = 16
ROWS = 13               # about how many rows are read at a time
BIG = 1900              # how wide a piece is shown to the AI

_S = {"type": "string"}
EXACT = ("Copy everything exactly as written, with the writer's own spelling, capitals and numbers, even when they "
         "look wrong. Never work out, correct or copy a number from anywhere else. Where you can't read something, "
         "write [?]. ")
BODY = ("This picture is part of a table. The grey bar across the top labels its columns (c1, c2 and so on), the grey bar down "
        "the left labels its rows (r1, r2 and so on), and every other row is shaded. " + EXACT + "For every row "
        "give what's in the columns asked for. c1 is the first column after the grey bar. Columns that aren't asked for are "
        "empty in that row. Use \"\" when there's nothing to give. When a box has "
        "a name and then a number, always give both, like \"SMITH 1\" or \"OAK STREET 12\". Handwriting can be a little above or below its row, and a "
        "big or slanted number can touch the next one: give it once, in the row where most of it is. Use \"\" for a "
        "box with only the edge of something from the row above or below. Leave out crossed-out words, check marks, and "
        "lines drawn under numbers. Never give the labels in the bars.")
SHORT = BODY.replace(
    "For every row give what's in the columns asked for. c1 is the first column after the grey bar. Columns that "
    "aren't asked for are empty in that row. Use \"\" when there's nothing to give.",
    "For every row give a list with one entry for each column, in order: c1 (the first column after the grey bar), "
    "then c2, and so on. Use \"\" for an empty box.")
ONE = BODY.replace(
    "For every row give what's in the columns asked for. c1 is the first column after the grey bar. Columns that "
    "aren't asked for are empty in that row. Use \"\" when there's nothing to give.",
    "There's one column. For every row give what's in its box. Use \"\" for an empty box.")
assert SHORT != BODY and ONE != BODY
HEADS = ("This picture has the boxes from the top of a table, one under another, each with its letter in the bar on "
         "the left. " + EXACT + "Give all the words in each lettered box, printed, typed and handwritten, on one line, in order. "
         "A box can have more than one line of words: they all go with its letter. Don't give the letters in "
         "the bar.")


def _form(**parts):
    return {"type": "object", "properties": parts, "required": list(parts)}


def body_form(ink):
    """Only boxes with something in them are asked about, so nothing can be put in an empty one. ink:
    which columns have writing, for each row (counting from 0)."""
    return _form(**{f"r{k}": _form(**{f"c{c + 1}": _S for c in has}) for k, has in enumerate(ink, 1) if has})


def short_form(ink, wide):
    """The short way: for each row with writing, a list with one entry for each column (or, with one column,
    just what's in it). Much less for the AI to write than a name for every box, so much quicker."""
    one = {"type": "array", "items": _S, "minItems": wide, "maxItems": wide} if wide > 1 else _S
    return _form(**{f"r{k}": one for k, has in enumerate(ink, 1) if has})


def rows_short(raw, ink, wide):
    """-> ([[box, ...] for each row], whole, misplaced). misplaced: something was given for a box with no
    writing in it, so the list may be a column out; then it's read the keyed way instead."""
    d, whole = _parts(raw)
    out, misplaced = [], False
    for r, has in enumerate(ink, 1):
        said = d.get(f"r{r}")
        if wide == 1 and isinstance(said, str):
            said = [said]
        if not has:
            out.append([""] * wide)
            continue
        if not isinstance(said, list) or len(said) != wide:
            whole = False
            out.append([""] * wide)
            continue
        said = [_one(v) for v in said]
        misplaced = misplaced or any(v for c, v in enumerate(said) if c not in has)
        out.append([v if c in has else "" for c, v in enumerate(said)])
    return out, whole, misplaced


def heads_form(many):
    return _form(**{_letter(k): _S for k in range(many)})


def _letter(k):
    return chr(65 + k) if k < 26 else "A" + chr(65 + k - 26)


# ---------------------------------------------------------------------------
# the lines on the page
# ---------------------------------------------------------------------------
def page_edges(dark):
    """The page without a scanner's black edges. -> (left, top, right, bottom). An edge is a black band
    that starts at the side of the picture: a thick printed line across the page isn't one."""
    h, w = dark.shape

    def band(share, most):
        out = 0
        for k in range(most):
            if share[k] > 0.8:
                out = k + 1
            elif k - out > 6:
                break
        return out if out >= 8 else 0
    cols = dark.mean(axis=0)
    left, right = band(cols, w // 5), w - band(cols[::-1], w // 5)
    rows = dark[:, left:right].mean(axis=1)
    return left, band(rows, h // 10), right, h - band(rows[::-1], h // 10)


def _longest(dark, gap):
    """The longest dark run down each column of dots, forgiving gaps, and where it starts and ends."""
    import numpy as np
    many = dark.shape[1]
    best, now, miss = (np.zeros(many, int) for _ in range(3))
    end = np.zeros(many, int)
    for y, row in enumerate(dark):
        miss = np.where(row, 0, miss + 1)
        now = np.where(miss > gap, 0, now + 1)
        better = now > best
        best, end = np.where(better, now, best), np.where(better, y, end)
    return best, end - best + 1, end


def _lines(dark, least, gap, near):
    """Straight lines down the page at least this long. Two close together are one double line.
    -> [(left, right, top, bottom)]"""
    thick = dark.copy()             # a little slant is forgiven
    thick[:, 1:] |= dark[:, :-1]
    thick[:, :-1] |= dark[:, 1:]
    long_, top, end = _longest(thick, gap)
    out = []
    for x in range(dark.shape[1]):
        if long_[x] < least:
            continue
        if out and x - out[-1][1] <= near:
            a, _, t, b = out[-1]
            out[-1] = (a, x, min(t, int(top[x])), max(b, int(end[x])))
        else:
            out.append((x, x, int(top[x]), int(end[x])))
    return out


def _solid(dark, a, b, top, bottom):
    """How much of a line is really there. Letters or numbers one above another look like a line with
    gaps: about half. A printed one, even faint, is nearly all there."""
    part = dark[top:bottom + 1, max(0, a - 2):b + 3]
    return max(float(part[:, k:k + 7].any(axis=1).mean()) for k in range(0, max(1, part.shape[1] - 6), 2))


def _slant(im):
    """How far to turn the page so its lines are straight, in degrees."""
    import numpy as np
    from PIL import Image, ImageFilter
    # thin grey lines would fade away when it's made smaller
    base = im.filter(ImageFilter.MinFilter(3)).resize((700, max(1, round(im.height * 700 / im.width))), Image.Resampling.BILINEAR)
    best, angle = 0.0, 0.0
    for k in range(-12, 13):
        a = np.asarray(base.rotate(k / 8, fillcolor=255, resample=Image.Resampling.BILINEAR), dtype=np.int16)
        a = (a < 150)[20:-20, 20:-20]
        sharp = float((a.mean(axis=0) ** 2).sum() + (a.mean(axis=1) ** 2).sum()) * (1.0 if k else 1.01)
        if sharp > best:
            best, angle = sharp, k / 8
    return angle


class Grid:
    """im: the page, straightened, grey, W wide times `zoom`. xs: the edges between columns, as (left
    side, right side) of each line. top, body, bottom: where the headings start, where the rows start
    and where the table ends. rules: the lines across. All but im are in dots at W wide."""

    def __init__(self, im, zoom, dark, xs, top, body, bottom, rules, spans):
        self.im, self.zoom, self.dark, self.xs, self.rules, self.spans = im, zoom, dark, xs, rules, spans
        self.top, self.body, self.bottom = top, body, bottom
        self.columns = [(a[1] + 1, b[0]) for a, b in zip(xs, xs[1:])]


def find(picture):
    """The printed table on a page. -> Grid, or None when there isn't one that can be trusted."""
    import numpy as np
    from PIL import Image
    if picture.width < 300 or picture.height < 300:
        return None
    grey = picture.convert("L")
    small = grey.resize((W, max(1, round(grey.height * W / grey.width))), Image.Resampling.BOX)
    level = min(190, int(np.median(np.asarray(small))) - 40)        # what's dark on this paper (thin lines are grey)
    if level < 40:
        return None
    dark = np.asarray(small) < level
    edge = page_edges(dark)
    paper = int(np.median(np.asarray(small)[edge[1]:edge[3], edge[0]:edge[2]]))
    turn = _slant(small.crop(edge)) if edge[2] - edge[0] > 400 and edge[3] - edge[1] > 400 else 0.0

    def ready(im, k):
        """Its black edges painted over, then straightened."""
        im = im.copy()
        l, t, r, b = (round(v * k) for v in edge)
        for box in ((0, 0, l, im.height), (r, 0, im.width, im.height), (0, 0, im.width, t), (0, b, im.width, im.height)):
            if box[2] > box[0] and box[3] > box[1]:
                im.paste(paper, box)
        return im.rotate(turn, fillcolor=paper, resample=Image.Resampling.BICUBIC) if turn else im
    small = ready(small, 1)
    dark = np.asarray(small) < level
    h = dark.shape[0]
    inner = [x for x in _lines(dark, h * 0.28, 12, 14)
             if edge[0] + 12 < x[0] and x[1] < edge[2] - 12 and _solid(dark, *x) >= 0.8]
    if not 3 <= len(inner) <= MOST_COLUMNS:
        return None
    # the lines that go down the same part of the page
    low = float(np.median([x[3] for x in inner]))
    inner = [x for x in inner if abs(x[3] - low) < h * 0.08]
    if len(inner) < 3:
        return None
    start, end = min(x[2] for x in inner), max(x[3] for x in inner)
    left, right = inner[0][0], inner[-1][1]
    across = _lines(dark[start:end + 12, left:right].T, (right - left) * 0.6, 12, 10)
    rules = [(a + start, b + start) for a, b, _, _ in across]
    if len(rules) < 3:
        return None
    # the headings end where the lines across start coming evenly
    middle = [(a + b) / 2 for a, b in rules]
    gaps = [b - a for a, b in zip(middle, middle[1:])]
    usual = float(np.median(gaps))
    body = None
    # a line that columns start from has smaller headings under it, however tall they are
    starts = [k for k in range(min(4, len(rules)))
              if any(abs(x[2] - middle[k]) < 14 and x[2] > start + 40 for x in inner)]
    for k in range(max(starts) + 1 if starts else 0, len(gaps) - 1):
        ahead = gaps[k:k + 4]
        if all(abs(g - usual) < usual * 0.25 + 3 for g in ahead):
            body = rules[k]
            break
    if body is None:
        return None
    # an outside column with no line at its edge: to the edge of the page, when there's writing in it
    xs = [(x[0], x[1]) for x in inner]
    def ink(a, b):
        if b - a <= 40:
            return False
        below = (dark[body[1] + 1:end, a:b] & ~_rule_rows(dark, rules, body[1] + 1, end)).mean() > 0.004
        # or a heading, when it isn't filled in
        head = dark[start + 12:max(start + 12, body[0] - 4), a + 12:b - 12]
        if not below and (head & (box_sum(head, 7) >= 7)).sum() < 250:
            return False
        # and the lines across go on through it: if not, the table stops here, and this is a page's dark edge
        there = [dark[max(0, y - 4):z + 5, a:b].any(axis=0).mean() > 0.6 for y, z in rules if y >= body[0]]
        return sum(there) >= len(there) * 0.5
    if ink(edge[0] + 8, xs[0][0] - 2):
        xs.insert(0, (edge[0], edge[0]))
    if ink(xs[-1][1] + 3, edge[2] - 8):
        xs.append((edge[2] - 1, edge[2] - 1))
    if len(xs) < 4:
        return None
    # lines across only some of the columns, in the headings
    high = dark[start:body[0]]
    part_rules = []
    for a, b in zip(xs, xs[1:]):
        if b[0] - a[1] > 30 and high.shape[0] > 20:
            solid = high[:, a[1] + 6:b[0] - 5].mean(axis=1) > 0.8
            part_rules += [start + int(y) for y in np.flatnonzero(solid)]
    spread_ = sorted(set(y for y in part_rules if sum(abs(y - v) <= 3 for v in part_rules) >= 2))
    part_rules = [(y, y) for k, y in enumerate(spread_) if not k or y - spread_[k - 1] > 6]
    zoom = max(1.0, min(2.2, grey.width / W))
    big = grey.resize((round(W * zoom), round(small.height * zoom)), Image.Resampling.LANCZOS)
    big = ready(big, zoom)
    out = Grid(big, zoom, dark, xs, start, body, end, rules, [x[2] for x in inner])
    out.part_rules, out.edge = part_rules, edge
    return out


def _rule_rows(dark, rules, top, bottom):
    import numpy as np
    out = np.zeros((bottom - top, 1), bool)
    for a, b in rules:
        out[max(0, a - 1 - top):max(0, b + 2 - top)] = True
    return out


def written(grid):
    """Which columns have anything written under their headings. Specks don't count."""
    top = grid.body[1] + 2
    ink = writing(grid, top, grid.bottom)
    return [int(ink[:, a + 6:b - 6].sum()) > 160 for a, b in grid.columns]


# ---------------------------------------------------------------------------
# the rows
# ---------------------------------------------------------------------------
def box_sum(a, n):
    """How much is in the n by n square around each dot."""
    import numpy as np
    r = n // 2
    p = np.pad(a.astype(np.int32), ((r + 1, r), (r + 1, r))).cumsum(0).cumsum(1)
    return p[n:, n:] - p[:-n, n:] - p[n:, :-n] + p[:-n, :-n]


def writing(grid, top, bottom):
    """Only the writing: no printed lines, specks, or solid shapes such as punch holes."""
    import numpy as np
    ink = grid.dark[top:bottom].copy()
    solid = box_sum(ink, 17) >= 17 * 17 * 0.97
    ink &= ~(box_sum(solid, 35) > 0)
    for a, b in grid.rules:
        a, b = a - top, b - top
        if b < 0 or a >= ink.shape[0]:
            continue
        # a line is only taken out where no writing crosses it: a stroke above it and one below, nearly
        # over each other, are one stroke
        up, down = ink[max(0, a - 4):max(0, a - 1)].any(axis=0), ink[b + 2:b + 5].any(axis=0)
        wide = lambda v: np.convolve(v, np.ones(7, int), "same") > 0         # noqa: E731
        ink[max(0, a - 1):b + 2] &= wide(up) & wide(down) & wide(up & wide(down))
    for a, b in grid.xs:
        ink[:, max(0, a - 3):b + 4] = False
    sure = ink & (box_sum(ink, 7) >= 7)
    return ink & (box_sum(sure, 9) > 0)         # with the ends of its thin strokes


def spread(now, most=14, each=1.6):
    """The least to get to each height, when moving up or down costs a little (and only so far)."""
    import numpy as np
    out = now.copy()
    for d in range(1, most + 1):
        out[d:] = np.minimum(out[d:], now[:-d] + d * each)
        out[:-d] = np.minimum(out[:-d], now[d:] + d * each)
    return out


def one_each(grid, ink, top):
    """Is there one row of writing between each pair of printed lines, or more? -> (how many of the boxes
    with writing have just one line of it, from 0 to 1; how far apart the printed lines are; do the columns
    agree?). They don't when the words in some columns take two lines, and then that says nothing of the rows."""
    import numpy as np
    rules = [r for r in grid.rules if r[0] >= grid.body[0] - 2]
    one, boxes = [0] * len(grid.columns), [0] * len(grid.columns)
    for (_, s), (e, _) in zip(rules, rules[1:]):
        if e - s < 20:
            continue
        for c, (a, b) in enumerate(grid.columns):
            box = ink[max(0, s + 3 - top):max(0, e - 2 - top), a + 5:b - 5]
            on = np.flatnonzero(box.any(axis=1)) if box.size else []
            runs = [r for r in np.split(on, np.flatnonzero(np.diff(on) > 2) + 1)
                    if len(r) >= 6 and box[r[0]:r[-1] + 1].sum() >= 25] if len(on) else []
            if runs:
                boxes[c] += 1
                one[c] += len(runs) == 1 and len(runs[0]) < (e - s) * 0.74
    each = [v / n for v, n in zip(one, boxes) if n >= 5]
    agree = not each or max(each) < 0.9 or min(each) > 0.7
    return (sum(one) / max(1, sum(boxes)), float(np.median([e - s for (_, s), (e, _) in zip(rules, rules[1:])] or [0])),
            agree)


def usual_height(each):
    """How far it usually is from one row of writing to the next: the commonest distance, in any column."""
    import numpy as np
    steps = []
    for p in each:
        p = np.convolve(p, np.hanning(11) / np.hanning(11).sum(), "same")
        strong = np.percentile(p[p > 1], 85) if (p > 1).any() else 0
        if strong < 4:
            continue
        tops, k = [], 1
        while k < len(p) - 1:
            if p[k] >= p[k - 1] and p[k] > p[k + 1] and p[k] > strong * 0.3:
                if tops and p[tops[-1]:k + 1].min() > 0.6 * min(p[tops[-1]], p[k]):      # one row with two humps
                    if p[k] > p[tops[-1]]:
                        tops[-1] = k
                else:
                    tops.append(k)
            k += 1
        steps += [y - x for x, y in zip(tops, tops[1:]) if y - x <= 140]
    if len(steps) < 4:
        return None, 0
    count = {d: sum(max(0, 4 - abs(d - x)) for x in steps) for d in range(12, 141)}
    d = max(count, key=lambda k: count[k])
    near = [x for x in steps if abs(x - d) <= max(4, d * 0.2)]
    return float(np.mean(near)), len(near) / len(steps)


def bands(through, ink, h0):
    """The best places to cut: as many as there's room for, where there's the least writing to cross."""
    import numpy as np
    n, least = len(through), int(round(h0 * 0.68))
    high = [through[k:k + int(h0)].max() for k in range(0, n - int(h0), int(h0)) if ink[k:k + int(h0)].sum() > 150]
    worth = float(np.median(high)) * 0.62 if high else 20.0
    gain = through - worth
    total = np.zeros(n)             # the best up to and including here
    back = np.full(n, -1)
    upto = np.full(n, -1)           # which place up to here is the best to have cut last
    for y in range(n):
        before = y - least
        if before >= 0 and upto[before] >= 0:
            k = int(upto[before])
            # closer together than usual has to be worth it
            tight = max(0.0, 1 - (y - k) / (h0 * 0.95)) * worth * 1.2
            total[y], back[y] = total[k] + gain[y] + tight, k
        else:
            total[y] = gain[y]
        upto[y] = y if y == 0 or total[y] <= total[upto[y - 1]] else upto[y - 1]
    y = int(upto[-1])
    out = [y]
    while back[y] >= 0:
        y = int(back[y])
        out.append(y)
    out = out[::-1]
    if out[0] > 3:
        out.insert(0, 0)
    if n - 1 - out[-1] > 3:
        out.append(n - 1)
    return tidy(out, through, ink, h0)


def tidy(cut, through, ink, h0):
    """Two rows still together are parted, and a scrap of a tall number goes back with the rest of it."""
    import numpy as np
    def written(a, b):              # the writing's own top and bottom
        on = np.flatnonzero(ink[a:b] > 3)
        return (a + int(on[0]), a + int(on[-1]) + 1) if len(on) else (a, a)
    out = [cut[0]]
    for a, b in zip(cut, cut[1:]):
        t, e = written(a, b)
        parts = max(1, round((e - t) / h0 + 0.08)) if e - t >= h0 * 1.55 else 1
        size = (e - t) / parts
        for k in range(1, parts):
            lo, hi = int(t + size * k - h0 * 0.32), int(t + size * k + h0 * 0.32) + 1
            y = lo + int(np.argmin(through[lo:hi]))
            up, down = through[max(a, y - int(h0)):y].max(), through[y:min(b, y + int(h0))].max()
            rows, deep = (e - t) / h0, through[y] / max(1.0, min(up, down))
            if deep <= 0.88 or rows >= 2.05 or (rows >= 1.8 and deep <= 0.95):
                out.append(y)
        out.append(b)
    k = 1
    while k < len(out):
        t, e = written(out[k - 1], out[k])
        if 0 < e - t <= h0 * 0.42:
            _, before = written(out[k - 2], out[k - 1]) if k >= 2 else (0, -99)
            after = written(out[k], out[k + 1])[0] if k + 1 < len(out) else 10 ** 6
            if t - before <= 5 and t - before <= after - e:
                del out[k - 1]
                continue
            if after - e <= 5:
                del out[k]
                continue
        k += 1
    return out


def _clear_gaps(cut, ink):
    """Also cut wherever a whole strip across the page is blank between two lines of writing, such as a
    heading between two rows (its row can be much closer than usual)."""
    import numpy as np
    dots = ink.sum(axis=1)
    out = [cut[0]]
    for a, b in zip(cut, cut[1:]):
        on = np.flatnonzero(dots[a:b] > 1) + a
        if len(on):
            # each stretch of writing, with at least 3 blank rows of dots before the next
            breaks = np.flatnonzero(np.diff(on) > 3)
            starts = [int(on[0]), *(int(on[k + 1]) for k in breaks)]
            ends = [*(int(on[k]) for k in breaks), int(on[-1])]
            real = [(s, e) for s, e in zip(starts, ends) if e - s >= 8 and dots[s:e + 1].sum() >= 120]
            out += [(before[1] + after[0]) // 2 for before, after in zip(real, real[1:])]
        out.append(b)
    return out


def _two_lines(cut, ink, spots, through, h0):
    """Two rows whose numbers touch are still two when any one column clearly has two lines in it, such
    as the typed names beside them."""
    import numpy as np
    out, left = [cut[0]], list(zip(cut, cut[1:]))
    while left:
        a, b = left.pop(0)
        on = np.flatnonzero(ink[a:b].sum(axis=1) > 3) + a
        if len(on) and on[-1] - on[0] >= h0 * 1.4:
            best = None
            for x, z in spots:
                line = np.flatnonzero(ink[a:b, x:z].sum(axis=1) > 0) + a
                if not len(line):
                    continue
                for k in np.flatnonzero(np.diff(line) >= 4):
                    up, down = line[:k + 1], line[k + 1:]
                    if min(up[-1] - up[0], down[-1] - down[0]) < h0 * 0.32:
                        continue
                    if min(_dots(ink[up[0]:up[-1] + 1, x:z]), _dots(ink[down[0]:down[-1] + 1, x:z])) < 25:
                        continue
                    wide = int(down[0] - up[-1])
                    if best is None or wide > best[0]:
                        best = (wide, (int(up[-1]) + int(down[0])) // 2)
            if best:
                # handwriting beside typed words is often a little higher than they are
                lo, hi = int(best[1] - h0 * 0.38), int(best[1] + h0 * 0.25)
                lo, hi = max(lo, int(on[0] + h0 * 0.4)), min(hi, int(on[-1] - h0 * 0.4))
                if hi > lo:
                    ys = np.arange(lo, hi)
                    y = int(ys[np.argmin(through[ys] + np.abs(ys - best[1] + h0 * 0.15) * 0.5)])
                    left[:0] = [(a, y), (y, b)]         # either part can be two as well
                    continue
        out.append(b)
    return out


def _dots(ink):
    """How much writing is in a box. A line drawn under a number isn't any, and nor is the end of something
    in the row above or below: that's short, and starts at the box's edge."""
    import numpy as np
    if not ink.size:
        return 0
    lines = np.flatnonzero(ink.any(axis=1))
    if not len(lines):
        return 0
    short = min(8, len(ink) // 3)
    runs = np.split(lines, np.flatnonzero(np.diff(lines) > 1) + 1)
    if runs and runs[0][0] == 0 and len(runs[0]) < short:
        runs.pop(0)
    if runs and runs[-1][-1] == len(ink) - 1 and len(runs[-1]) < short:
        runs.pop()
    if not runs:
        return 0
    ink = ink[runs[0][0]:runs[-1][-1] + 1]
    each = ink.sum(axis=0)
    on = np.flatnonzero(each)
    if not len(on):
        return 0
    # thin, long, nearly unbroken, and flat: digits are tall somewhere
    first = ink.argmax(axis=0)
    tall = ink.shape[0] - ink[::-1].argmax(axis=0) - first
    runs = np.split(on, np.flatnonzero(np.diff(on) > 3) + 1)
    long_ = [r for r in runs if len(r) >= 45 and (tall[r] <= 7).mean() >= 0.93]
    return int(each.sum()) - sum(int(each[r].sum()) for r in long_)


def _some(ink):
    """Is there any writing in a box? A faint thin digit has few dots, but it's still as tall as one."""
    dots = _dots(ink)
    return dots >= INK or dots >= 12 and int(ink.any(axis=1).sum()) >= 9


def _through(ink, y, a, b):
    """Does writing go through this cut? It has to carry on well above and well below: the very end of
    something isn't going through."""
    import numpy as np
    if not 7 <= y < ink.shape[0] - 7:
        return False
    above, at, below = (ink[y + s:y + e, a:b].any(axis=0) for s, e in ((-7, -3), (-3, 3), (3, 7)))
    wide = lambda v: np.convolve(v, np.ones(7, int), "same") > 0         # noqa: E731
    return bool((at & wide(above) & wide(below)).any())


class Rows:
    """columns: the ones with writing. places: where each cut between rows is in each of those columns.
    full: which spaces between two cuts have writing in them, and ink: which columns it's in, for each.
    cost: how much writing each cut crosses."""

    def __init__(self, columns, places, full, ink, cost):
        self.columns, self.places, self.full, self.ink, self.cost = columns, places, full, ink, cost


SIMPLE = 60             # a table with no more filled boxes than this, one row to a line, is read whole
INK = 20                # dots of it: less is a speck. A thin typed digit can have under 35


def _join(ink, spots, places, cost, h0):
    """Put a tall or slanted number back together when a cut went through it, and a name with its numbers
    when they're at slightly different heights. Changes places and cost."""
    import numpy as np
    many = len(spots)

    def has(k):
        return [c for c, (a, b) in enumerate(spots) if _dots(ink[places[k][c]:places[k + 1][c], a:b]) >= INK]

    def through(k, c):
        return _through(ink, places[k][c], *spots[c])

    def size(k, e):
        """How tall the writing is between two cuts."""
        top, low = [], []
        for c, (a, b) in enumerate(spots):
            on = np.flatnonzero(ink[places[k][c]:places[e][c], a:b].sum(axis=1) > 1)
            if len(on):
                top.append(places[k][c] + int(on[0]))
                low.append(places[k][c] + int(on[-1]))
        return (max(low) - min(top)) / h0 if top else 0
    k = 0
    while k < len(places) - 1:
        mine = has(k)
        if mine and len(mine) < many:
            above = has(k - 1) if k else []
            below = has(k + 1) if k + 2 < len(places) else []
            up = above and all(through(k, c) for c in mine) and size(k - 1, k + 1) < 2.6
            down = below and all(through(k + 1, c) for c in mine) and size(k, k + 2) < 2.6
            # only a name, and the next has everything but one
            alone = below and mine == [0] and 0 not in below and len(below) >= max(2, many - 2) and size(k, k + 2) < 2.2
            # only a name, beside a row with its own name: two rows, unless it's just a sliver
            if mine == [0] and size(k, k + 1) >= 0.45:
                up, down = up and 0 not in above, down and 0 not in below
            # with writing in most columns it's a whole row of its own, however it touches the others, unless
            # the other one is missing most of it (a name a little higher than its numbers)
            if len(mine) > many / 2:
                up = up and 0 not in mine and 0 in above and len(above) <= many / 2
                down = down and 0 not in mine and 0 in below and len(below) <= many / 2
            if up and not (down and len(below) < len(above)):
                del places[k], cost[k]
                k = max(0, k - 1)
                continue
            if down or alone:
                del places[k + 1], cost[k + 1]
                continue
        k += 1


def without_lines(ink, least=40):
    """The writing without long, nearly flat strokes, such as a line drawn under a number."""
    import numpy as np
    thick = ink.copy()
    for d in (1, 2):                # a stroke can slope a little
        thick[d:] |= ink[:-d]
        thick[:-d] |= ink[d:]
    out = ink.copy()
    for y in np.flatnonzero(thick.sum(axis=1) >= least):
        on = np.flatnonzero(thick[y])
        for r in np.split(on, np.flatnonzero(np.diff(on) > 1) + 1):
            if len(r) >= least:
                out[y, r[0]:r[-1] + 1] = False
    return out


def _blank(box, h0):
    """Where there's a blank strip (3 dots or more) between two lines of writing in a box, or None."""
    import numpy as np
    on = np.flatnonzero(box.any(axis=1))
    for k in np.flatnonzero(np.diff(on) > 3)[::-1] if len(on) else ():
        up, down = on[:k + 1], on[k + 1:]
        if min(up[-1] - up[0], down[-1] - down[0]) >= h0 * 0.4 and min(box[up].sum(), box[down].sum()) >= INK:
            return int(up[-1] + down[0] + 1) // 2
    return None


def _part(ink, spots, places, cost, h0):
    """Part two rows that are still in one, but only when it's plain in their numbers. Either
    - nearly every column has a blank strip between them, once lines drawn under numbers are left out; or
    - the numbers touch, they're as tall as two, and the next row has a name but only the ends of numbers,
      and its name is one row below this one's. A tall total looks like this too, but its name is further
      from the next."""
    import numpy as np
    clean = [without_lines(ink[:, a:b]) for a, b in spots]

    def lines(k, c):                # the writing's own top and bottom
        on = np.flatnonzero(clean[c][places[k][c]:places[k + 1][c]].any(axis=1))
        return (places[k][c] + int(on[0]), places[k][c] + int(on[-1]) + 1) if len(on) else (0, 0)
    tall = lambda k, c: lines(k, c)[1] - lines(k, c)[0]          # noqa: E731
    most = len(spots)
    k = 0
    while k < len(places) - 1:
        has = [c for c in range(1, most) if clean[c][places[k][c]:places[k + 1][c]].sum() >= INK and tall(k, c) >= h0 * 0.45]
        at = {c: _blank(clean[c][places[k][c]:places[k + 1][c]], h0) for c in has}
        at = {c: places[k][c] + y for c, y in at.items() if y is not None}
        if len(at) >= 2 and len(at) >= len(has) * 0.8:
            middle = int(np.median(list(at.values())))
            new = [min(places[k + 1][c], max(places[k][c], at.get(c, middle))) for c in range(most)]
            t, e = lines(k, 0)
            lo, hi = int(t + h0 * 0.4), int(e - h0 * 0.4)
            if hi > lo:             # names: where they cross the least, nearest the numbers' own cut
                ys = np.arange(lo, hi)
                new[0] = int(ys[np.argmin(clean[0][ys].sum(axis=1) + np.abs(ys - middle) * 0.5)])
            places.insert(k + 1, new)
            cost.insert(k + 1, float(sum(ink[min(y, len(ink) - 1), a:b].sum() for y, (a, b) in zip(new, spots))))
            k += 2
            continue
        if len(has) >= 3 and k + 2 < len(places) and min(tall(k, c) for c in has) >= h0 * 1.2                 and np.median([tall(k, c) for c in has]) >= h0 * 1.45                 and np.median([tall(k + 1, c) for c in has]) <= h0 * 0.5                 and all(tall(k, c) + tall(k + 1, c) <= h0 * 2.4 for c in has)                 and h0 * 0.3 <= min(tall(k, 0), tall(k + 1, 0)) and max(tall(k, 0), tall(k + 1, 0)) <= h0                 and 0.75 <= (sum(lines(k + 1, 0)) - sum(lines(k, 0))) / 2 / h0 <= 1.15:
            for c in has:
                t, e = lines(k, c)
                e = max(e, lines(k + 1, c)[1])
                ys = np.arange(int(t + (e - t) * 0.35), int(e - (e - t) * 0.35))
                places[k + 1][c] = int(ys[np.argmin(clean[c][ys].sum(axis=1) + np.abs(ys - (t + e) / 2) * 0.5)])
            k += 1
        k += 1


def rows_of(grid):
    """Where every row is. -> Rows, or None when it can't be told."""
    import numpy as np
    has = written(grid)
    columns = [c for c, yes in enumerate(has) if yes]
    if not columns and len(grid.columns) >= 3 and len(grid.rules) >= 8 and head_boxes(grid):
        return Rows([], [], [], {}, [])         # a form that isn't filled in: only its headings are read
    if len(columns) < 2:
        return None
    top, bottom = grid.body[1] + 1 - 12, grid.bottom
    ink = writing(grid, top, bottom)
    each = [np.convolve(ink[:, a:b].sum(axis=1), np.ones(3) / 3, "same").astype(np.float32)
            for a, b in (grid.columns[c] for c in columns)]
    h0, _ = usual_height(each)
    if not h0:
        return None
    one, gap, agree = one_each(grid, ink, top)
    if not agree or 0.65 < one < 0.9:
        return None             # some boxes have more lines of words than others: it can't be told
    if one >= 0.9:
        h0 = max(h0, gap * 0.95)
    down, back = [each[0]], [each[-1]]
    far = max(4, min(14, round(h0 * 0.42)))         # how far a cut can be, up or down, from one column to the next
    for p in each[1:]:
        down.append(spread(down[-1], far) + p)
    for p in each[:-1][::-1]:
        back.append(spread(back[-1], far) + p)
    back = back[::-1]
    m = min(1, len(columns) - 1)
    through = down[m] + back[m] - each[m]
    spots = [(a + 5, b - 5) for a, b in (grid.columns[c] for c in columns)]
    lines = sorted({(a + b) // 2 - top for a, b in grid.rules if a >= grid.body[0] - 2})
    lines = [y for y in lines if 0 <= y < len(through)]
    crossed = sum(_through(ink, y, *s) for y in lines for s in spots)
    clear = one >= 0.9 and len(lines) > 2 and crossed <= len(lines) * len(spots) * 0.02
    if clear:                   # one row to each printed line, and nothing written across the lines
        cut = lines + ([len(through) - 1] if lines[-1] < len(through) - 13 else [])
    else:
        cut = _two_lines(_clear_gaps(bands(through, sum(each), h0), ink), ink, spots, through, h0)

    def trace(y):
        at = {m: y}
        for steps, sums, beside in ((range(m - 1, -1, -1), down, 1), (range(m + 1, len(columns)), back, -1)):
            for c in steps:
                # and in all, so it never slides into the next gap
                ys = np.arange(max(0, at[c + beside] - far, y - far), min(len(each[c]), at[c + beside] + far + 1, y + far + 1))
                at[c] = int(ys[np.argmin(sums[c][ys] + np.abs(ys - at[c + beside]) * 1.6)])
        return [at[c] for c in range(len(columns))]
    places = [trace(y) for y in cut]
    for a, b in zip(places, places[1:]):        # a row never ends above where it starts
        for c in range(len(columns)):
            b[c] = max(a[c], b[c])
    cost = [float(through[y]) for y in cut]
    if not clear:
        _join(ink, spots, places, cost, h0)
        if one < 0.9:
            _part(ink, spots, places, cost, h0)
    full, where, shared = [], {}, set()
    for k in range(len(places) - 1):
        parts = [ink[places[k][c]:places[k + 1][c], a:b] for c, (a, b) in enumerate(spots)]
        if max(map(_dots, parts)) >= 60:
            full.append(k)
            where[k] = [c for c, part in enumerate(parts) if _some(part)]
        shared |= {(k, c) for c in range(len(spots)) if k and _through(ink, places[k][c], *spots[c])}
    layers = any(a > grid.top + 25 for a, _ in grid.part_rules)         # not just the table's own top line
    if one >= 0.9 and not layers and sum(map(len, where.values())) <= SIMPLE:
        return None
    out = Rows(columns, [[y + top for y in p] for p in places], full, where, cost)
    out.shared, out.writing, out.top = shared, ink, top
    return out if full else None


def groups(rows, many=ROWS):
    """The rows a few at a time, parted where a cut crosses the least writing. -> [[row, ...]]"""
    left, out = list(rows.full), []
    while left:
        parts = max(1, round(len(left) / many))
        want = len(left) / parts
        if parts == 1:
            out.append(left)
            break
        reach = max(1, int(want * 0.25))
        tries = range(max(1, int(want) - reach), min(len(left) - 1, int(want) + reach) + 1)
        n = min(tries, key=lambda k: (rows.cost[left[k]] + abs(k - want) * 1.5))
        out.append(left[:n])
        left = left[n:]
    return out


# ---------------------------------------------------------------------------
# what the AI is shown
# ---------------------------------------------------------------------------
def piece(grid, rows, some, only=None):
    """These rows (and only these of the columns with writing, if given) for the AI, with a number beside each row and over each column, thick lines between
    the columns, and every other row shaded. Other rows are painted over."""
    import numpy as np
    from PIL import Image, ImageDraw
    z = grid.zoom
    first, last = rows.places[some[0]], rows.places[some[-1] + 1]
    top, bottom = min(first) - 2, max(last) + 2
    full = np.asarray(grid.im)
    paper = int(np.median(full[round(top * z):round(bottom * z)]))
    line, bar, side = max(4, round(3 * z)), round(34 * z), round(46 * z)
    parts = []
    for c, col in enumerate(rows.columns):
        if only is not None and c not in only:
            continue
        a, b = grid.columns[col]
        part = full[round(top * z):round(bottom * z), round(a * z):round(b * z)].astype(np.int16)
        y = lambda v: max(0, min(part.shape[0], round((v - top) * z)))       # noqa: E731
        part[:y(first[c])] = paper
        part[y(last[c]):] = paper
        for k in some:
            gap = _wide_gap(rows.writing[rows.places[k][c] - rows.top:rows.places[k + 1][c] - rows.top, a:b])
            if gap:             # the words on the left go over to the ones on the right
                s, e = y(rows.places[k][c]), y(rows.places[k + 1][c])
                left, right = round(gap[0] * z), round(gap[1] * z)
                move = right - left - round(GAP * z)
                words = part[s:e, :left].copy()
                part[s:e, :right - round(GAP * z / 2)] = paper
                part[s:e, move:move + left] = words
        for n, k in enumerate(some):
            if n % 2:
                s, e = y(rows.places[k][c]), y(rows.places[k + 1][c])
                part[s:e] = part[s:e] * SHADE // 100
        parts.append(part.astype(np.uint8))
    wide = side + sum(p.shape[1] for p in parts) + line * (len(parts) + 1)
    out = Image.new("L", (wide, parts[0].shape[0] + bar + line * 2), paper)
    d = ImageDraw.Draw(out)
    d.rectangle((0, 0, wide, bar), fill=200)
    d.rectangle((0, 0, side, out.height), fill=200)
    for n, k in enumerate(some, 1):
        y = (rows.places[k][0] + rows.places[k + 1][0]) / 2
        high = min((rows.places[k + 1][0] - rows.places[k][0]) * 0.95, 26)
        _number(d, side / 2, bar + line + (y - top) * z, f"r{n}", max(10, high * z * 0.8))
    x = side
    for n, part in enumerate(parts, 1):
        d.rectangle((x, 0, x + line - 1, out.height), fill=0)
        x += line
        out.paste(Image.fromarray(part), (x, bar + line))
        _number(d, x + part.shape[1] / 2, bar / 2, f"c{n}", bar * 0.8)
        x += part.shape[1]
    d.rectangle((x, 0, x + line - 1, out.height), fill=0)
    d.rectangle((0, bar, wide, bar + line - 1), fill=0)
    return _fit(out)


GAP = 20                # how much of a wide gap between words is left


def _wide_gap(ink):
    """A wide gap between two pieces of writing in one box. -> (where it starts, where it ends), or None"""
    import numpy as np
    on = np.flatnonzero(ink.sum(axis=0) > 0)
    if len(on) < 8:
        return None
    k = int(np.argmax(np.diff(on)))
    left, right = int(on[k]) + 1, int(on[k + 1])
    if right - left < 45 or min(ink[:, :left].sum(), ink[:, right:].sum()) < 40:
        return None
    return left, right


SHADE = 86              # how light a shaded row is, out of 100


def outside(grid):
    """The parts of the page above and below the table that have writing. -> [(is it above?, picture)]"""
    left, top, right, bottom = grid.edge
    out = []
    for above, a, b in ((True, top, grid.top - 1), (False, grid.bottom + 6, bottom)):
        if b - a < 14:
            continue
        ink = grid.dark[a:b, left + 4:right - 4].copy()
        ink[ink.mean(axis=1) > 0.4] = False             # lines printed right across
        if (ink & (box_sum(ink, 7) >= 7)).sum() > 120:
            z = grid.zoom
            out.append((above, _fit(grid.im.crop((round(left * z), round(a * z), round(right * z), round(b * z))))))
    return out


def _number(d, x, y, text, size):
    from PIL import ImageFont
    d.text((x, y), text, fill=0, font=ImageFont.load_default(round(size)), anchor="mm")


def _fit(im):
    from PIL import Image
    k = min(BIG / im.width, 2200 / im.height, (2_600_000 / (im.width * im.height)) ** 0.5, 1.6)
    return im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.Resampling.LANCZOS)


def head_boxes(grid):
    """The boxes the headings are in. A line between two columns that starts part way down has one
    box over both. -> [(left, top, right, bottom, its columns, is it an upper one?)], only with writing"""
    top, bottom = grid.top, grid.body[0] - 1
    high = bottom - top
    if high < 12:
        return []
    starts = []             # for each line between two columns: where it starts
    for a, b in grid.xs[1:-1]:
        part = grid.dark[top:bottom, max(0, a - 2):b + 3].any(axis=1)
        miss, y = 0, len(part) - 1
        while y >= 0 and miss <= 10:
            miss = 0 if part[y] else miss + 1
            y -= 1
        starts.append(top + y + 1 + miss)
    out, k, many = [], 0, len(grid.columns)
    while k < many:
        e = k
        while e < many - 1 and starts[e] - top > high * 0.3:
            e += 1
        if e > k:
            low = min(starts[k:e])
            # words over the line can touch it, so it's the line across them when there is one
            near = [(a + b) // 2 for a, b in grid.part_rules if top + high * 0.3 < a and low - 8 <= a <= bottom - 10]
            low = near[0] if near and near[0] - low < high * 0.35 else low
            out.append((grid.columns[k][0], top, grid.columns[e][1], low - 3, list(range(k, e + 1)), True))
            out += [(grid.columns[c][0], low - 2, grid.columns[c][1], bottom, [c], False) for c in range(k, e + 1)]
        else:
            out.append((grid.columns[k][0], top, grid.columns[k][1], bottom, [k], False))
        k = e + 1
    return [box for box in out if _head_ink(grid, *box[:4]).sum() > 60]


def _head_ink(grid, a, t, b, e):
    """The writing in one of the headings' boxes, without specks or lines printed across it."""
    import numpy as np
    ink = grid.dark[t + 2:e - 1, a + 4:b - 4].copy()
    if not ink.size:
        return np.zeros((1, 1), bool)
    across = np.flatnonzero(ink.mean(axis=1) > 0.5)
    for y in across:
        ink[max(0, y - 2):y + 3] = False
    return ink & (box_sum(ink, 7) >= 7)


def _close_up(im, ys, top, z):
    """Take out most of any big blank space between lines of writing, so a heading looks like one."""
    from PIL import Image
    if not ys:
        return im
    keep, last = [], 0
    for up, down in zip(ys, ys[1:]):
        if down - up > 34:
            s, e = round((up + 10 - top) * z), round((down - 10 - top) * z)
            if 0 < s < e < im.height:
                keep.append((last, s))
                last = e
    keep.append((last, im.height))
    out, y = Image.new("L", (im.width, sum(e - s for s, e in keep)), 255), 0
    for s, e in keep:
        out.paste(im.crop((0, s, im.width, e)), (0, y))
        y += e - s
    return out


def heads_picture(grid, boxes):
    """Each box with headings in it, one under another, with a letter beside it."""
    from PIL import Image, ImageDraw
    z, side, gap = grid.zoom, round(60 * grid.zoom), round(6 * grid.zoom)
    parts = []
    for a, t, b, e, _, _ in boxes:
        ys, t0 = [y for y, v in enumerate(_head_ink(grid, a, t, b, e).sum(axis=1)) if v > 1], t + 2
        t, e = (max(t, t + 2 + ys[0] - 12), min(e, t + 2 + ys[-1] + 12)) if ys else (t, e)
        # a little past its sides: words can run over the line
        part = grid.im.crop((max(0, round((a - 7) * z)), round(t * z), round((b + 7) * z), round(e * z)))
        parts.append(_close_up(part, [(y0 + a0) for y0, a0 in ((v, t0) for v in ys)], t, z))
    out = Image.new("L", (side + max(p.width for p in parts), sum(p.height + gap for p in parts) + gap), 255)
    d, y = ImageDraw.Draw(out), gap
    d.rectangle((0, 0, side - 4, out.height), fill=200)
    for n, p in enumerate(parts):
        d.rectangle((0, y - gap, out.width, y - 1), fill=0)
        out.paste(p, (side, y))
        _number(d, side / 2, y + p.height / 2, _letter(n), min(p.height * 0.9, side * 0.6))
        y += p.height + gap
    d.rectangle((0, y - gap, out.width, y - 1), fill=0)
    return _fit(out) if out.width * 1.6 > BIG else out


# ---------------------------------------------------------------------------
# what the AI says
# ---------------------------------------------------------------------------
SHORT_FIRST = True
ROOM_LEAST = 6144
SHORT_MISSED = []       # (rows, whole, cut short, misplaced) each time the short way wasn't used (for the tests)


def room(picture, boxes):
    """How much room the AI needs: for the picture, what it's asked, and its answer. More than it needs
    doesn't all fit on an 8 GB graphics card, which makes it a third slower. -> (all of it, the answer).
    boxes of 1000 or more is the short way (short_form): the boxes, plus 1000 times how many columns."""
    if boxes >= 1000:           # the short way: boxes + 1000 x how many columns
        wide, boxes = divmod(boxes, 1000)
        answer = 250 + boxes * 7 + 60 * (boxes // max(1, wide) + 1)
    else:
        answer = 350 + boxes * 16
    total = picture.width * picture.height // 1000 + 900 + answer
    # one size for every question on a page: a change of size loads the AI again (10-25 s each time)
    return next((n for n in (ROOM_LEAST, 8192, 10240) if n >= total), 12288), answer


def _one(said):
    return " ".join(str(said if said is not None else "").split())


def _parts(raw):
    """{"r1": {...}, ...}, even from an answer that was cut short. -> (what there is, whole)"""
    try:
        d = json.loads(raw)
        return (d, True) if isinstance(d, dict) else ({}, False)
    except ValueError:
        pass
    out, at, dec = {}, raw.find("{") + 1, json.JSONDecoder()
    while at > 0:
        at = raw.find('"', at)
        if at < 0:
            break
        try:
            name, at = dec.raw_decode(raw, at)
            at = raw.index(":", at) + 1
            while raw[at:at + 1].isspace():
                at += 1
            out[name], at = dec.raw_decode(raw, at)
        except (ValueError, TypeError):
            break
    return out, False


def rows_from(raw, ink, columns):
    """ink: which columns have writing, for each row. The others are always empty, whatever it says.
    -> ([[box, ...] for each row], whole)"""
    d, whole = _parts(raw)
    out = []
    for r, has in enumerate(ink, 1):
        row = d.get(f"r{r}")
        whole = whole and (isinstance(row, dict) or not has)
        row = row if isinstance(row, dict) else {}
        out.append([_one(row.get(f"c{c + 1}")) if c in has else "" for c in range(columns)])
    return out, whole


def from_bars(got):
    """Were the bars' labels given as if they were on the page? Then everything after them is a column out.
    (A first column that really counts 1, 2, 3 looks like this too: it's only read again.)"""
    labels = sum(bool(re.fullmatch(r"[rc]\d+", words)) for row in got for words in row)
    counts = sum(row[0].strip(". ") == str(n) for n, row in enumerate(got, 1) if row)
    first = bool(got and got[0]) and got[0][0].strip(". ") == "1"
    return labels >= max(2, len(got) / 3) or len(got) >= 5 and first and counts >= len(got) - 1


def read_rows(grid, rows, some, ask, only=None):
    """Read these rows (only these of the columns with writing, if given). The AI can get stuck, say on a
    word that's crossed out, and Ollama stops it. Then it's asked another way, and then for fewer rows at
    once. -> ([[box, ...] for each row], whole)"""
    use = list(range(len(rows.columns))) if only is None else list(only)
    ink = [[n for n, c in enumerate(use) if c in rows.ink.get(k, ())] for k in some]
    if not any(ink):
        return [[""] * len(use) for _ in some], True
    picture = piece(grid, rows, some, only)
    best = None
    if SHORT_FIRST and len(use) > 1:      # names stay keyed: short, some were left out
        said, short = ask(ONE if len(use) == 1 else SHORT, picture, short_form(ink, len(use)),
                          sum(map(len, ink)) + 1000 * len(use))
        got, whole, misplaced = rows_short(said, ink, len(use))
        if whole and not short and not misplaced and (len(some) < 8 or not from_bars(got)):
            return got, True
        SHORT_MISSED.append((len(some), whole, short, misplaced))
    for asked in (ink, [list(range(len(use)))] * len(some)):
        said, short = ask(BODY, picture, body_form(asked), sum(map(len, asked)))
        got, whole = rows_from(said, ink, len(use))
        if whole and not short:
            if len(some) < 8 or not from_bars(got):
                return got, True
            best = got
            break
        if best is None or sum(map(any, got)) > sum(map(any, best)):
            best = got
    if len(some) >= 4:
        half = len(some) // 2
        first, one = read_rows(grid, rows, some[:half], ask, only)
        last, two = read_rows(grid, rows, some[half:], ask, only)
        return first + last, one and two
    return best, False


TOTAL = re.compile(r"(?:grand |sub)?totals?\W*|t\W?|sum\W*", re.I)
NUMBER = re.compile(r"[$]?\s?\d{1,3}(?:,\d{3})+(?:\.\d\d)?|[$]?\s?\d+(?:\.\d\d)?")


def number(words):
    """What a box's number is worth, in hundredths, or None when it isn't just a number."""
    words = words.strip()
    if not NUMBER.fullmatch(words):
        return None
    whole, _, part = words.lstrip("$ ").replace(",", "").partition(".")
    return int(whole) * 100 + int(part or 0)


def total_rows(rows):
    """Which rows are totals: the ones that say so."""
    out = []
    for n, row in enumerate(rows):
        said = [c for c in row if c and number(c) is None]
        if said and any(TOTAL.fullmatch(c) for c in said) and sum(number(c) is not None for c in row) >= 2:
            out.append(n)
    return out


def sums(rows):
    """Check every column against its totals. This only ever points out what doesn't add up; nothing may
    change a number to make a total right. A second look that could change one number was tried on
    2026-11-30, and one of its three changes was wrong: it hid a real mistake, which nothing showed. -> (how many add up, [(the first row it adds, the total's row,
    column, what it adds up to, what the total says)] for those that don't). (0, []) when the totals on this page
    aren't made this way, so nothing that's right is ever called wrong."""
    good, bad, start = 0, [], 0
    for n in total_rows(rows):
        for c, said in enumerate(rows[n]):
            want = number(said)
            parts = [number(r[c]) for r in rows[start:n] if r[c]]
            if want is None or len(parts) < 1:
                continue
            if None in parts:           # something that isn't a number: it can't be added
                if any(p is not None for p in parts):
                    bad.append((start, n, c, None, want))
                continue
            if sum(parts) == want:
                good += 1
            else:
                bad.append((start, n, c, sum(parts), want))
        start = n + 1
    # a page whose totals really are totals has most of them add up, even with a few numbers misread
    return (good, bad) if good >= 2 and good >= len(bad) else (0, [])


def sums_say(rows, most=3):
    """What to tell someone about the totals that don't add up, or ""."""
    _, bad = sums(rows)
    name = lambda r: next((c for c in r if c and number(c) is None), "")         # noqa: E731
    plain = lambda v: f"{v // 100:,}" + (f".{v % 100:02}" if v % 100 else "")        # noqa: E731
    out = []
    for start, end, c, adds, want in bad[:most]:
        where = f"column {c + 1}" + (f", from \u201c{name(rows[start])}\u201d to \u201c{name(rows[end])}\u201d" if name(rows[start]) else "")
        out.append(f"Check {where}: " + ("one of them isn't a number." if adds is None else
                                         f"they add up to {plain(adds)}, but the total says {plain(want)}."))
    if len(bad) > most:
        out.append(f"{len(bad) - most} more don't add up.")
    return " ".join(out)


def first_is_heads(rows):
    """Are the headings written in the first row? It's words with no numbers, over at least two columns
    that are mostly numbers."""
    if len(rows) < 4 or any(re.search(r"\d", c) for c in rows[0]):
        return False
    over = 0
    for c, words in enumerate(rows[0]):
        below = [r[c] for r in rows[1:] if r[c]]
        if below and not words:
            return False
        over += bool(below) and sum(number(v) is not None for v in below) >= len(below) * 0.7
    return over >= 2


def settle(rows, got, some):
    """Numbers written across two rows are kept once, with the rest of their row; a smudge read as a
    copy of the number beside it is left out. Changes got."""
    values = lambda r, but=None: sum(number(v) is not None for k, v in enumerate(r) if k != but)        # noqa: E731
    for n in range(len(some) - 1):
        a, b = got[n], got[n + 1]
        if some[n + 1] != some[n] + 1:
            continue
        for c in range(len(a)):
            one, two = number(a[c]) is not None, number(b[c]) is not None
            if one and two and a[c] == b[c]:
                # given in both: only for the one with other numbers
                if not values(a, c) and values(b, c):
                    a[c] = ""
                elif not values(b, c) and values(a, c):
                    b[c] = ""
            elif one and not b[c] and c in rows.ink[some[n + 1]] and not values(a, c) and values(b, c) >= 2:
                a[c], b[c] = "", a[c]       # its row has its other numbers, and the rest of this one
            elif two and not a[c] and c in rows.ink[some[n]] and not values(b, c) and values(a, c) >= 2:
                a[c], b[c] = b[c], ""
    for n, r in enumerate(got):
        said = [v for v in r if v]
        if len(said) == 1 and number(said[0]) is not None:
            beside = [k for k in (n - 1, n + 1) if 0 <= k < len(got)]
            c = r.index(said[0])
            # on its own with no name, beside a row where that's the only thing missing: it's that row's
            gaps = [k for k in beside if abs(some[k] - some[n]) == 1 and c and len(r) >= 4
                    and [x for x, v in enumerate(got[k]) if not v] == [c]]
            if any(said[0] in got[k] for k in beside):
                r[:] = [""] * len(r)
            elif len(gaps) == 1:
                got[gaps[0]][c] = said[0]
                r[:] = [""] * len(r)
    return got


def steps_for(rows, parts):
    """What to read, in order: [(which columns, which rows)]. The first column is read by itself. Read
    along with the numbers, a name such as "SMITH 1" could lose its 1, or the 1 could be given as the
    next column, which moved all the rest along. All the names come first: they need less room, and
    the AI is loaded again whenever that changes."""
    columns = list(range(len(rows.columns)))
    each = [columns[:1], columns[1:]] if len(columns) >= 3 else [columns]
    return [(only, some) for only in each for some in parts]


def read(grid, rows, ask, say=lambda f, m: None, stop=lambda: False, many=ROWS):
    """Read the table. ask(what to ask, the picture, the form, how many boxes there are) -> (the answer,
    was it cut short?). -> (headings, or [] when there aren't any; rows; whole)"""
    wide, parts = len(grid.columns), groups(rows, many)
    boxes = head_boxes(grid)
    heads, out, whole, found = [""] * wide, [], True, []
    if boxes:
        say(0.0, "headings")
        said, _ = ask(HEADS, heads_picture(grid, boxes), heads_form(len(boxes)), len(boxes) * 2)
        d, done = _parts(said)
        whole = whole and done
        for upper in (True, False):
            for n, (*_, cols, up) in enumerate(boxes):
                words = _one(d.get(_letter(n)))
                for c in cols if up == upper and words else ():
                    heads[c] = f"{heads[c]}: {words}" if heads[c] else words
    steps = steps_for(rows, parts)
    read_ = {k: [] for some in parts for k in some}
    for n, (only, some) in enumerate(steps, 1):
        if stop():
            return heads, out, False
        say(n / (len(steps) + 1), f"part {n} of {len(steps)}")
        got, done = read_rows(grid, rows, some, ask, only)
        whole = whole and done
        for k, r in zip(some, got):
            read_[k] += r
    found = list(read_.items())
    settle(rows, [r for _, r in found], [k for k, _ in found])
    found = [(k, r) for k, r in found if any(r)]
    for _, r in found:
        row = [""] * wide
        for c, words in zip(rows.columns, r):
            row[c] = words
        out.append(row)
    if not any(heads) and first_is_heads(out):
        heads = out.pop(0)
    return (heads if any(heads) else []), out, whole
