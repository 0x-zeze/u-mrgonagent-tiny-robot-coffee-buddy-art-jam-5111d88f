import math
import os
import random
import struct
import zlib

WIDTH = 1024
HEIGHT = 1024
SEED = 20261201


def clamp01(v):
    return 0.0 if v <= 0.0 else (1.0 if v >= 1.0 else v)


def clamp255(v):
    return 0 if v <= 0.0 else (255 if v >= 255.0 else int(v + 0.5))


def smoothstep(edge0, edge1, x):
    if edge0 == edge1:
        return 0.0 if x < edge0 else 1.0
    t = clamp01((x - edge0) / (edge1 - edge0))
    return t * t * (3.0 - 2.0 * t)


def lerp(a, b, t):
    return a + (b - a) * t


def lerp_rgb(c0, c1, t):
    return (
        clamp255(c0[0] + (c1[0] - c0[0]) * t),
        clamp255(c0[1] + (c1[1] - c0[1]) * t),
        clamp255(c0[2] + (c1[2] - c0[2]) * t),
    )


def create_buffer(width=WIDTH, height=HEIGHT, bg=(0, 0, 0)):
    r, g, b = clamp255(bg[0]), clamp255(bg[1]), clamp255(bg[2])
    if (r, g, b) == (0, 0, 0):
        return [bytearray(width * 3) for _ in range(height)]
    seed_row = bytes((r, g, b)) * width
    return [bytearray(seed_row) for _ in range(height)]


def _bbox(rows, fx0, fy0, fx1, fy1):
    h, w = len(rows), len(rows[0]) // 3
    return (
        max(0, int(math.floor(fx0))),
        max(0, int(math.floor(fy0))),
        min(w - 1, int(math.ceil(fx1))),
        min(h - 1, int(math.ceil(fy1))),
    )


def _blend(row, x, cr, cg, cb, a):
    inv, idx = 1.0 - a, x * 3
    row[idx] = int(row[idx] * inv + cr * a + 0.5)
    row[idx + 1] = int(row[idx + 1] * inv + cg * a + 0.5)
    row[idx + 2] = int(row[idx + 2] * inv + cb * a + 0.5)


def draw_circle(rows, cx, cy, radius, color, alpha=1.0, feather=1.2):
    if radius <= 0.0 or alpha <= 0.0:
        return
    half_f = max(feather, 1e-4) * 0.5
    outer, inner = radius + half_f, radius - half_f
    outer2, inner2, inv_f = outer * outer, (inner * inner if inner > 0.0 else -1.0), 1.0 / (2.0 * half_f)
    x0, y0, x1, y1 = _bbox(rows, cx - outer - 1.0, cy - outer - 1.0, cx + outer + 1.0, cy + outer + 1.0)
    if x0 > x1 or y0 > y1:
        return
    cr, cg, cb = clamp255(color[0]), clamp255(color[1]), clamp255(color[2])
    sqrt = math.sqrt
    for y in range(y0, y1 + 1):
        dy = y + 0.5 - cy
        dy2 = dy * dy
        if dy2 >= outer2:
            continue
        row = rows[y]
        for x in range(x0, x1 + 1):
            dx = x + 0.5 - cx
            d2 = dx * dx + dy2
            if d2 >= outer2:
                continue
            if d2 <= inner2:
                cov = 1.0
            else:
                t = (sqrt(d2) - inner) * inv_f
                if t >= 1.0:
                    continue
                cov = 1.0 if t <= 0.0 else 1.0 - t * t * (3.0 - 2.0 * t)
            _blend(row, x, cr, cg, cb, cov * alpha)


def draw_ellipse(rows, cx, cy, rx, ry, color, alpha=1.0, angle=0.0, feather=1.2):
    if rx <= 0.0 or ry <= 0.0 or alpha <= 0.0:
        return
    half_f = max(feather, 1e-4) * 0.5
    inv_f, pad = 1.0 / (2.0 * half_f), half_f + 1.5
    if angle:
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        bx, by = math.hypot(rx * cos_a, ry * sin_a) + pad, math.hypot(rx * sin_a, ry * cos_a) + pad
    else:
        cos_a, sin_a, bx, by = 1.0, 0.0, rx + pad, ry + pad
    x0, y0, x1, y1 = _bbox(rows, cx - bx, cy - by, cx + bx, cy + by)
    if x0 > x1 or y0 > y1:
        return
    inv_rx, inv_ry = 1.0 / rx, 1.0 / ry
    inv_rx2, inv_ry2, min_r = inv_rx * inv_rx, inv_ry * inv_ry, (rx if rx < ry else ry)
    cr, cg, cb = clamp255(color[0]), clamp255(color[1]), clamp255(color[2])
    sqrt = math.sqrt
    for y in range(y0, y1 + 1):
        dy, row = y + 0.5 - cy, rows[y]
        for x in range(x0, x1 + 1):
            dx = x + 0.5 - cx
            lx, ly = (dx * cos_a + dy * sin_a, -dx * sin_a + dy * cos_a) if angle else (dx, dy)
            k0 = sqrt((lx * inv_rx) ** 2 + (ly * inv_ry) ** 2)
            sd = -min_r if k0 < 1e-6 else (k0 - 1.0) * k0 / sqrt((lx * inv_rx2) ** 2 + (ly * inv_ry2) ** 2)
            if sd >= half_f:
                continue
            cov = 1.0 if sd <= -half_f else 1.0 - ((t := (sd + half_f) * inv_f) * t * (3.0 - 2.0 * t))
            _blend(row, x, cr, cg, cb, cov * alpha)


