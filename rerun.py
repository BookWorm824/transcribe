# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: read a page again without losing anything (the owner, 2026-11-30: "have it where I can rerun
something without it losing what it has already done, it will just add to it (it can verify the info as
it goes").

merge() compares what's there with a new reading. What's there always stays:
- a line the new reading agrees with is checked
- a line that was missed is added, in its place (and an empty table box, or a spot marked [?], is filled)
- where they differ, the person chooses; nothing changes until they do
- a line the new reading didn't find is only pointed out
`seen` is every line an AI has read on the page. With it, a line the person took out isn't put back, and
a correction of theirs isn't questioned when the AI makes the same mistake again."""
import re
from difflib import SequenceMatcher

import documents
import layouts

ALIKE = 0.75            # how alike two lines must be to be the same one, read differently
CONTAINED = 0.8         # how much of a line is found in others when it's a paragraph split another way
PARTLY = 0.35           # ... and when it might be, so they're asked
_NUMBER = re.compile(r"[$\u00a3\u20ac]? ?\d[\d.,/ ]* ?%?")
_WORD = re.compile(r"[^\W_]+(?:[.,:/'’-][^\W_]+)*|[$£€%]")


def bare(text):
    """A line's words only: capitals, punctuation, bold and spacing don't make two lines different.
    A row's boxes stay apart."""
    text = documents.plain(text).replace("’", "'").replace("⁄", "/")
    return "|".join(" ".join(_WORD.findall(part.lower())) for part in text.split("\t")).rstrip("|")


def _key(style, text):
    """What a line is compared by. A picture is compared by its place instead (_overlap)."""
    if style == "pic":
        return "pic:" + text.partition("\t")[0]
    if style in documents.ROWS:
        return "row:" + bare(text)
    return bare(text).replace("|", " ").strip()


def keys(lines):
    """Every line's key, for `seen`."""
    return {k for k in (_key(s, t) for s, t in lines) if k and k != "row:"}


def _group(style):
    return "row" if style in documents.ROWS else "pic" if style == "pic" else "text"


def _alike(a, b):
    """0 to 1. Short lines are compared letter by letter; numbered ones must have the same number."""
    if a == b:
        return 1.0
    x, y = a.split(), b.split()
    if max(len(x), len(y)) <= 3:
        score = SequenceMatcher(None, a, b, False).ratio()
        return score if score >= 0.7 else 0.0       # "61 psi" and "64 psi"
    m = SequenceMatcher(None, x, y, False)
    if m.real_quick_ratio() < ALIKE * 0.8 or m.quick_ratio() < ALIKE * 0.8:
        score = 0.0
    else:
        score = m.ratio()
    # a word or two misread in a short line, or one that only got longer
    if score < ALIKE:
        score = max(score, SequenceMatcher(None, a, b, False).ratio() - 0.1) if max(len(x), len(y)) <= 12 else score
        small = min(len(x), len(y))
        if small >= 4 and _in_order(x, y) + _in_order(y, x) >= 1 and small / max(len(x), len(y)) >= 0.4:
            score = max(score, ALIKE)
    if x[0] != y[0] and x[0][:1].isdigit() and y[0][:1].isdigit():
        score *= 0.7
    return score


def _tiny(key, group):
    """A line of text with one short word or number: a page number, say, or someone's initials."""
    return group == "text" and 0 < len(key) <= 4 and " " not in key


def _in_order(small, big):
    """Are all of small's words in big, in order?"""
    it = iter(big)
    return all(w in it for w in small)


def _piece_of(small, big):
    """Is small one unbroken piece of big?"""
    return any(big[k:k + len(small)] == small for k in range(len(big) - len(small) + 1))


def _overlap(a, b):
    """How much of the smaller picture is inside the other."""
    a, b = documents.box_of(a)[0], documents.box_of(b)[0]
    if not a or not b:
        return 0.0
    wide, high = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if wide <= 0 or high <= 0:
        return 0.0
    return wide * high / max(1, min((x[2] - x[0]) * (x[3] - x[1]) for x in (a, b)))


def _rows_alike(a, b):
    """Two rows with the same number of boxes: how alike their filled boxes are (one near miss counts
    half: a word or number misread), or 0 when they're more likely two different rows."""
    x, y = [bare(c) for c in a.split("\t")], [bare(c) for c in b.split("\t")]
    if len(x) != len(y):
        return 0.0
    both = [(p, q) for p, q in zip(x, y) if p and q]
    same = sum(p == q for p, q in both)
    near = sum(p != q and (bool(_NUMBER.fullmatch(p) and _NUMBER.fullmatch(q)) or
                           SequenceMatcher(None, p, q, False).ratio() >= 0.6) for p, q in both)
    score = (same + near / 2) / len(both) if both else 0.0
    return score if score > 0.5 else 0.0


class Merged:
    """lines: what's there now; added: the words of each new (or filled) line; differ: [{"mine", "new",
    "style"}], for them to choose ("mine" is "" for a line that may be missing, with "after": the line it
    would follow, or None); lost: lines not found this time; same: how many were checked."""

    def __init__(self):
        self.lines, self.added, self.differ, self.lost, self.same = [], [], [], [], 0


def merge(old, new, seen=(), kept=(), whole=True):
    """old, new: lines as [(style, words)]. kept: pairs they've already chosen between. whole: the new
    reading covered all of the page (so a line it didn't find is worth pointing out). -> Merged"""
    seen, kept, out = set(seen), {tuple(x) for x in kept}, Merged()
    O, N = [_key(s, t) for s, t in old], [_key(s, t) for s, t in new]
    og, ng = [_group(s) for s, _ in old], [_group(s) for s, _ in new]
    pair, taken, found = {}, set(), set()           # new line -> old line; old lines paired; old lines found

    # 1. exactly the same words, the nearest in order first
    where = {}
    for j, k in enumerate(O):
        if k and og[j] != "pic":
            where.setdefault((og[j], k), []).append(j)
    last = -1
    for i, k in enumerate(N):
        free = [j for j in where.get((ng[i], k), ()) if j not in taken] if k else []
        if free:
            j = next((x for x in free if x > last), free[0])
            pair[i], last = j, j
            taken.add(j)
    exact = set(taken)

    # 2. the same line read differently: the most alike first
    maybe = []
    for i in range(len(new)):
        if i in pair or not N[i]:
            continue
        for j in range(len(old)):
            if j in taken or not O[j] or og[j] != ng[i]:
                continue
            if ng[i] == "pic":
                score = _overlap(old[j][1], new[i][1])
                good = score >= 0.5
            elif ng[i] == "row":
                score = _rows_alike(old[j][1], new[i][1])
                good = score > 0
            else:
                score = _alike(O[j], N[i])
                good = score >= (0.7 if max(len(O[j].split()), len(N[i].split())) <= 3 else ALIKE)
            if good:
                maybe.append((-score, abs(i / max(1, len(new)) - j / max(1, len(old))), i, j))
    for _, _, i, j in sorted(maybe):
        if i not in pair and j not in taken:
            pair[i] = j
            taken.add(j)
    # a page number or initials misread ("5" as "S") are too short to look alike. When each reading has
    # just one such line the other doesn't, and both are in the same place, they're the same line.
    for i in range(len(new)):
        if i in pair or not _tiny(N[i], ng[i]):
            continue
        a, b = i - 1, i + 1
        while a >= 0 and a not in pair:
            a -= 1
        while b < len(new) and b not in pair:
            b += 1
        theirs = [k for k in range(a + 1, b) if _tiny(N[k], ng[k])]
        mine = [j for j in range(pair.get(a, -1) + 1, pair.get(b, len(old)))
                if j not in taken and _tiny(O[j], og[j])]
        if len(theirs) == len(mine) == 1:
            if N[i] in seen:
                found.add(mine[0])      # asked about, corrected or taken out before: don't ask again
            else:
                pair[i] = mine[0]
                taken.add(mine[0])
    # one chart read as two pieces of itself
    for i in range(len(new)):
        if ng[i] == "pic" and i not in pair:
            for j in range(len(old)):
                if og[j] == "pic" and _overlap(old[j][1], new[i][1]) >= 0.6:
                    pair[i] = j
                    break
    found |= set(pair.values())

    # 3. what's left may be a paragraph (or row) split or joined another way. Lines that already have
    # a whole line of their own aren't looked in: pages of small print repeat whole sentences.
    settled = exact | {j for i, j in pair.items() if og[j] == "text" and min(
        len(O[j].split()), len(N[i].split())) >= 0.8 * max(len(O[j].split()), len(N[i].split()))}
    stream = [(w, j) for j, k in enumerate(O) if j not in settled and og[j] != "pic"
              for w in k.removeprefix("row:").replace("|", " ").split()]
    words, near = [w for w, _ in stream], {}
    ask = set()
    for i in range(len(new)):
        if i in pair or not N[i] or ng[i] == "pic":
            continue
        mine = N[i].removeprefix("row:").replace("|", " ").split()
        if not mine or not words:
            continue
        if len(mine) < 4:               # too short to tell unless it starts or ends a line
            j = next((j for j in dict.fromkeys(j for _, j in stream)
                      if (lambda k: k != mine and (k[:len(mine)] == mine or k[-len(mine):] == mine))(
                          O[j].removeprefix("row:").replace("|", " ").split())), None)
            if j is not None:
                near[i] = j
            continue
        blocks = [b for b in SequenceMatcher(None, words, mine, False).get_matching_blocks()
                  if b.size >= min(3, len(mine))]
        share = sum(b.size for b in blocks) / len(mine)
        if share >= PARTLY:
            j = stream[blocks[-1].a + blocks[-1].size - 1][1]
            near[i] = j
            if share < CONTAINED:
                ask.add(i)
            for b in blocks:            # an old line most of which turned up has been found
                for k in {stream[x][1] for x in range(b.a, b.a + b.size)}:
                    total = sum(1 for _, x in stream if x == k)
                    got = sum(1 for x in range(b.a, b.a + b.size) if stream[x][1] == k)
                    if got * 2 >= total:
                        found.add(k)

    def joined(extra, j):
        """Are these extra words another old line, joined on to this one?"""
        for k, key in enumerate(O):
            if k == j or og[k] != "text" or not key:
                continue
            other = key.split()
            if other == extra or (len(extra) >= 4 and sum(b.size for b in SequenceMatcher(
                    None, extra, other, False).get_matching_blocks()) >= 0.6 * len(extra)):
                found.add(k)
                return True
        return False

    # what becomes of each old line that was read differently
    now = list(old)
    for i, j in sorted(pair.items()):
        style, mine = old[j]
        theirs, edited = new[i][1], O[j] not in seen
        if O[j] == N[i] or og[j] == "pic":
            out.same += 1
            continue
        if (O[j], N[i]) in kept or (edited and N[i] in seen):
            out.same += 1               # they chose theirs, or corrected this very reading
            continue
        if og[j] == "row":
            a, b = mine.split("\t"), theirs.split("\t")
            fill = [x or y for x, y in zip(a, b)]
            clash = any(x and y and bare(x) != bare(y) for x, y in zip(a, b))
            if fill != a and not edited:
                now[j] = (style, "\t".join(fill))
                out.added.append(now[j][1])
            if clash:
                out.differ.append({"mine": now[j][1], "new": "\t".join(y or x for x, y in zip(a, b)), "style": style})
            elif fill != a and edited:
                out.differ.append({"mine": mine, "new": "\t".join(fill), "style": style})
            else:
                out.same += 1
            continue
        a, b = O[j].split(), N[i].split()
        if _piece_of(b, a) and len(b) >= 3 or ("[?]" in theirs and "[?]" not in mine and _in_order(b, a)):
            out.same += 1               # only part of the line this time, or a worse look at it
        elif joined([w for op, _, _, p, q in SequenceMatcher(None, a, b, False).get_opcodes()
                     if op in ("insert", "replace") for w in b[p:q]], j):
            out.same += 1               # two of these lines, read as one
        elif not edited and _in_order(a, b):
            now[j] = (style, theirs)    # every word that was there, and more
            out.added.append(theirs)
        else:
            out.differ.append({"mine": mine, "new": theirs, "style": style})

    here = set(O)
    gone = [k for k in seen if k not in here]       # read before, and not there now: taken out or corrected

    def taken_out(i):
        if N[i] in seen:
            return True
        if ng[i] == "pic":
            return any(k.startswith("pic:") and _overlap(k[4:] + "\t", new[i][1]) >= 0.5 for k in gone)
        if ng[i] == "row":
            return any(k.startswith("row:") and _rows_alike(k[4:].replace("|", "\t"), new[i][1]) >= 0.9 for k in gone)
        mine = N[i].split()
        return len(mine) >= 3 and any(_piece_of(mine, k.split()) or _alike(N[i], k) >= 0.9
                                      for k in gone if not k.startswith(("row:", "pic:")))

    # what's missing goes where the new reading has it
    after, before, anchor = {}, [], None
    for i, (style, text) in enumerate(new):
        if i in pair:
            anchor = pair[i]
            continue
        if not N[i] or N[i] == "row:":
            continue
        if i in near and i not in ask:
            anchor = near[i]
            out.same += 1
            continue
        if taken_out(i):
            continue
        if i in near:
            out.differ.append({"mine": "", "new": text, "style": style, "after": now[near[i]][1]})
            anchor = near[i]
            continue
        if anchor is None:
            before.append((i, style, text))
        else:
            after.setdefault(anchor, []).append((i, style, text))
        out.added.append(text)
    first = min(pair.values(), default=None)
    # lines missed at the very start go just before the first line that both have
    if before and first is None:
        after.setdefault(len(old) - 1, [])[:0] = before
        before = []
    back = {j: i for i, j in pair.items()}
    for j, (style, text) in enumerate(now):
        if j == first:
            out.lines += [(s, t) for _, s, t in before]
            # a missed row above a table's first row joins that table
            if before and before[-1][1] in documents.ROWS and style == "t1" and new[back[j]][0] == "tr":
                style = "tr"
        elif j and after.get(j - 1) and j in back and style == "t1" and new[back[j]][0] == "tr" and \
                after[j - 1][-1][1] in documents.ROWS:
            style = "tr"
        out.lines.append((style, text))
        for _, s, t in after.get(j, ()):
            out.lines.append((s, t))
    if not old:
        out.lines = list(new) if not seen else [(s, t) for _, s, t in after.get(-1, ())]
        out.added = [t for _, t in out.lines]
    if whole and new:
        theirs = [k.removeprefix("row:").replace("|", " ").split() for k, g in zip(N, ng) if g != "pic"]
        for j, (style, text) in enumerate(old):
            mine = O[j].removeprefix("row:").replace("|", " ").split()
            if len(mine) >= 3 and any(_piece_of(mine, t) for t in theirs):
                continue                # joined on to another line this time
            if O[j] and O[j] != "row:" and O[j] in seen and j not in found and og[j] != "pic" and \
                    (O[j], "") not in kept:
                out.lost.append(text)
    return out


# ---------------------------------------------------------------------------
# each kind of page
# ---------------------------------------------------------------------------
def text_lines(text):
    return [("p", ln) for ln in text.split("\n")]


def table_lines(t):
    if not t:
        return []
    out = [("title", t["title"])] if t["title"] else []
    out += [("tr" if n else "th" if t["heads"] else "t1", "\t".join(r)) for n, r in enumerate(t["rows"])]
    return out + [("note", x) for x in t["notes"].split("\n") if x]


def lines_table(lines):
    """table_lines, put back. Anything that isn't a row goes with the other words: nothing is dropped."""
    title, rows, notes, heads = "", [], [], False
    for style, text in lines:
        if style in documents.ROWS:
            heads = heads or (not rows and style == "th")
            rows.append(text.split("\t"))
        elif style == "title" and not title and not rows:
            title = text
        elif text:
            notes.append(text)
    return layouts.clean_table({"title": title, "heads": heads, "rows": rows, "notes": "\n".join(notes)})


def recipe_lines(recipes):
    """One flat list of every recipe's lines, for `seen`."""
    out = []
    for r in recipes:
        out += [("p", r[k]) for k in ("title", "from", "makes", "link") if r[k]]
        out += [("tr", f"{a}\t{i}") for a, i in r["ingredients"]] + [("p", s) for s in r["steps"]]
        out += [("p", s) for s in r["notes"].split("\n") if s]
    return out


def only_the_difference(mine, new, around=6):
    """The two readings, cut down to where they differ with a few words on each side, so a wrong number
    in a long paragraph is easy to see. -> (mine, new)"""
    show = lambda s: documents.plain(s).replace("\t", "  |  ")         # noqa: E731
    a, b = show(mine).split(" "), show(new).split(" ")
    ops = [o for o in SequenceMatcher(None, a, b, False).get_opcodes() if o[0] != "equal"]
    if not ops or not mine:
        return show(mine), show(new)
    out = []
    for words, first, last in ((a, ops[0][1], ops[-1][2]), (b, ops[0][3], ops[-1][4])):
        x, y = max(0, first - around), min(len(words), last + around)
        out.append(("\u2026 " if x else "") + " ".join(words[x:y]) + (" \u2026" if y < len(words) else ""))
    return tuple(out)


def lost_choice(text):
    """How a line they've said to keep (one of Merged.lost) is remembered, for `kept`."""
    return [[k, ""] for k in {_key("p", text), _key("tr", text)}]


def choice(d):
    """How a difference they've chosen on (one of Merged.differ) is remembered, for `kept`."""
    style = "tr" if d["style"] == "ingredients" else d["style"]
    return [_key(style, d["mine"]), _key(style, d["new"])]


def _recipes_alike(a, b):
    x, y = bare(a["title"]), bare(b["title"])
    if x and y and _alike(x, y) >= 0.7:
        return 1.0
    p, q = {bare(i) for _, i in a["ingredients"]}, {bare(i) for _, i in b["ingredients"]}
    return len(p & q) / max(1, min(len(p), len(q))) if p and q and not (x and y) else (
        len(p & q) / max(len(p), len(q)) if p and q else 0.0)


def merge_recipes(old, new, seen=(), kept=(), whole=True):
    """The same, for recipes (layouts recipes): part by part, so nothing moves from one to another.
    -> (the recipes, a Merged without its lines)"""
    out, total, used, seen = [], Merged(), set(), set(seen)
    for a in old:
        best = max(((_recipes_alike(a, b), -n) for n, b in enumerate(new) if n not in used), default=(0, 0))
        if best[0] < 0.5 and not (len(old) == len(new) == 1):
            out.append(a)
            if whole:
                total.lost += [a["title"]] if a["title"] and bare(a["title"]) in seen else []
            continue
        b = new[-best[1]]
        used.add(-best[1])
        got = dict(a)
        for k in ("title", "from", "makes", "link"):
            x, y = bare(a[k]), bare(b[k])
            if not y or y == x:
                total.same += bool(x)
            elif not x:
                if y not in seen:
                    got[k] = b[k]
                    total.added.append(b[k])
            elif (x, y) in {tuple(p) for p in kept} or (x not in seen and y in seen) or k == "link":
                total.same += 1
            else:
                total.differ.append({"mine": a[k], "new": b[k], "style": k})
        for k, to, back in (
                ("ingredients", lambda v: [("tr", f"{x}\t{y}") for x, y in v],
                 lambda ls: [tuple((t.split("\t") + [""])[:2]) for _, t in ls]),
                ("steps", lambda v: [("p", x) for x in v], lambda ls: [t for _, t in ls]),
                ("notes", lambda v: [("p", x) for x in v.split("\n") if x], lambda ls: "\n".join(t for _, t in ls))):
            # an ingredient's amount and name are two boxes of a row
            m = merge(to(a[k]), to(b[k]), seen, kept, whole)
            got[k] = back(m.lines)
            for d in m.differ:
                d["style"] = k
            total.added += m.added
            total.differ += m.differ
            total.lost += m.lost
            total.same += m.same
        out.append(got)
    for n, b in enumerate(new):
        if n not in used and not (b["title"] and bare(b["title"]) in seen) and not (
                recipe_lines([b]) and keys(recipe_lines([b])) <= seen):
            out.append(b)
            total.added += [t for _, t in recipe_lines([b])]
    return out, total
