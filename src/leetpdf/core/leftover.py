# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A doua citire: textul peste care Tesseract sare când pagina are sigle, benzi colorate, poze sau titluri mari.

Literele rămase necitite se găsesc după margini, se leagă în rânduri, iar rândurile se pun curate, negru pe alb,
unul sub altul pe o singură foaie. Aceasta se citește o dată, apoi cuvintele se întorc la locul lor.
Un cuvânt este (x0, y0, x1, y1, text), în pixeli; s = 1 înseamnă 300 dpi.
"""
from __future__ import annotations

import re

import cv2
import numpy as np

VOWELS = set("aeiouyăâîàáèéìíòóùúäöüêôûœãõëïаъоуеиюяыэё")
# Casa, CASA, casa, PowerPoint, LeetPDF, PDFs
_CASE = re.compile(r"U?L{2,}(?:UL+|U{2,})?|U?L|U+|U{2,}s")
_BROKEN = re.compile(r"[^\W\d_]{2}[^\w\s.\-@'’/&]+[^\W\d_]{2}")
MAX_ROWS, MAX_LETTERS = 260, 5000


def plausible(text: str) -> bool:
    """Arată a cuvânt, nu a umbră sau desen citit ca literă?"""
    core = re.sub(r"^\W+|\W+$", "", text)
    if not core or _BROKEN.search(core) or sum(c.isalnum() for c in core) < .7 * len(core):
        return False
    if re.search(r"(.)\1\1\1", core.lower()) and not core.isdigit():
        return False
    for p in re.split(r"[\W\d_]+", core):
        shape = "".join("U" if c.isupper() else "s" if c == "s" and k == len(p) - 1 and p[:-1].isupper() else "L"
                        for k, c in enumerate(p))
        if len(p) > 1 and not _CASE.fullmatch(shape) or len(p) > 4 and not VOWELS & set(p.lower()):
            return False
    return True


def _even(g, w) -> bool:
    """Hârtie sau culoare uniformă sub cuvânt? Pe o poză, prima citire inventează litere din umbre."""
    c = g[max(0, int(w[1])):int(w[3]) + 1, max(0, int(w[0])):int(w[2]) + 1]
    if c.size < 20:
        return False
    thr, _ = cv2.threshold(c, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    up = c > thr
    back = c[up] if up.mean() > .5 else c[~up]
    return np.convolve(np.bincount(back, minlength=256), np.ones(25), "same").max() > .72 * back.size


def trusted(w, g) -> bool:
    """Cuvânt citit bine: text posibil, cu lățime potrivită pentru numărul de litere, pe fond uniform."""
    n, h, wide = len(w[4]), w[3] - w[1], w[2] - w[0]
    fits = .16 * n * h < wide < .85 * n * h if n > 1 else wide < 1.1 * h
    return fits and plausible(w[4]) and _even(g, w)


def drop_dots(img, s):
    """Punctele de completat dintr-un formular se scot: strică rândul întreg și ies ca „oooeeo”."""
    n, lab, st, _ = cv2.connectedComponentsWithStats((img < 170).astype(np.uint8), connectivity=8)
    small = (st[:, 2] <= max(3, 11 * s)) & (st[:, 3] <= max(3, 11 * s))
    small[0] = False
    dots = small[lab].astype(np.uint8)
    run = cv2.morphologyEx(dots, cv2.MORPH_CLOSE, np.ones((1, max(3, int(26 * s))), np.uint8))
    _, lab, st, _ = cv2.connectedComponentsWithStats(run)
    long = (st[:, 2] > 150 * s) & (st[:, 3] <= 14 * s)
    long[0] = False
    m = long[lab] & (dots > 0)
    if m.any():
        img = img.copy()
        img[cv2.dilate(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0] = 255
    return img


def _split(b, s):
    """Două rânduri lipite printr-o coadă de literă se despart unde cerneala aproape dispare."""
    n = b.sum(axis=1).astype(float)
    full = (n > .25 * np.percentile(n, 75)).astype(np.int8)
    d = np.flatnonzero(np.diff(np.r_[0, full, 0]))
    runs = [(a, z) for a, z in zip(d[::2], d[1::2]) if z - a >= 12 * s]
    cut = [0] + [(a[1] + z[0]) // 2 for a, z in zip(runs, runs[1:])] + [len(n)]
    return list(zip(cut, cut[1:]))


def _rows(g, words, s, sure=trusted):
    """Dreptunghiurile (x, y, lățime, înălțime) ale rândurilor necitite."""
    k = max(3, int(4 * s)) | 1
    grad = cv2.morphologyEx(cv2.GaussianBlur(g, (0, 0), max(.6, .8 * s)), cv2.MORPH_GRADIENT, np.ones((k, k), np.uint8))
    # prag local: textul palid contează la fel ca cel negru
    e = ((grad > 28) & (grad > cv2.blur(grad, (int(161 * s) | 1,) * 2) * 1.25)).astype(np.uint8)
    for shape in ((1, int(150 * s)), (int(150 * s), 1)):
        if max(shape) > 9:
            e[cv2.dilate(cv2.morphologyEx(e, cv2.MORPH_OPEN, np.ones(shape, np.uint8)), np.ones((3, 3), np.uint8)) > 0] = 0
    for w in words:
        if sure(w, g):
            e[max(0, int(w[1] - 2 * s)):int(w[3] + 2 * s), max(0, int(w[0] - 3 * s)):int(w[2] + 3 * s)] = 0
    _, lab, st, _ = cv2.connectedComponentsWithStats(e, connectivity=8)
    line = (st[:, 4] < .13 * st[:, 2] * st[:, 3]) & (st[:, 2:4].max(axis=1) > 60 * s)          # arcul unei uși, un contur
    ids = np.flatnonzero((st[:, 3] >= 11 * s) & (st[:, 3] <= 300 * s) & (st[:, 2] >= 3 * s) & ~line)
    ids = ids[ids > 0]
    ids = ids[np.argsort(-st[ids, 4])[:MAX_LETTERS]]
    ids = ids[np.argsort(st[ids, 0])]
    x, y, w, h = (st[ids, k].astype(np.float32) for k in range(4))
    up = list(range(len(ids)))

    def root(i):
        while up[i] != i:
            up[i] = up[up[i]]
            i = up[i]
        return i
    # litere vecine: înălțimi apropiate, pe același rând, la mai puțin de o literă. O siglă mare nu se leagă de text.
    for i in range(len(ids)):
        j = slice(i + 1, int(np.searchsorted(x, x[i] + w[i] + 260 * s)))
        big, small = np.maximum(h[j], h[i]), np.minimum(h[j], h[i])
        same = np.minimum(y[j] + h[j], y[i] + h[i]) - np.maximum(y[j], y[i])
        for k in np.flatnonzero((big < 1.95 * small) & (same > .55 * small) & (x[j] - x[i] - w[i] < .85 * big)):
            up[root(i + 1 + int(k))] = root(i)
    groups, out = {}, []
    for i in range(len(ids)):
        groups.setdefault(root(i), []).append(i)
    for m in groups.values():
        x0, y0, x1, y1 = int(x[m].min()), int(y[m].min()), int((x[m] + w[m]).max()), int((y[m] + h[m]).max())
        if x1 - x0 >= 1.1 * (y1 - y0) and y1 - y0 >= 14 * s:
            out += [(x0, y0 + a, x1 - x0, z - a) for a, z in _split(np.isin(lab[y0:y1, x0:x1], ids[m]), s)]
    return sorted(out, key=lambda r: (r[1], r[0]))[:MAX_ROWS]


def _strip(g, row, s):
    """Rândul decupat, negru pe alb, la o înălțime comodă pentru citire: (imagine, x, y, mărire)."""
    x, y, w, h = row
    pad, top = int(max(5 * s, .18 * h)), int(max(6 * s, .28 * h))      # sus, loc pentru Ă, Î, É
    x0, y0, x1, y1 = max(0, x - pad), max(0, y - top), min(g.shape[1], x + w + pad), min(g.shape[0], y + h + pad)
    c = g[y0:y1, x0:x1]
    lo, hi = np.percentile(c, (2, 98))
    if hi - lo < 25:
        return None
    _, m = cv2.threshold(c, 0, 1, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    c = np.clip((c.astype(np.float32) - lo) * 255 / (hi - lo), 0, 255)
    if np.concatenate([m[0], m[-1], m[:, 0], m[:, -1]]).mean() < .5:
        c = 255 - c
    f = min(4, 62 / (y1 - y0), 2600 / (x1 - x0))
    c = cv2.resize(c, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC if f > 1 else cv2.INTER_AREA)
    return np.clip(c, 0, 255).astype(np.uint8), x0, y0, f


def _solid(words) -> bool:
    n = [sum(c.isalnum() for c in w[4]) for w in words]
    return bool(n) and max(n) >= 3 and sum(n) / len(n) >= 2.6


def _overlap(a, b):
    i = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return i / max(1, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))


def _insert(words, w):
    """Lângă vecinul de pe același rând și pe linia lui, ca rândul să rămână întreg la editare și copiere."""
    h, best = w[3] - w[1], None
    for i, o in enumerate(words):
        tall = o[3] - o[1]
        if max(h, tall) > 1.4 * min(h, tall) or min(w[3], o[3]) - max(w[1], o[1]) < .6 * min(h, tall):
            continue
        after = w[0] + w[2] > o[0] + o[2]
        gap = w[0] - o[2] if after else o[0] - w[2]
        if -.3 * h < gap < 1.6 * h and (best is None or gap < best[0]):
            best = gap, i + after, o
    if best:
        words.insert(best[1], (w[0], best[2][1], w[2], best[2][3], w[4]))
    else:
        words.append(w)


def _merge(first, more, g, sure=trusted):
    """A doua citire completează; înlocuiește doar cuvintele îndoielnice de sub ea."""
    good = [sure(w, g) for w in first]
    done, new = [w for w, ok in zip(first, good) if ok], []
    for w in sorted(more, key=lambda w: -(w[2] - w[0]) * (w[3] - w[1])):
        if not any(_overlap(w, o) > .35 for o in [*done, *new]):
            new.append(w)
    keep, core = [], lambda t: re.sub(r"\W", "", t).lower()
    for w, ok in zip(first, good):
        if ok:
            keep.append(w)
        elif plausible(w[4]) and len(w[4]) > 3 or _even(g, w):
            under = [o for o in new if _overlap(w, o) > .3]
            part = plausible(w[4]) and under and all(core(o[4]) in core(w[4]) and len(o[4]) < len(w[4]) for o in under)
            if part:                                                  # „Point” nu înlocuiește „PowerPoint”
                new = [o for o in new if o not in under]
            if part or not under:
                keep.append(w)
    for w in sorted(new, key=lambda w: (w[1] // 8, w[0])):
        _insert(keep, w)
    return keep


def _lettered(w, g) -> bool:
    """Sub cuvânt sunt litere despărțite, cam câte arată textul? Pe hărți și hașuri, liniile trec mai departe."""
    n, h = sum(c.isalnum() for c in w[4]), w[3] - w[1]
    pad = max(2, int(.22 * h))
    x0, y0 = max(0, int(w[0]) - pad), max(0, int(w[1]) - pad)
    c = g[y0:int(w[3]) + pad, x0:int(w[2]) + pad]
    if not n or min(c.shape, default=0) < 6:
        return False
    thr, m = cv2.threshold(c, 0, 1, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if m.mean() > .5:
        m = 1 - m
    if np.ptp(c) < 40:
        return False
    H, W = m.shape
    _, _, st, _ = cv2.connectedComponentsWithStats(m, connectivity=4)
    st = st[1:]
    st = st[st[:, 4] > .004 * h * h]
    inside = (st[:, 0] > 0) & (st[:, 1] > 0) & (st[:, 0] + st[:, 2] < W) & (st[:, 1] + st[:, 3] < H)
    letter = inside & (st[:, 3] > .3 * h)
    # la scrisul mic literele se ating: o pată lată numără câte litere încap în ea
    k, free = np.maximum(1, np.round(st[letter, 2] / (.8 * st[letter, 3]))).sum(), st[inside, 4].sum() / max(1, st[:, 4].sum())
    if k >= 3 and np.ptp(st[letter, 2]) <= .12 * h and np.ptp(st[letter, 3]) <= .12 * h and \
            (st[letter, 4] > .62 * st[letter, 2] * st[letter, 3]).all():
        return False                                       # buline sau liniuțe la fel
    # o casetă prea înaltă prinde și din rândul vecin
    return k <= 1.5 * n + 1 and (k >= .45 * n and free > .94 or k >= .7 * n and free > .5)


def _in_text(words, g) -> list:
    """Doar rândurile adevărate: cuvintele sigure și vecinele lor de pe același rând, în ordinea citirii."""
    sure = [printed(w, g) for w in words]
    alnum = [sum(c.isalnum() for c in w[4]) for w in words]
    order = sorted(range(len(words)), key=lambda i: words[i][0])
    x = np.array([words[i][0] for i in order])
    up = list(range(len(words)))

    def root(i):
        while up[i] != i:
            up[i] = up[up[i]]
            i = up[i]
        return i
    for a, i in enumerate(order):
        w = words[i]
        h = w[3] - w[1]
        for b in range(a + 1, int(np.searchsorted(x, w[2] + 1.5 * h))):
            o = words[order[b]]
            tall = o[3] - o[1]
            if max(h, tall) < 1.9 * min(h, tall) and min(w[3], o[3]) - max(w[1], o[1]) > .5 * min(h, tall):
                up[root(order[b])] = root(i)
    rows = {}
    for i in range(len(words)):
        rows.setdefault(root(i), []).append(i)
    lines = []
    for m in rows.values():
        good = [i for i in m if sure[i]]
        total, solid = sum(alnum[i] for i in m), sum(alnum[i] for i in good)
        text = sum(alnum[i] >= 5 for i in good) > 1                 # două cuvinte lungi și sigure: chiar e un rând
        if solid >= (.3 if text else .5) * total and max((alnum[i] for i in good), default=0) >= 3:
            row = [words[i] for i in sorted(m, key=lambda i: words[i][0]) if sure[i] or plausible(words[i][4])]
            top, low = np.median([w[1] for w in row]), np.median([w[3] for w in row])
            near = .35 * (low - top)
            lines.append([(w[0], float(top), w[2], float(low), w[4]) if abs(w[1] - top) < near and abs(w[3] - low) < near else w
                          for w in row])
    # rândurile unul sub altul formează o coloană, iar coloanele se citesc pe rând
    blocks = []
    for row in sorted(lines, key=lambda r: r[0][1]):
        x0, x1, y0, h = row[0][0], row[-1][2], row[0][1], row[0][3] - row[0][1]
        for b in reversed(blocks):
            a = b[-1]
            tall = a[0][3] - a[0][1]
            if -.4 * h < y0 - a[0][3] < 1.1 * h and max(h, tall) < 1.6 * min(h, tall) and \
                    min(x1, a[-1][2]) - max(x0, a[0][0]) > .5 * min(x1 - x0, a[-1][2] - a[0][0]):
                b.append(row)
                break
        else:
            blocks.append([row])
    return [w for b in blocks for row in b for w in row]


def unite(words, more, g) -> list:
    """Din a doua privire se iau doar cuvintele tipărite care lipsesc sau stau peste unele îndoielnice."""
    sure = [w for w in words if printed(w, g)]
    new = [w for w in more if printed(w, g) and not any(_overlap(w, o) > .25 for o in sure)]
    return [w for w in words if not any(_overlap(w, o) > .25 for o in new) or w in sure] + new


def beside(words, g) -> list:
    """Pe o pagină care are deja text, din poze și desene se ia doar ce e sigur scris."""
    return _in_text(words, g)


def blend(whole, fine, g, s):
    """Planșă mare: scrisul mic se ia din bucățile citite de aproape, titlurile din pagina văzută întreagă."""
    def rank(w, near):
        big = w[3] - w[1] > 95 * s
        return (not _lettered(w, g), near == big, -len(w[4]))
    out, grid, cell = [], {}, 400 * s
    for near, w in sorted([(True, w) for w in fine] + [(False, w) for w in whole], key=lambda x: rank(x[1], x[0])):
        if not plausible(w[4]):
            continue
        at = [(i, j) for i in range(int(w[0] // cell), int(w[2] // cell) + 1) for j in range(int(w[1] // cell), int(w[3] // cell) + 1)]
        if any(_overlap(w, o) > .25 for a in at for o in grid.get(a, ())):
            continue
        out.append(w)
        for a in at:
            grid.setdefault(a, []).append(w)
    return _in_text(out, g)


def printed(w, g) -> bool:
    """Pentru planșe: scrisul foarte mic nu trece de trusted(), dar literele lui se văd."""
    return plausible(w[4]) and _lettered(w, g)


def complete(g, words, s, read, sure=trusted):
    """g: pagina cenușie, îndreptată la fel ca imaginea din care vin cuvintele; read(imagine) -> cuvinte."""
    rows = [r for r in (_strip(g, row, s) for row in _rows(g, words, s, sure)) if r]
    more = []
    for part in (rows[i:i + 70] for i in range(0, len(rows), 70)):
        sheet = np.full((60 + sum(r[0].shape[0] + 42 for r in part), 120 + max(r[0].shape[1] for r in part)), 255, np.uint8)
        y, at, got = 40, [], {}
        for c, *_ in part:
            sheet[y:y + c.shape[0], 60:60 + c.shape[1]] = c
            at.append(y)
            y += c.shape[0] + 42
        for w in read(sheet):
            mid = (w[1] + w[3]) / 2
            i = next((i for i, a in enumerate(at) if a - 8 <= mid <= a + part[i][0].shape[0] + 8), None)
            if i is not None:
                got.setdefault(i, []).append(w)
        for i, ws in got.items():
            ok = [w for w in ws if plausible(w[4])]
            if _solid(ok) and sum(len(w[4]) for w in ok) >= .6 * sum(len(w[4]) for w in ws):
                _, x0, y0, f = part[i]
                more += [((w[0] - 60) / f + x0, (w[1] - at[i]) / f + y0, (w[2] - 60) / f + x0, (w[3] - at[i]) / f + y0, w[4]) for w in ok]
    return _merge(words, more, g, sure)