def draw_rounded_rect(rows, x, y, w, h, radius, color, alpha=1.0, angle=0.0, feather=1.2):
    if w <= 0.0 or h <= 0.0 or alpha <= 0.0:
        return
    hx, hy = w * 0.5, h * 0.5
    cx, cy = x + hx, y + hy
    r = max(0.0, min(radius, hx, hy))
    bx, by = hx - r, hy - r
    half_f = max(feather, 1e-4) * 0.5
    inv_f, pad = 1.0 / (2.0 * half_f), half_f + 1.5
    if angle:
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        ex, ey = hx * abs(cos_a) + hy * abs(sin_a) + pad, hx * abs(sin_a) + hy * abs(cos_a) + pad
    else:
        cos_a, sin_a, ex, ey = 1.0, 0.0, hx + pad, hy + pad
    x0, y0, x1, y1 = _bbox(rows, cx - ex, cy - ey, cx + ex, cy + ey)
    if x0 > x1 or y0 > y1:
        return
    cr, cg, cb = clamp255(color[0]), clamp255(color[1]), clamp255(color[2])
    sqrt = math.sqrt
    for py in range(y0, y1 + 1):
        dy, row = py + 0.5 - cy, rows[py]
        qy_nr = abs(dy) - by
        for px in range(x0, x1 + 1):
            dx = px + 0.5 - cx
            qx, qy = (abs(dx * cos_a + dy * sin_a) - bx, abs(-dx * sin_a + dy * cos_a) - by) if angle else (abs(dx) - bx, qy_nr)
            sd = (sqrt(qx * qx + qy * qy) if (qx > 0.0 and qy > 0.0) else (qx if qx > qy else qy)) - r
            if sd >= half_f:
                continue
            cov = 1.0 if sd <= -half_f else 1.0 - ((t := (sd + half_f) * inv_f) * t * (3.0 - 2.0 * t))
            _blend(row, px, cr, cg, cb, cov * alpha)


def draw_polygon_aa(rows, points, color, alpha=1.0, supersample=4):
    n = len(points)
    if n < 3 or alpha <= 0.0:
        return
    xs_all, ys_all = [p[0] for p in points], [p[1] for p in points]
    x0, y0, x1, y1 = _bbox(rows, min(xs_all), min(ys_all), max(xs_all), max(ys_all))
    if x0 > x1 or y0 > y1:
        return
    edges = []
    for i in range(n):
        (ax, ay), (bx, by) = points[i], points[(i + 1) % n]
        if ay != by:
            edges.append((ay, by, ax, (bx - ax) / (by - ay)) if ay < by else (by, ay, bx, (ax - bx) / (ay - by)))
    if not edges:
        return
    span_w, fx0, fx1, inv_ss = x1 - x0 + 1, float(x0), float(x1 + 1), 1.0 / supersample
    sub_offsets = [(s + 0.5) * inv_ss for s in range(supersample)]
    cr, cg, cb = clamp255(color[0]), clamp255(color[1]), clamp255(color[2])
    floor = math.floor
    for y in range(y0, y1 + 1):
        row_cov, touched = [0.0] * span_w, False
        for off in sub_offsets:
            sy = y + off
            hits = sorted(ex0 + (sy - ey0) * dx_dy for ey0, ey1, ex0, dx_dy in edges if ey0 <= sy < ey1)
            for i in range(0, len(hits) - 1, 2):
                xa = fx0 if hits[i] < fx0 else hits[i]
                xb = fx1 if hits[i + 1] > fx1 else hits[i + 1]
                if xb <= xa:
                    continue
                touched = True
                ix0, ix1 = int(floor(xa)), int(floor(xb))
                if ix0 == ix1:
                    row_cov[ix0 - x0] += xb - xa
                else:
                    row_cov[ix0 - x0] += (ix0 + 1.0) - xa
                    for ix in range(ix0 + 1, ix1):
                        row_cov[ix - x0] += 1.0
                    if ix1 <= x1:
                        row_cov[ix1 - x0] += xb - ix1
        if not touched:
            continue
        row = rows[y]
        for dx_i, csum in enumerate(row_cov):
            if csum > 0.0:
                cov = csum * inv_ss
                _blend(row, x0 + dx_i, cr, cg, cb, (1.0 if cov > 1.0 else cov) * alpha)


def _eval_bezier(points, t):
    pts = list(points)
    while len(pts) > 1:
        pts = [
            (pts[i][0] + (pts[i + 1][0] - pts[i][0]) * t, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * t)
            for i in range(len(pts) - 1)
        ]
    return pts[0]


