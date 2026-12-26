# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Editarea textului de pe pagini scanate sau fotografiate.

Se schimbă numai cuvintele modificate; restul rândului rămâne cu pixelii lui. Fontul, mărimea, grosimea,
cerneala și neclaritatea se măsoară pe cuvintele vechi, iar hârtia de sub ele se reface din jur.

Totul se calculează într-o fâșie îndreptată: x de-a lungul rândului, linia de bază orizontală.
"""
from __future__ import annotations

import io
import os
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFont, JpegImagePlugin

FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
CANDIDATES = [f if "." in f else f + ".ttf" for f in (
    "arial arialbd ariali arialbi times timesbd timesi timesbi calibri calibrib calibrii calibriz "
    "cambria.ttc cambriab cambriai cambriaz cour courbd couri courbi verdana verdanab verdanai verdanaz "
    "georgia georgiab georgiai georgiaz segoeui segoeuib segoeuii segoeuiz tahoma tahomabd "
    "GARA GARABD GARAIT trebuc trebucbd trebucit trebucbi consola consolab comic comicbd impact pala palab palai "
    "constan constanb constani corbel corbelb candara candarab framd BOOKOS BOOKOSB BKANT CENTURY GOTHIC GOTHICB "
    "ARIALN ARIALNB bahnschrift micross sylfaen lucon").split()]


@lru_cache(maxsize=256)
def _font(name, size):
    return ImageFont.truetype(str(FONTS / name), size)


@lru_cache(maxsize=64)
def _glyphs(name):
    return pymupdf.Font(fontfile=str(FONTS / name))


# un „font” este (fișier, lățime): 0.85 = litere îngustate la 85%, cum fac multe programe ca să încapă textul

@lru_cache(maxsize=4096)
def _outline(face, text):
    # getbbox numără și marginea goală a literelor; aici contează numai cerneala
    mask, (x, y) = _font(face[0], 400).getmask2(text, "L", anchor="ls")
    a, b, c, d = mask.getbbox() or (0, 0, 1, 1)
    return (a + x) / 400 * face[1], (b + y) / 400, (c + x) / 400 * face[1], (d + y) / 400


def _box(face, size, text):
    """Conturul cuvântului față de origine, fără rotunjiri la pixel."""
    return [v * size for v in _outline(face, text)]


def _advance(face, size, text):
    return _font(face[0], 400).getlength(text) * size / 400 * face[1]


def _draw(face, size, text, pad):
    """(imagine 0..1, x-ul originii, linia de bază). Se desenează mare și se micșorează: literele nu se aliniază la pixeli."""
    f, kx = _font(face[0], round(size * 4, 1)), 4 / face[1]
    x0, y0, x1, y1 = f.getbbox(text, anchor="ls")
    x0, x1, y0, y1 = x0 / kx, x1 / kx, y0 / 4, y1 / 4
    ox, oy = pad - int(np.floor(x0)), pad - int(np.floor(y0))
    w, h = ox + int(np.ceil(x1)) + pad, oy + int(np.ceil(y1)) + pad
    wide = round(w * kx)
    im = Image.new("L", (wide, h * 4), 0)
    ImageDraw.Draw(im).text((ox * wide / w, oy * 4), text, font=f, fill=255, anchor="ls")
    return cv2.resize(np.asarray(im, np.float32) / 255, (w, h), interpolation=cv2.INTER_AREA), ox, oy


def _peak(m):
    """Maximul, cu poziția sub un pixel."""
    _, best, _, (x, y) = cv2.minMaxLoc(m)

    def sub(a, b, c):
        d = a - 2 * b + c
        return .5 * (a - c) / d if d < -1e-6 else 0.0
    dx = sub(m[y, x - 1], m[y, x], m[y, x + 1]) if 0 < x < m.shape[1] - 1 else 0
    dy = sub(m[y - 1, x], m[y, x], m[y + 1, x]) if 0 < y < m.shape[0] - 1 else 0
    return best, x + dx, y + dy


def _find(img, w, name, size, S, soft):
    """Caută un cuvânt vechi desenat cu fontul dat: (asemănare, x-ul originii, linia de bază)."""
    pad, reach = max(3, round(.12 * S)), max(3, round(.16 * S))
    t, ox, oy = _draw(name, size, w["text"], pad)
    t = cv2.GaussianBlur(t, (0, 0), soft)
    left, top = round(w["x0"] - _box(name, size, w["text"])[0] - ox) - reach, round(w["base"] - oy) - 2 * reach
    box = np.zeros((t.shape[0] + 4 * reach, t.shape[1] + 2 * reach), np.float32)
    a, b = max(0, top), max(0, left)
    part = img[a:max(a, top + box.shape[0]), b:max(b, left + box.shape[1])]
    box[a - top:a - top + part.shape[0], b - left:b - left + part.shape[1]] = part
    best, x, y = _peak(cv2.matchTemplate(box, t, cv2.TM_CCOEFF_NORMED))
    return best, x + left + ox, y + top + oy


def _match(tone, words, S, new):
    """Fontul de pe foaie: cuvintele vechi se desenează cu fiecare font și se compară cu cerneala reală.
    -> (font, mărime, linia de bază [pantă, valoare], neclaritate, îngroșare, asemănare)"""
    real = [w for w in words if w["ink"]]
    pick = sorted((w for w in real if len(w["text"]) > 1), key=lambda w: w["x0"] - w["x1"])[:4] or real[:4]
    soft = max(.8, .025 * S)
    img = cv2.GaussianBlur(tone, (0, 0), soft)

    def score(name, size, wide):
        n = sum(len(w["text"]) for w in pick)
        v = sum(_find(img, w, (name, wide), size, S, soft)[0] * len(w["text"]) for w in pick) / n
        return v - .05 * abs(np.log(wide)), size, wide, name          # la egalitate, literele neîngustate
    ranking = []
    for name in CANDIDATES:
        if not pick or not (FONTS / name).exists():
            continue
        size = float(np.median([(w["x1"] - w["x0"]) / max(b[2] - b[0], .1) for w in pick for b in [_box((name, 1.0), 1, w["text"])]]))
        tries = [score(name, size / z, z) for z in (1.0, .86) if .5 * S < size / z < 2.2 * S]
        if tries:
            ranking.append(max(tries))
    ranking = sorted(ranking, reverse=True)[:12]
    for step in (.05, .025, .012, .006):
        ranking = [max(r, *(score(r[3], r[1] * a, min(max(r[2] * b, .6), 1.4))
                            for a, b in ((1 - step, 1), (1 + step, 1), (1 - step, 1 + step), (1 + step, 1 - step)))) for r in ranking]
    flat = [0.0, float(np.median([w["base"] for w in words]))]
    ranking = [r for r in sorted(ranking, reverse=True) if all(c == " " or _glyphs(r[3]).has_glyph(ord(c)) for c in new)]
    fits = []
    for value, size, wide, file in ranking[:5]:
        name = file, wide
        if value < ranking[0][0] - .05:
            break
        found = [(w, *_find(img, w, name, size, S, soft)) for w in real]
        good = [g for g in found if g[1] > .6 and len(g[0]["text"]) > 1] or found
        x, y = np.array([(g[0]["x0"] + g[0]["x1"]) / 2 for g in good]), np.array([g[3] for g in good])
        base = [0.0, float(np.median(y))]
        if len(good) > 2 and np.ptp(x) > 4 * S:
            line = np.polyfit(x, y, 1)
            keep = np.abs(np.polyval(line, x) - y) < max(1, .04 * S)
            if keep.sum() > 2:
                base = list(np.polyfit(x[keep], y[keep], 1))
        # neclaritatea și tăria cernelii: aceeași cantitate de cerneală, la fel de concentrată, ca în cuvintele vechi.
        # Nu după diferența pixel cu pixel, care la cea mai mică nealiniere ar da un text mai șters.
        gains, worst, best = np.linspace(.7, 2.2, 31), 1e9, (1e9, .8, 1.0)
        pairs = []
        for w, _, gx, gy in sorted(good, key=lambda g: g[0]["x0"] - g[0]["x1"])[:3]:
            t, ox, oy = _draw(name, size, w["text"], 8)
            got = cv2.warpAffine(tone, np.array([[1, 0, gx - ox], [0, 1, gy - oy]], float), t.shape[::-1],
                                 flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
            near = cv2.dilate(t, np.ones((7, 7))) > .05
            pairs.append((t, np.where(near, got - (float(got[~near].mean()) if (~near).any() else 0), 0)))
        mass, power = sum(float(g.sum()) for _, g in pairs), sum(float((g ** 2).sum()) for _, g in pairs)
        for sigma in (.3, .5, .7, .9, 1.1, 1.3, 1.5, 1.8, 2.1, 2.5, 3):
            if value < .9 and sigma > max(1.0, .032 * S):      # font doar asemănător: grosimea diferită nu e neclaritate
                break
            soft_t = [cv2.GaussianBlur(t, (0, 0), sigma) for t, _ in pairs]
            g = min(gains, key=lambda g: abs(sum(float(np.clip(t * g, 0, 1).sum()) for t in soft_t) - mass))
            drawn = [np.clip(t * g, 0, 1) for t in soft_t]
            worst = min(worst, sum(float(((d - r) ** 2).mean()) for d, (_, r) in zip(drawn, pairs)))
            off = abs(sum(float((d ** 2).sum()) for d in drawn) - power)
            if off < best[0]:
                best = (off, sigma, float(g))
        fits.append((worst, name, size, base, best[1], best[2], value))
    if fits:                                     # normal sau aldin: hotărăște diferența de cerneală, nu doar forma
        return min(fits, key=lambda f: f[0])[1:]
    return ("arial.ttf", 1.0), S, flat, .8, 1.0, 0.0


def _diff(old, new):
    p = 0
    while p < min(len(old), len(new)) and old[p] == new[p]:
        p += 1
    q = 0
    while q < min(len(old), len(new)) - p and old[-1 - q] == new[-1 - q]:
        q += 1
    return p, q


def _grain(rest, clear):
    """Granulație ca a hârtiei din jur: aceeași tărie și aceeași finețe."""
    pair = clear[:, 1:] & clear[:, :-1]
    if pair.sum() < 100:
        return np.zeros_like(rest)
    v = rest.mean(axis=2)
    spread = np.clip(1.4826 * np.median(np.abs(rest[clear] - np.median(rest[clear], axis=0)), axis=0), 0, 14)
    near = np.clip(v, -30, 30)
    link = float((near[:, 1:][pair] * near[:, :-1][pair]).mean() / max(float((near[clear] ** 2).mean()), 1e-3))
    noise = np.random.default_rng(7).normal(0, 1, v.shape).astype(np.float32)
    if link > .03:
        noise = cv2.GaussianBlur(noise, (0, 0), (-1 / (4 * np.log(min(link, .85)))) ** .5)
    return (noise / max(float(noise.std()), 1e-3))[..., None] * spread.astype(np.float32)


def retouch(arr, M, ln, new):
    """arr: pixelii (H, W, 3); M: puncte din pagină -> pixeli.
    -> (pixelii noi, cuvintele rândului [(text, început, sfârșit)] în puncte de-a lungul lui, asemănarea fontului)"""
    u, o = pymupdf.Point(ln["dir"]), pymupdf.Point(ln["origin"])
    p0 = o * M
    ex, ey = (o + u) * M - p0, (o + pymupdf.Point(u.y, -u.x)) * M - p0
    k = abs(ex)
    S = ln["size"] * k
    old, fresh = [w[0] for w in ln["words"]], new.split()
    length = ln["words"][-1][2] * k
    X0, Y0 = 1.2 * S, 1.9 * S
    W = int(X0 + length + max(3 * S, (len(new) - len(ln["text"])) * .8 * S + 3 * S))
    H = int(3 * S)
    A = np.array([[ex.x / k, -ey.x / k, 0], [ex.y / k, -ey.y / k, 0]], float)
    A[:, 2] = (p0.x, p0.y) - A[:, :2] @ (X0, Y0)
    # doar bucata atinsă din imagine
    ends = (A[:, :2] @ np.array([[0, W, W, 0], [0, 0, H, H]], float)).T + A[:, 2]
    cx, cy = np.maximum(np.floor(ends.min(0)).astype(int) - 2, 0)
    dx, dy = np.minimum(np.ceil(ends.max(0)).astype(int) + 2, (arr.shape[1], arr.shape[0]))
    if dx - cx < 4 or dy - cy < 4 or S < 5:
        raise ValueError("The text on this scan is too small to be replaced.")
    part = arr[cy:dy, cx:dx].astype(np.float32)
    A[:, 2] -= (cx, cy)
    strip = cv2.warpAffine(part, A, (W, H), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
    y0, y1, x1 = int(Y0 - .9 * S), int(Y0 + .3 * S), int(X0 + length)
    gray = strip[y0:y1, int(X0):max(x1, int(X0) + 2)].mean(axis=2)
    lo, hi = np.percentile(gray, (3, 97))
    if hi - lo < 18:
        raise ValueError("The text on this scan is too faint to be replaced.")
    light = float(np.median(gray)) < (lo + hi) / 2     # text deschis pe fond închis
    if light:
        strip, part = 255 - strip, 255 - part

    # hârtia fără cerneală și cât de „scris” este fiecare pixel
    n = max(3, int(.9 * S)) | 1
    soft = cv2.GaussianBlur(strip, (0, 0), max(.6, .02 * S))
    paper = cv2.morphologyEx(soft, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n)))
    dark = np.clip(paper - strip, 0, None).max(axis=2)
    band = dark[y0:y1, int(X0):max(x1, int(X0) + 2)]
    cut, _ = cv2.threshold(np.clip(band, 0, 255).astype(np.uint8), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    ink = (cv2.GaussianBlur(dark, (0, 0), max(.5, .012 * S)) > max(14, cut * .8)).astype(np.uint8)
    # hârtia refăcută: nuanța din jur și granulația scanării
    r = max(1, round(.055 * S)) + 1
    disk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    free = 1 - cv2.dilate(ink, disk).astype(np.float32)
    # altă suprafață (antet colorat, poză) nu este hârtia acestui rând
    own = free[y0:y1, :, None]
    side = (0, 0), max(2.0, 1.5 * S), .1
    ref = cv2.GaussianBlur((soft[y0:y1] * own).sum(axis=0)[None], *side) / np.maximum(cv2.GaussianBlur(own.sum(axis=0)[None], *side), 1e-3)[..., None]
    free *= np.abs(soft - ref).max(axis=2) < max(22, .25 * (hi - lo))
    sm = max(2.0, .45 * S)
    wide = cv2.GaussianBlur(free, (0, 0), sm)
    low = cv2.GaussianBlur(strip * free[..., None], (0, 0), sm) / np.maximum(wide, 1e-3)[..., None]
    low = np.where(wide[..., None] > .02, low, ref).astype(np.float32)
    dark = low - strip                                    # cu semn: zgomotul hârtiei trebuie să se anuleze, nu să se adune
    sure = np.zeros(ink.shape, bool)
    sure[y0:y1, int(X0):max(x1, int(X0) + 2)] = band > cut
    if not sure.any():
        raise ValueError("The text on this scan is too faint to be replaced.")
    share = np.maximum(np.median(dark[sure], axis=0), .01)
    dark = dark @ (share / share.sum())
    full = float(np.percentile(dark[sure], 97))
    tone = np.clip(dark / max(full, 1), -.3, 1.3).astype(np.float32)
    count, label, stat, center = cv2.connectedComponentsWithStats(ink, connectivity=8)

    # cuvintele, cu marginile măsurate pe cerneală
    words = [{"text": t, "x0": X0 + a * k, "x1": X0 + b * k, "base": Y0, "ink": False} for t, a, b in ln["words"]]
    split = [X0 - .45 * S] + [(a["x1"] + b["x0"]) / 2 for a, b in zip(words, words[1:])] + [X0 + length + .45 * S]
    mine = np.full(count, -1)
    for c in range(1, count):
        x, y, w, h, area = stat[c]
        mx, my = center[c]
        if not Y0 - 1.05 * S < my < Y0 + .42 * S or h > 1.9 * S or (w > 2.5 * S and h < .2 * S) or not split[0] < mx < split[-1]:
            continue                                                  # alt rând, linie de tabel, semnătură
        if area < max(3, (.03 * S) ** 2):
            continue
        mine[c] = int(np.searchsorted(split, mx)) - 1
    for i, w in enumerate(words):
        own = np.flatnonzero(mine == i)
        if len(own):
            w.update(ink=True, x0=float(stat[own, 0].min()), x1=float((stat[own, 0] + stat[own, 2]).max()))
    name, size, base, sigma, gain, score = _match(tone, words, S, new)

    p, q = _diff(old, fresh)
    middle, first = fresh[p:len(fresh) - q], len(words) - q
    other = (ink > 0) & (mine[label] < 0)
    tall = other[int(Y0 - .8 * S):int(Y0 + .15 * S)].sum(axis=0)

    # o linie verticală sau un gol mare înseamnă altă celulă ori coloană: acelea rămân pe loc
    def split_at(i):
        a, b = words[i - 1]["x1"], words[i]["x0"]
        return b - a > 1.6 * S or (tall[int(a):int(b) + 1] > .6 * S).any()
    seg0 = next((i for i in range(p if first > p else p - 1, 0, -1) if split_at(i)), 0)
    seg1 = next((i for i in range(max(first, 1), len(words)) if split_at(i)), len(words))
    everyone, words, p, first = words, words[seg0:seg1], p - seg0, first - seg0
    gone, tail = words[p:first], words[first:]

    # locul liber din dreapta: până la alt text, la o linie de tabel sau la marginea foii. Praful nu contează.
    end = words[-1]["x1"]
    block = np.flatnonzero(tall > .25 * S)
    block = block[block > end + .1 * S]
    limit = float(block[0]) - .35 * S if len(block) else float(W)
    if seg1 < len(everyone):
        limit = min(limit, everyone[seg1]["x0"] - .6 * S)
    xs = np.arange(0, W, 4)
    px = A[:, :1] * xs + A[:, 1:2] * np.polyval(base, xs) + A[:, 2:]
    ok = (px[0] > 1) & (px[0] < part.shape[1] - 2) & (px[1] > 1) & (px[1] < part.shape[0] - 2)
    if ok.any():
        limit = min(limit, float(xs[ok].max()) - .2 * S)

    # așezarea ca la tipar: după avansul literelor, nu după marginea cernelii
    def origin(w):
        return w["x0"] - _box(name, size, w["text"])[0]

    def finish(w):
        return w["x1"] + _advance(name, size, w["text"]) - _box(name, size, w["text"])[2]
    gaps = [origin(b) - finish(a) for a, b in zip(words, words[1:])]
    seen = [g for g, a, b in zip(gaps, words, words[1:]) if a["ink"] and b["ink"]]
    space = min(max(float(np.median(seen)) if seen else _advance(name, size, " "), .12 * S), 1.2 * S)
    row = words[:p] + [{"text": t} for t in middle] + tail
    long = [finish(w) - origin(w) if "x0" in w else _advance(name, size, w["text"]) for w in row]
    # spațiile vechi rămân cum erau; cele din jurul cuvintelor noi sunt ale rândului
    between = gaps[:max(0, p - 1)]
    if p and (middle or tail):
        between.append(gaps[p - 1] if gone else space)
    between += [space] * (len(middle) - 1)
    if middle and tail:
        between.append(gaps[first - 1] if first else space)
    between += gaps[first:]
    left = origin(words[0])
    right = max(limit, end + 1) - left
    slim = shrink = 1.0
    if row and sum(long) + sum(between) > right:
        # nu încape: tot rândul se strânge la fel, deci niciun cuvânt nu iese mai mic decât vecinii.
        # Întâi spațiile, apoi lățimea literelor, abia la urmă mărimea.
        tight = [min(g, .2 * size) for g in between]
        give = sum(between) - sum(tight)
        over = sum(long) + sum(between) - right
        t = min(1.0, over / give) if give > 0 else 1.0
        between = [g - t * (g - m) for g, m in zip(between, tight)]
        if over > give:
            slim = max(.8, (right - sum(between)) / sum(long))
            shrink = min(1.0, right / (slim * sum(long) + sum(between)))
            if shrink < .8:
                raise ValueError("This text is too long for its line. Shorten it, or put the rest in a Text Box.")

    def cover(ids):
        m = np.isin(label, np.flatnonzero(np.isin(mine, [seg0 + i for i in ids]))).astype(np.uint8)
        return cv2.GaussianBlur(cv2.dilate(m, disk).astype(np.float32), (0, 0), .7)
    wipe = cover(range(p, first))
    calm = np.zeros((H, W), np.float32)                   # unde granulația vine deja odată cu literele mutate
    add = np.zeros_like(strip)
    alpha = np.zeros((H, W), np.float32)
    pad = max(3, int(3 * sigma) + 1)
    thin = max(.2, (sigma ** 2 - .2) ** .5) if sigma > .5 else .2     # cele două reeșantionări adaugă și ele neclaritate
    placed, x, slack = [(w["text"], w["x0"], w["x1"]) for w in everyone[:seg0] + everyone[seg1:]], left, strip - low
    for n, (w, wide) in enumerate(zip(row, long)):
        if "x0" in w:
            i = n if n < p else n - p - len(middle) + first
            to = x + (w["x0"] - origin(w)) * slim * shrink
            if slim * shrink == 1:
                to = w["x0"] + round(to - w["x0"])
            if to != w["x0"] or slim * shrink != 1:
                kx, y = slim * shrink, np.polyval(base, w["x0"])
                T = np.array([[kx, 0, to - w["x0"] * kx], [0, shrink, y * (1 - shrink)]], float)
                m = cover([i])
                wipe = np.maximum(wipe, m)
                add += cv2.warpAffine(slack * m[..., None], T, (W, H), flags=cv2.INTER_LINEAR)
                calm = np.maximum(calm, cv2.warpAffine(m, T, (W, H), flags=cv2.INTER_LINEAR))
            placed.append((w["text"], to, to + (w["x1"] - w["x0"]) * slim * shrink))
        else:
            face = name[0], name[1] * slim
            im, ox, oy = _draw(face, size * shrink, w["text"], pad)
            a, _, b, _ = _box(face, size * shrink, w["text"])
            to = np.array([[1, 0, x - ox], [0, 1, np.polyval(base, x + b / 2) - oy]], float)
            alpha = np.maximum(alpha, cv2.warpAffine(im, to, (W, H), flags=cv2.INTER_LINEAR))
            placed.append((w["text"], x + a, x + b))
        x += (wide * slim + (between[n] if n < len(between) else 0)) * shrink
    if middle:
        own = np.isin(label, np.flatnonzero(mine >= 0)) & (tone > .97)
        color = low * (np.median(strip[own] / np.maximum(low[own], 1), axis=0) if own.sum() > 5 else .2)   # urmează umbra foii
        alpha = np.clip(cv2.GaussianBlur(alpha, (0, 0), thin) * gain, 0, 1)[..., None]
        add += (color - low) * alpha

    size_px = (part.shape[1], part.shape[0])
    m = cv2.warpAffine(wipe, A, size_px, flags=cv2.INTER_LINEAR)
    clean = cv2.warpAffine(low, A, size_px, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    clear = cv2.warpAffine(free, A, size_px, flags=cv2.INTER_LINEAR) > .99
    clean += _grain(part - clean, clear) * (1 - cv2.warpAffine(calm, A, size_px, flags=cv2.INTER_LINEAR))[..., None]
    part = part * (1 - m[..., None]) + clean * m[..., None]
    part = part + cv2.warpAffine(add, A, size_px, flags=cv2.INTER_CUBIC)
    if light:
        part = 255 - part
    out = arr.copy()
    out[cy:dy, cx:dx] = np.clip(part + .5, 0, 255).astype(np.uint8)
    return out, [(t, (a - X0) / k, (b - X0) / k) for t, a, b in placed], score


# ---------- imaginea din PDF ----------

def _reach(ln, new):
    """Dreptunghiul din pagină care poate fi atins."""
    u, o, s = pymupdf.Point(ln["dir"]), pymupdf.Point(ln["origin"]), ln["size"]
    up = pymupdf.Point(u.y, -u.x)
    far = ln["words"][-1][2] + max(3, 3 + .8 * (len(new) - len(ln["text"]))) * s
    r = pymupdf.Rect(o, o)
    for a in (-1.2 * s, far):
        for b in (-1.1 * s, 1.9 * s):
            r.include_point(o + u * a + up * b)
    return r


def _single(doc, page, area):
    """Imaginea scanată, dacă poate fi modificată direct: una singură sub rând, simplă, nefolosită în altă parte."""
    hits = [i for i in page.get_image_info(xrefs=True) if pymupdf.Rect(i["bbox"]).intersects(area)]
    if len(hits) != 1 or not hits[0]["xref"] or hits[0]["has-mask"]:
        return None
    i, x = hits[0], hits[0]["xref"]
    if not pymupdf.Rect(i["bbox"]).contains(area & page.rect) or i["colorspace"] not in (1, 3) or i["bpc"] not in (1, 8):
        return None
    kind, cs = doc.xref_get_key(x, "ColorSpace")
    if kind == "xref":
        cs = doc.xref_object(int(cs.split()[0]))
    if kind == "null" or any(w in cs for w in ("Indexed", "Separation", "DeviceN", "Lab")) \
            or doc.xref_get_key(x, "ImageMask")[1] == "true" or doc.xref_get_key(x, "Decode")[0] != "null":
        return None
    if sum(im[0] == x for p in doc for im in p.get_images(full=True)) > 1:
        return None
    return i


def _edit_image(doc, info, ln, new):
    """Pixelii se schimbă în imaginea însăși, la rezoluția ei; textul vechi nu mai există nicăieri."""
    x, w, h, n = info["xref"], info["width"], info["height"], info["colorspace"]
    jpeg = doc.xref_get_key(x, "Filter")[1].strip("[] ") == "/DCTDecode"
    if jpeg:
        im = Image.open(io.BytesIO(doc.xref_stream_raw(x)))
        tables, sampling = im.quantization, JpegImagePlugin.get_sampling(im)
        a = np.asarray(im.convert("L" if n == 1 else "RGB"))
    else:
        pix = pymupdf.Pixmap(doc, x)
        a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * pix.n]
        a = a.reshape(pix.height, pix.width, pix.n)
        if pix.n != n:
            return None
        a = a[..., 0] if n == 1 else a
    if a.shape[:2] != (h, w):
        return None
    rgb = np.repeat(a[..., None], 3, axis=2) if n == 1 else a
    out, placed, score = retouch(rgb, ~pymupdf.Matrix(info["transform"]) * pymupdf.Matrix(w, h), ln, new)
    out = np.ascontiguousarray(out[..., 0] if n == 1 else out)
    if jpeg:   # aceleași tabele de compresie: restul paginii rămâne practic neatins
        buf = io.BytesIO()
        Image.fromarray(out).save(buf, "JPEG", qtables=tables, **({"subsampling": sampling} if n == 3 and sampling >= 0 else {}))
        doc.update_stream(x, buf.getvalue(), compress=False)
        doc.xref_set_key(x, "Filter", "/DCTDecode")
        doc.xref_set_key(x, "BitsPerComponent", "8")
    elif info["bpc"] == 1:
        doc.update_stream(x, np.packbits(out > 127, axis=1).tobytes(), compress=True)
    else:
        doc.update_stream(x, out.tobytes(), compress=True)
    doc.xref_set_key(x, "DecodeParms", "null")
    return placed, score


def _patch(page, area, ln, new):
    """Pagini compuse din mai multe imagini: zona se reface dintr-o bucată, iar pixelii vechi se șterg de dedesubt."""
    area = (area & page.rect).normalize()
    dpi = max((i["width"] / max(pymupdf.Rect(i["bbox"]).width, 1) for i in page.get_image_info()
               if pymupdf.Rect(i["bbox"]).intersects(area)), default=0)
    z = min(max(dpi, 200 / 72), 600 / 72)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=area, alpha=False, annots=False)
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)
    out, placed, score = retouch(a, pymupdf.Matrix(z, 0, 0, z, -pix.x, -pix.y), ln, new)
    rect = pymupdf.Rect(pix.x / z, pix.y / z, (pix.x + pix.width) / z, (pix.y + pix.height) / z)
    page.add_redact_annot(rect, fill=False, cross_out=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                          text=pymupdf.PDF_REDACT_TEXT_NONE)
    buf = io.BytesIO()
    Image.fromarray(out).save(buf, "PNG")
    page.insert_image(rect, stream=buf.getvalue())
    return placed, score


def replace(doc, page, ln, new) -> str:
    """Pagina trebuie să fie nerotită. -> "scan" sau "scan?" când fontul de pe foaie nu seamănă cu niciunul cunoscut."""
    from . import ocr
    area = _reach(ln, new)
    layer = ln.get("layer")
    if layer is None:
        layer = ocr.read_layer(doc, page)
    if not ln.get("layer") and not layer:      # text recunoscut de alt program: se șterge doar rândul acesta
        u, o, s = pymupdf.Point(ln["dir"]), pymupdf.Point(ln["origin"]), ln["size"]
        up = pymupdf.Point(u.y, -u.x)
        for _, a, b in ln["words"]:
            r = pymupdf.Rect(o + u * a + up * (.2 * s), o + u * a + up * (.2 * s))
            r.include_point(o + u * b + up * (.45 * s))
            page.add_redact_annot(r.normalize(), fill=False, cross_out=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    info = _single(doc, page, area)
    done = _edit_image(doc, info, ln, new) if info else None
    placed, score = done or _patch(page, area, ln, new)

    # stratul de căutare: cuvintele vechi ale rândului ies, cele noi intră
    u, o, s = pymupdf.Point(ln["dir"]), pymupdf.Point(ln["origin"]), ln["size"]
    up = pymupdf.Point(u.y, -u.x)
    spots = [o + u * a for _, a, _ in ln["words"]]
    keep = [w for w in layer if not any(abs(pymupdf.Point(w[1][4:]) * page.transformation_matrix - p) < max(1, .15 * s) for p in spots)]
    inv = ~page.transformation_matrix
    for text, a, b in placed:
        if b - a < .1:
            continue
        g, h, i = (o + u * a) * inv, (o + u * b) * inv, (o + u * a + up * s) * inv
        x, y = h - g, i - g
        keep.append((text, (x.x / (b - a), x.y / (b - a), y.x / s, y.y / s, g.x, g.y), s, b - a))
    ocr.write_layer(doc, [{"page": page.number, "words": keep, "clear": True}])
    return "scan" if score > .85 or not new.strip() else "scan?"