def draw_bezier_stroke(rows, points, width_start, width_end, color, alpha=1.0, samples=64, feather=1.2, width_fn=None):
    if len(points) < 2 or alpha <= 0.0:
        return
    half_f = max(feather, 1e-4) * 0.5
    inv_f = 1.0 / (2.0 * half_f)
    poly = []
    min_x = min_y = 1e9
    max_x = max_y = -1e9
    for i in range(samples + 1):
        t = i / samples
        px, py = _eval_bezier(points, t)
        rad = max(0.0, 0.5 * (width_fn(t) if width_fn is not None else lerp(width_start, width_end, t)))
        poly.append((px, py, rad))
        pad = rad + half_f + 1.0
        min_x, max_x = min(min_x, px - pad), max(max_x, px + pad)
        min_y, max_y = min(min_y, py - pad), max(max_y, py + pad)
    x0, y0, x1, y1 = _bbox(rows, min_x, min_y, max_x, max_y)
    if x0 > x1 or y0 > y1:
        return
    bw, bh = x1 - x0 + 1, y1 - y0 + 1
    amap = [[0.0] * bw for _ in range(bh)]
    sqrt = math.sqrt
    for i in range(samples):
        (ax, ay, ra), (bx, by, rb) = poly[i], poly[i + 1]
        dx, dy, dr = bx - ax, by - ay, rb - ra
        seg_len2 = dx * dx + dy * dy
        inv_len2 = 1.0 / seg_len2 if seg_len2 > 1e-9 else 0.0
        rmax = (ra if ra > rb else rb) + half_f + 1.0
        sx0 = max(x0, int(math.floor((ax if ax < bx else bx) - rmax)))
        sx1 = min(x1, int(math.ceil((ax if ax > bx else bx) + rmax)))
        sy0 = max(y0, int(math.floor((ay if ay < by else by) - rmax)))
        sy1 = min(y1, int(math.ceil((ay if ay > by else by) + rmax)))
        for y in range(sy0, sy1 + 1):
            py, mrow = y + 0.5 - ay, amap[y - y0]
            for x in range(sx0, sx1 + 1):
                px = x + 0.5 - ax
                u = clamp01((px * dx + py * dy) * inv_len2) if inv_len2 > 0.0 else 0.0
                ex, ey = px - u * dx, py - u * dy
                d2, rad = ex * ex + ey * ey, ra + dr * u
                outer, inner = rad + half_f, rad - half_f
                if d2 >= outer * outer:
                    continue
                if inner > 0.0 and d2 <= inner * inner:
                    cov = 1.0
                else:
                    t_aa = (sqrt(d2) - inner) * inv_f
                    if t_aa >= 1.0:
                        continue
                    cov = 1.0 if t_aa <= 0.0 else 1.0 - t_aa * t_aa * (3.0 - 2.0 * t_aa)
                if cov > mrow[x - x0]:
                    mrow[x - x0] = cov
    cr, cg, cb = clamp255(color[0]), clamp255(color[1]), clamp255(color[2])
    for dy_i in range(bh):
        mrow, row = amap[dy_i], rows[y0 + dy_i]
        for dx_i, cov in enumerate(mrow):
            if cov > 0.0:
                _blend(row, x0 + dx_i, cr, cg, cb, cov * alpha)


def draw_bokeh_disc(rows, cx, cy, radius, color, alpha=0.22, rim_boost=0.35, feather=None):
    if radius <= 0.0 or alpha <= 0.0:
        return
    half_f = max(max(3.0, radius * 0.24) if feather is None else feather, 1e-4) * 0.5
    outer = radius + half_f
    outer2, inv_r, inv_f = outer * outer, 1.0 / radius, 1.0 / (2.0 * half_f)
    x0, y0, x1, y1 = _bbox(rows, cx - outer - 1.0, cy - outer - 1.0, cx + outer + 1.0, cy + outer + 1.0)
    if x0 > x1 or y0 > y1:
        return
    cr, cg, cb = clamp255(color[0]), clamp255(color[1]), clamp255(color[2])
    base_fill, sqrt, exp = 1.0 - rim_boost * 0.45, math.sqrt, math.exp
    for y in range(y0, y1 + 1):
        dy = y + 0.5 - cy
        dy2 = dy * dy
        if dy2 >= outer2:
            continue
        row = rows[y]
        for x in range(x0, x1 + 1):
            dx = x + 0.5 - cx
            d2 = dx * dx + dy2
            if d2 >= outer2:
                continue
            d = sqrt(d2)
            t_edge = (d - (radius - half_f)) * inv_f
            if t_edge >= 1.0:
                continue
            edge = 1.0 if t_edge <= 0.0 else 1.0 - t_edge * t_edge * (3.0 - 2.0 * t_edge)
            ring = exp(-((d * inv_r - 0.84) / 0.16) ** 2)
            a = clamp01(edge * (base_fill + rim_boost * 0.45 * ring)) * alpha
            if a > 0.0:
                _blend(row, x, cr, cg, cb, a)


def apply_vignette(rows, strength=0.20, inner_radius=0.62, outer_radius=1.24, tint=(72, 42, 24)):
    if strength <= 0.0:
        return
    h, w = len(rows), len(rows[0]) // 3
    inv_hw, inv_hh, inner2 = 2.0 / w, 2.0 / h, inner_radius * inner_radius
    inv_span = 1.0 / max(outer_radius - inner_radius, 1e-4)
    nx2_lut = [((x + 0.5) * inv_hw - 1.0) ** 2 for x in range(w)]
    tr, tg, tb = clamp255(tint[0]), clamp255(tint[1]), clamp255(tint[2])
    sqrt = math.sqrt
    for y in range(h):
        ny = (y + 0.5) * inv_hh - 1.0
        ny2, row = ny * ny, rows[y]
        for x in range(w):
            r2 = nx2_lut[x] + ny2
            if r2 <= inner2:
                continue
            t = min(1.0, (sqrt(r2) - inner_radius) * inv_span)
            _blend(row, x, tr, tg, tb, t * t * (3.0 - 2.0 * t) * strength)


def _png_chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def encode_png(rows):
    height = len(rows)
    width = len(rows[0]) // 3 if height else 0
    stride = width * 3 + 1
    raw = bytearray(height * stride)
    for y, row in enumerate(rows):
        off = y * stride
        raw[off] = 0
        raw[off + 1 : off + stride] = row
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=6)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def draw_subject(rows, rng):
    outline = (58, 38, 26)
    stroke = 5.5

    seafoam = (168, 205, 190)
    seafoam_hi = (206, 232, 219)
    seafoam_spec = (234, 246, 237)
    seafoam_shade = (128, 166, 154)
    cream = (238, 226, 198)
    cream_shade = (206, 190, 158)
    joint_dark = (90, 72, 62)
    joint_hi = (128, 108, 95)

    brass = (212, 160, 78)
    brass_hi = (242, 206, 128)
    brass_shade = (158, 108, 44)

    visor_col = (62, 40, 28)
    visor_deep = (44, 27, 19)
    bounce_amber = (242, 186, 124)

    terra = (198, 104, 68)
    terra_rim = (224, 146, 108)
    terra_hi = (238, 178, 140)
    terra_spec = (248, 218, 192)
    terra_shade = (150, 68, 42)
    terra_deep = (114, 48, 30)
    terra_inner = (138, 62, 38)
    espresso = (46, 28, 18)
    crema = (114, 68, 38)

    head_cx, head_cy = 452.0, 422.0
    head_w, head_h, head_r = 304.0, 250.0, 70.0
    head_ang = math.radians(-6.0)
    hc, hs = math.cos(head_ang), math.sin(head_ang)

    def hpt(lx, ly):
        return (head_cx + lx * hc - ly * hs, head_cy + lx * hs + ly * hc)

    def outlined_rrect(x, y, w, h, r, fill, ang=0.0, s=stroke):
        draw_rounded_rect(rows, x - s, y - s, w + 2.0 * s, h + 2.0 * s, r + s, outline, angle=ang)
        draw_rounded_rect(rows, x, y, w, h, r, fill, angle=ang)

    def outlined_ellipse(cx, cy, rx, ry, fill, ang=0.0, s=stroke):
        draw_ellipse(rows, cx, cy, rx + s, ry + s, outline, angle=ang)
        draw_ellipse(rows, cx, cy, rx, ry, fill, angle=ang)

    def heart_pts(cx, cy, size, ang=0.0, steps=40):
        ca, sa, sc = math.cos(ang), math.sin(ang), size / 16.0
        pts = []
        for i in range(steps):
            t = math.tau * i / steps
            sx = math.sin(t)
            hx = 16.0 * sx * sx * sx * sc
            hy = (-(13.0 * math.cos(t) - 5.0 * math.cos(2.0 * t) - 2.0 * math.cos(3.0 * t) - math.cos(4.0 * t)) - 2.2) * sc
            pts.append((cx + hx * ca - hy * sa, cy + hx * sa + hy * ca))
        return pts

    # 1. Grounded contact shadows on walnut tabletop (y > 800)
    draw_ellipse(rows, 378, 848, 54, 14, (32, 16, 8), alpha=0.44, feather=18.0)
    draw_ellipse(rows, 492, 850, 52, 14, (32, 16, 8), alpha=0.42, feather=18.0)
    draw_ellipse(rows, 642, 862, 148, 24, (32, 16, 8), alpha=0.50, feather=24.0)

    # 2. Robot stubby legs and grounded feet (both cleanly readable in silhouette)
    for fx, fy, fang in ((378.0, 812.0, -0.07), (490.0, 814.0, 0.06)):
        outlined_rrect(fx - 19.0, 738.0, 38.0, 56.0, 13.0, joint_dark)
        draw_rounded_rect(rows, fx - 11.0, 744.0, 11.0, 42.0, 5.5, joint_hi, alpha=0.45)
        outlined_rrect(fx - 44.0, fy - 31.0, 88.0, 62.0, 27.0, seafoam_shade, ang=fang)
        draw_rounded_rect(rows, fx - 44.0, fy - 31.0, 82.0, 50.0, 23.0, seafoam, angle=fang)
        draw_ellipse(rows, fx - 10.0, fy - 15.0, 22.0, 8.5, seafoam_hi, alpha=0.72, angle=fang, feather=3.0)
        draw_rounded_rect(rows, fx - 37.0, fy + 15.0, 74.0, 14.0, 7.0, joint_dark, angle=fang)

    # 3. Robot torso below head
    body_cx, body_cy = 442.0, 654.0
    body_w, body_h, body_r = 232.0, 178.0, 50.0
    bx0, by0 = body_cx - body_w * 0.5, body_cy - body_h * 0.5
    outlined_rrect(bx0, by0, body_w, body_h, body_r, seafoam_shade)
    draw_rounded_rect(rows, bx0, by0, body_w - 14.0, body_h - 18.0, body_r - 4.0, seafoam)
    draw_ellipse(rows, body_cx - 32.0, by0 + 34.0, 68.0, 26.0, seafoam_hi, alpha=0.58, feather=14.0)
    # Recessed cream chest panel badge cleanly positioned above left arm
    outlined_rrect(bx0 + 44.0, by0 + 30.0, 86.0, 60.0, 16.0, cream_shade, s=4.0)
    draw_rounded_rect(rows, bx0 + 44.0, by0 + 30.0, 82.0, 53.0, 14.0, cream)
    draw_ellipse(rows, bx0 + 74.0, by0 + 44.0, 22.0, 7.0, seafoam_spec, alpha=0.48, feather=3.5)
    # Glowing coral-red heart LED centered on chest panel
    ch_x, ch_y = bx0 + 85.0, by0 + 57.5
    draw_ellipse(rows, ch_x, ch_y, 26.0, 20.0, (255, 188, 98), alpha=0.50, feather=22.0)
    draw_polygon_aa(rows, heart_pts(ch_x, ch_y, 15.2), (168, 52, 40), alpha=0.45)
    draw_polygon_aa(rows, heart_pts(ch_x, ch_y, 13.6), (232, 90, 70), alpha=1.0)
    draw_circle(rows, ch_x - 4.8, ch_y - 4.2, 2.8, (255, 214, 192), alpha=0.82)
    # Ribbed neck collar
    outlined_rrect(406.0, 536.0, 84.0, 34.0, 12.0, joint_dark, s=4.5)
    draw_rounded_rect(rows, 414.0, 543.0, 68.0, 9.0, 4.5, brass, alpha=0.88)

    # 4. Oversized terracotta mug C-handle on right side (drawn before mug body)
    mx, rim_y = 642.0, 522.0
    mw, mh_bot = 304.0, 338.0
    handle_pts = [
        (mx + 134.0, rim_y + 72.0),
        (mx + 258.0, rim_y + 52.0),
        (mx + 258.0, rim_y + 248.0),
        (mx + 126.0, rim_y + 232.0),
    ]
    handle_hi_pts = [
        (mx + 148.0, rim_y + 66.0),
        (mx + 244.0, rim_y + 54.0),
        (mx + 246.0, rim_y + 150.0),
        (mx + 226.0, rim_y + 196.0),
    ]
    draw_bezier_stroke(rows, handle_pts, 50.0, 50.0, outline, samples=42)
    draw_bezier_stroke(rows, handle_pts, 39.0, 39.0, terra_shade, samples=42)
    handle_shift = [(px - 2.5, py - 3.0) for px, py in handle_pts]
    draw_bezier_stroke(rows, handle_shift, 31.0, 31.0, terra, samples=42)
    draw_bezier_stroke(rows, handle_hi_pts, 9.0, 5.5, terra_hi, alpha=0.62, samples=34, feather=2.5)

    # 5. Oversized terracotta mug body + shading + rim + espresso surface
    mx0 = mx - mw * 0.5
    draw_rounded_rect(rows, mx0 - stroke, rim_y, mw + 2.0 * stroke, 188.0, 14.0, outline)
    draw_rounded_rect(rows, mx0 - stroke, rim_y + 46.0, mw + 2.0 * stroke, mh_bot - 46.0 + stroke, 98.0 + stroke, outline)
    # Shadow base fill across entire mug body
    draw_rounded_rect(rows, mx0, rim_y, mw, 188.0, 10.0, terra_shade)
    draw_rounded_rect(rows, mx0, rim_y + 46.0, mw, mh_bot - 46.0, 98.0, terra_shade)
    # Main terracotta fill shifted slightly up-left for crisp cel-shaded bottom/right depth
    draw_rounded_rect(rows, mx0, rim_y, mw - 20.0, 180.0, 10.0, terra)
    draw_rounded_rect(rows, mx0, rim_y + 42.0, mw - 20.0, mh_bot - 68.0, 90.0, terra)
    # Subtle warm rim glaze band, smooth lower-right ambient shade, and clean ceramic sheen
    draw_ellipse(rows, mx - 8.0, rim_y + 34.0, 136.0, 34.0, terra_rim, alpha=0.52, feather=14.0)
    draw_ellipse(rows, mx + 52.0, rim_y + 258.0, 74.0, 44.0, terra_deep, alpha=0.20, feather=40.0)
    draw_ellipse(rows, mx + 72.0, rim_y + 150.0, 26.0, 92.0, terra_hi, alpha=0.22, feather=22.0)
    draw_rounded_rect(rows, mx + 76.0, rim_y + 92.0, 14.0, 96.0, 7.0, terra_spec, alpha=0.52, feather=2.5)
    draw_circle(rows, mx + 83.0, rim_y + 205.0, 7.5, terra_spec, alpha=0.48, feather=2.0)

    # Rim ellipse, inner terracotta wall, golden crema ring, and rich dark espresso pool
    outlined_ellipse(mx, rim_y, 158.0, 45.0, terra_rim)
    draw_ellipse(rows, mx - 16.0, rim_y - 3.0, 132.0, 34.0, terra_hi, alpha=0.46, feather=6.0)
    outlined_ellipse(mx, rim_y + 1.0, 137.0, 32.0, terra_inner, s=4.0)
    draw_ellipse(rows, mx, rim_y + 6.5, 132.0, 25.0, crema)
    draw_ellipse(rows, mx, rim_y + 7.5, 123.0, 20.5, espresso)
    draw_ellipse(rows, mx + 44.0, rim_y + 10.5, 42.0, 7.0, (132, 82, 48), alpha=0.52, angle=0.05, feather=3.5)

    # Subtle cast shadows on mug front beneath the hugging arms
    left_arm_pts = [(336.0, 626.0), (320.0, 704.0), (416.0, 742.0), (542.0, 728.0)]
    right_arm_pts = [(492.0, 588.0), (546.0, 648.0), (618.0, 672.0), (684.0, 654.0)]
    draw_bezier_stroke(
        rows, [(px + 3.0, py + 12.0) for px, py in right_arm_pts], 44.0, 40.0, terra_deep, alpha=0.36, samples=32, feather=10.0
    )
    draw_bezier_stroke(
        rows, [(494.0, 738.0), (522.0, 740.0), (546.0, 736.0)], 40.0, 38.0, terra_deep, alpha=0.36, samples=20, feather=10.0
    )

    # 6. Robot head (tilted -6 deg), vintage ear-caps, brass antenna base, empty visor
    for side in (-1.0, 1.0):
        ex, ey = hpt(side * 156.0, 8.0)
        outlined_ellipse(ex, ey, 22.0, 36.0, seafoam_shade, ang=head_ang, s=5.0)
        exi, eyi = hpt(side * 154.0, 4.0)
        draw_ellipse(rows, exi, eyi, 16.0, 28.0, seafoam, angle=head_ang)
        bx, by = hpt(side * 165.0, 8.0)
        outlined_ellipse(bx, by, 10.0, 17.0, brass, ang=head_ang, s=3.5)
        bxh, byh = hpt(side * 164.0, 2.0)
        draw_circle(rows, bxh, byh, 4.5, brass_hi, alpha=0.80)

    # Drooping brass antenna stalk curving up-right to glowing amber ball
    ant_pts = [(438.0, 282.0), (446.0, 184.0), (548.0, 178.0), (560.0, 250.0)]
    draw_bezier_stroke(rows, ant_pts, 14.0, 12.5, outline, samples=44)
    draw_bezier_stroke(rows, ant_pts, 8.0, 6.5, (198, 150, 70), samples=44)
    draw_bezier_stroke(rows, [(px - 1.0, py - 1.5) for px, py in ant_pts], 2.5, 1.8, brass_hi, alpha=0.65, samples=36)
    draw_circle(rows, 560.0, 250.0, 32.0, (255, 198, 108), alpha=0.36, feather=34.0)
    draw_circle(rows, 560.0, 250.0, 16.5, outline)
    draw_circle(rows, 560.0, 250.0, 12.0, (255, 188, 92))
    draw_circle(rows, 558.0, 248.0, 8.0, (255, 224, 146), alpha=0.75, feather=5.0)
    draw_circle(rows, 555.5, 245.5, 3.5, (255, 248, 220), alpha=0.90)

    # Brass antenna base on head crown
    abx, aby = hpt(0.0, -134.0)
    outlined_ellipse(abx, aby, 26.0, 19.0, brass_shade, ang=head_ang, s=5.0)
    abx2, aby2 = hpt(-2.0, -137.0)
    draw_ellipse(rows, abx2, aby2, 21.0, 14.5, brass, angle=head_ang)
    abxh, abyh = hpt(-8.0, -141.0)
    draw_ellipse(rows, abxh, abyh, 8.5, 4.0, brass_hi, alpha=0.88, angle=head_ang)
    afx, afy = hpt(0.0, -125.0)
    outlined_rrect(afx - 29.0, afy - 7.0, 58.0, 14.0, 6.5, joint_dark, ang=head_ang, s=4.5)

    # Head casing with cel-shaded underside, luminous top ellipses, warm amber cheek bounce
    hx0, hy0 = head_cx - head_w * 0.5, head_cy - head_h * 0.5
    outlined_rrect(hx0, hy0, head_w, head_h, head_r, seafoam_shade, ang=head_ang)
    hfx, hfy = hpt(-4.0, -8.0)
    draw_rounded_rect(rows, hfx - 148.0, hfy - 117.0, 296.0, 234.0, 65.0, seafoam, angle=head_ang)
    hlx, hly = hpt(-14.0, -82.0)
    draw_ellipse(rows, hlx, hly, 106.0, 30.0, seafoam_hi, alpha=0.68, angle=head_ang, feather=16.0)
    hsx, hsy = hpt(-78.0, -94.0)
    draw_ellipse(rows, hsx, hsy, 38.0, 11.0, seafoam_spec, alpha=0.78, angle=head_ang - 0.10, feather=3.0)
    hbx, hby = hpt(98.0, 74.0)
    draw_ellipse(rows, hbx, hby, 44.0, 28.0, bounce_amber, alpha=0.28, angle=head_ang, feather=22.0)

    # Dark rounded-rect visor on head face with glowing blissful expression
    vcx, vcy = hpt(4.0, 12.0)
    vw, vh, vr = 234.0, 150.0, 44.0
    draw_rounded_rect(rows, vcx - vw * 0.5 - 8.0, vcy - vh * 0.5 - 8.0, vw + 16.0, vh + 16.0, vr + 8.0, seafoam_hi, alpha=0.55, angle=head_ang)
    outlined_rrect(vcx - vw * 0.5, vcy - vh * 0.5, vw, vh, vr, visor_deep, ang=head_ang, s=5.0)
    vix, viy = hpt(4.0, 16.0)
    draw_rounded_rect(rows, vix - vw * 0.5 + 3.0, viy - vh * 0.5 + 2.0, vw - 6.0, vh - 8.0, vr - 3.0, visor_col, angle=head_ang)
    vgx, vgy = hpt(-66.0, -38.0)
    draw_ellipse(rows, vgx, vgy, 34.0, 10.0, (132, 104, 86), alpha=0.25, angle=head_ang - 0.14, feather=4.0)

    # Soft pink blush ovals, closed blissful amber crescent eyes, and tiny contented smile
    amber_led, amber_glow, amber_core = (255, 196, 110), (255, 174, 72), (255, 236, 186)
    for blx in (-68.0, 76.0):
        bpx, bpy = hpt(blx, 39.0)
        draw_ellipse(rows, bpx, bpy, 22.0, 11.5, (244, 150, 130), alpha=0.55, angle=head_ang, feather=11.0)
    eye_w = lambda t: 10.5 + 4.5 * math.sin(math.pi * t)
    for ecx in (-48.0, 56.0):
        epts = [hpt(ecx - 26.0, 17.0), hpt(ecx - 13.0, -16.0), hpt(ecx + 13.0, -16.0), hpt(ecx + 26.0, 17.0)]
        draw_bezier_stroke(rows, epts, 28.0, 28.0, amber_glow, alpha=0.24, samples=34, feather=14.0)
        draw_bezier_stroke(rows, epts, 14.0, 14.0, amber_led, samples=34, width_fn=eye_w)
        draw_bezier_stroke(rows, epts, 4.5, 4.5, amber_core, alpha=0.65, samples=34, feather=2.0)
    smile_pts = [hpt(-11.0, 35.0), hpt(-2.0, 48.5), hpt(10.0, 48.5), hpt(19.0, 35.0)]
    draw_bezier_stroke(rows, smile_pts, 18.0, 18.0, amber_glow, alpha=0.22, samples=26, feather=10.0)
    draw_bezier_stroke(rows, smile_pts, 8.0, 8.0, amber_led, samples=26, width_fn=lambda t: 6.5 + 2.0 * math.sin(math.pi * t))
    draw_bezier_stroke(rows, smile_pts, 2.6, 2.6, amber_core, alpha=0.55, samples=26, feather=1.5)

    # 7. Both stubby arms as thick capsules wrapping around the mug front
    def draw_hug_arm(pts, sh_pt, cuff_pt, paw_ang):
        # Recessed dark-metal shoulder socket behind capsule arm
        outlined_ellipse(sh_pt[0], sh_pt[1], 24.0, 24.0, joint_dark, s=4.5)
        draw_bezier_stroke(rows, pts, 58.0, 54.0, outline, samples=40)
        draw_bezier_stroke(rows, pts, 47.0, 43.0, seafoam_shade, samples=40)
        hi_pts = [(px - 2.0, py - 4.0) for px, py in pts]
        draw_bezier_stroke(rows, hi_pts, 38.0, 34.0, seafoam, samples=40)
        top_pts = [(px - 3.0, py - 11.0) for px, py in pts[:3]]
        draw_bezier_stroke(rows, top_pts, 14.0, 10.0, seafoam_hi, alpha=0.65, samples=26, feather=3.5)
        # Vintage cream wrist cuff cleanly centered on the hugging paw
        outlined_rrect(cuff_pt[0] - 10.0, cuff_pt[1] - 25.0, 20.0, 50.0, 9.0, cream, ang=paw_ang, s=4.0)
        draw_ellipse(rows, cuff_pt[0] + 19.0, cuff_pt[1] - 5.0, 8.0, 5.5, seafoam_spec, alpha=0.52, angle=paw_ang, feather=2.0)

    draw_hug_arm(left_arm_pts, (334.0, 622.0), (520.0, 730.0), -0.09)
    draw_hug_arm(right_arm_pts, (488.0, 584.0), (662.0, 658.0), -0.18)

    # 8. Tapered golden-cream S-curve steam ribbon rising from espresso into a warm heart
    steam_pts = [(644.0, 510.0), (760.0, 456.0), (590.0, 362.0), (700.0, 304.0)]
    steam_w = lambda t: (4.0 + 9.5 * smoothstep(0.0, 0.14, t)) * (1.0 - 0.72 * t)
    draw_bezier_stroke(rows, steam_pts, 12.0, 6.0, (196, 130, 64), alpha=0.52, samples=56, feather=3.5, width_fn=lambda t: steam_w(t) + 5.0)
    draw_bezier_stroke(rows, steam_pts, 12.0, 4.0, (255, 234, 188), alpha=0.94, samples=56, feather=1.8, width_fn=steam_w)
    draw_bezier_stroke(rows, steam_pts, 5.0, 2.0, (255, 246, 218), alpha=0.68, samples=56, feather=1.5, width_fn=lambda t: steam_w(t) * 0.44)
    draw_circle(rows, 703.0, 284.0, 38.0, (226, 156, 76), alpha=0.28, feather=32.0)
    draw_polygon_aa(rows, heart_pts(703.0, 284.0, 26.2, ang=0.20), (182, 114, 52), alpha=0.68)
    draw_polygon_aa(rows, heart_pts(703.0, 284.0, 22.5, ang=0.20), (255, 232, 185), alpha=0.95)
    draw_polygon_aa(rows, heart_pts(701.8, 282.2, 14.2, ang=0.20), (255, 246, 214), alpha=0.62)


def render():
    rng = random.Random(SEED)
    rows = create_buffer(WIDTH, HEIGHT)

    # 1. Warm honey-beige vertical gradient backdrop
    top_col, mid_col, low_col = (232, 204, 164), (224, 190, 144), (208, 166, 120)
    for y in range(HEIGHT):
        t = y / (HEIGHT - 1)
        col = lerp_rgb(top_col, mid_col, t / 0.55) if t < 0.55 else lerp_rgb(mid_col, low_col, (t - 0.55) / 0.45)
        rows[y][:] = bytes(col) * WIDTH

    # 2. Soft sunlit buttercream-honey arch halo fading gently into backdrop
    draw_rounded_rect(rows, 118, 54, 788, 1140, 394, (245, 217, 165), alpha=0.46, feather=148.0)
    draw_rounded_rect(rows, 172, 108, 680, 1080, 340, (250, 226, 175), alpha=0.58, feather=112.0)
    draw_circle(rows, 512, 415, 275, (253, 233, 184), alpha=0.52, feather=260.0)
    for bx, by, br, ba in (
        (275 + rng.uniform(-14, 14), 255 + rng.uniform(-12, 12), 42.0, 0.14),
        (748 + rng.uniform(-14, 14), 240 + rng.uniform(-12, 12), 48.0, 0.15),
        (236 + rng.uniform(-10, 10), 405 + rng.uniform(-12, 12), 28.0, 0.12),
        (788 + rng.uniform(-10, 10), 390 + rng.uniform(-12, 12), 32.0, 0.13),
    ):
        draw_bokeh_disc(rows, bx, by, br, (255, 247, 222), alpha=ba, rim_boost=0.34)
    # Soft warm cream bokeh discs in upper corners (behind subject)
    for bx, by, br, ba in (
        (150.0, 180.0, 55.0, 0.26),
        (880.0, 150.0, 48.0, 0.25),
        (120.0, 420.0, 40.0, 0.24),
    ):
        draw_bokeh_disc(rows, bx, by, br, (255, 246, 220), alpha=ba, rim_boost=0.38)

    # 3. Warm walnut tabletop band (y > 800) with subtle wood tone gradient
    table_y0 = 800
    wood_top, wood_mid, wood_bot, bevel_col = (158, 102, 62), (126, 78, 46), (92, 54, 31), (206, 148, 96)
    p1, p2, p3 = rng.uniform(0.0, math.tau), rng.uniform(0.0, math.tau), rng.uniform(0.0, math.tau)
    for y in range(table_y0, HEIGHT):
        row = rows[y]
        if y == table_y0:
            for x in range(WIDTH):
                idx = x * 3
                row[idx] = int(row[idx] * 0.35 + bevel_col[0] * 0.65 + 0.5)
                row[idx + 1] = int(row[idx + 1] * 0.35 + bevel_col[1] * 0.65 + 0.5)
                row[idx + 2] = int(row[idx + 2] * 0.35 + bevel_col[2] * 0.65 + 0.5)
            continue
        ty = (y - table_y0) / (HEIGHT - 1 - table_y0)
        br, bg, bb = lerp_rgb(wood_top, wood_mid, ty / 0.45) if ty < 0.45 else lerp_rgb(wood_mid, wood_bot, (ty - 0.45) / 0.55)
        bevel_mix = max(0.0, 1.0 - (y - table_y0) / 9.0) * 0.52
        if bevel_mix > 0.0:
            br, bg, bb = br + (bevel_col[0] - br) * bevel_mix, bg + (bevel_col[1] - bg) * bevel_mix, bb + (bevel_col[2] - bb) * bevel_mix
        g1, g2 = math.sin((y - table_y0) * 0.19 + p1), math.sin((y - table_y0) * 0.43 + p2)
        for x in range(WIDTH):
            nx = (x - 512.0) / 512.0
            pool = max(0.0, 1.0 - nx * nx * 1.15) * (1.0 - ty * 0.55) * 18.0
            grain = g1 * 3.0 + g2 * 1.6 + math.sin((y - table_y0) * 0.11 + math.sin(nx * 2.4 + p3) * 1.3) * 2.4
            delta = pool + grain
            idx = x * 3
            row[idx] = clamp255(br + delta * 1.05)
            row[idx + 1] = clamp255(bg + delta * 0.72)
            row[idx + 2] = clamp255(bb + delta * 0.46)
    # Soft warm amber-cream rim-light strip just above tabletop edge
    draw_rounded_rect(rows, -20, table_y0 - 7, WIDTH + 40, 8, 4, (255, 224, 166), alpha=0.26, feather=10.0)
    draw_ellipse(rows, 512, table_y0 - 1, 460, 10, (255, 232, 182), alpha=0.22, feather=16.0)

    # 4. Soft elliptical ground shadow under center (strictly on tabletop)
    draw_ellipse(rows, 516, 876, 268, 36, (54, 29, 16), alpha=0.34, feather=68.0)
    draw_ellipse(rows, 516, 874, 178, 22, (38, 19, 9), alpha=0.28, feather=42.0)

    # 5. Subject hook (stub in skeleton step)
    draw_subject(rows, rng)

    # 6. Gentle warm vignette
    apply_vignette(rows, strength=0.20, inner_radius=0.62, outer_radius=1.24, tint=(72, 42, 24))
    return rows


def main():
    out_path = os.environ.get("OUTPUT_PATH") or "/output/entry.png"
    out_dir = os.path.dirname(out_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(encode_png(render()))


if __name__ == "__main__":
    main()
