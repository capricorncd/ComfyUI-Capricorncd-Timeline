"""Timeline effect layers. Coordinates and clip-local timing match VideoEffects.js."""

import math

from PIL import Image, ImageDraw, ImageFilter


_PARTICLES = {
    "fx-snow": (112, .16, (244, 250, 255)),
    "fx-rain": (152, .92, (204, 228, 255)),
    "fx-petals": (56, .12, (255, 184, 210)),
    "fx-bokeh": (38, -.07, (255, 218, 130)),
}
_LIGHTS = {
    "fx-sunset": [(.06, .04, .66, "#ff963d")],
    "fx-mist": [(.56, 1.15, .75, "#effaff")],
    "fx-vignette": [(.5, .5, .5, "#000000")],
    "fx-neon": [(0, .35, .45, "#ff2397"), (1, .65, .45, "#00d5ff")],
}
_MOVING_LIGHTS = {
    "fx-streak": [(.45, .46, .74, .13, "#246aff", .65), (.45, .46, .68, .014, "#9cdfff", .95),
                  (.45, .46, .09, .085, "#eefaff", 1)],
    "fx-flare": [(.29, .22, .28, .36, "#ffad52", .8), (.29, .22, .095, .13, "#fffde7", 1),
                 (.29, .22, .29, .013, "#fff7c9", .9), (.52, .54, .04, .06, "#fffaa4", .52),
                 (.69, .78, .11, .15, "#6df5ed", .44)],
    "fx-leak": [(.12, .7, .5, 1.3, "#ff3415", .94), (.13, .84, .26, 1.2, "#ffae27", .92),
                (.15, .92, .1, .8, "#fff6bb", .97)],
}


def _particle_tile(preset, w, h, strength):
    """Two identical tiles let FFmpeg scroll a single still instead of a PNG sequence."""
    count, _, color = _PARTICLES[preset]
    if preset == "fx-bokeh":
        strength *= .46
    image = Image.new("RGBA", (w, 2 * h))
    draw = ImageDraw.Draw(image)
    side = min(w, h)
    for i in range(1, count + 1):
        x = (i * .618034 % 1) * w
        y = (i * .414214 % 1) * h
        size = .4 + i * .732051 % 1
        fill = (*color, round(255 * strength * (.4 + i * .236068 % .6)))
        for cy in (y - h, y, y + h, y + 2 * h):
            if preset == "fx-rain":
                draw.line((x, cy, x - size * side * .009, cy + size * side * .036), fill, max(1, round(side * .0014)))
            elif preset == "fx-petals":
                r = size * side * .013
                a, b = math.cos(i * 2) * r, math.sin(i * 2) * r
                draw.polygon([(x + a * math.cos(t) - .46 * b * math.sin(t),
                               cy + b * math.cos(t) + .46 * a * math.sin(t))
                              for t in (j * math.pi / 8 for j in range(16))], fill)
            else:
                r = size * side * (.053 if preset == "fx-bokeh" else .005)
                draw.ellipse((x - r, cy - r, x + r, cy + r), fill)
    return image.filter(ImageFilter.GaussianBlur(.003 * side)) if preset == "fx-bokeh" else image


def _light(preset, w, h, strength):
    image = Image.new("RGBA", (w, h))
    edge = preset == "fx-vignette"
    # Pillow reaches full intensity at the square's corners. Canvas gradients
    # reach it at the radius, i.e. the midpoint of each side.
    distances = (min(255, i * math.sqrt(2)) for i in range(256))
    ramp = Image.radial_gradient("L").point([
        round(strength * (max(0, (d - .36 * 255) / .64) if edge else 255 - d)) for d in distances
    ])
    spots = _MOVING_LIGHTS.get(preset)
    if not spots:
        diagonal = math.hypot(w, h)
        spots = [(x, y, diagonal * r / w, diagonal * r / h, color, 1) for x, y, r, color in _LIGHTS[preset]]
    for x, y, rx, ry, color, alpha in spots:
        sx, sy = 128 / (w * rx), 128 / (h * ry)
        transform = (sx, 0, 128 - x * w * sx, 0, sy, 128 - y * h * sy)
        mask = ramp.point(lambda v: v * alpha).transform(
            (w, h), Image.Transform.AFFINE, transform, Image.Resampling.BILINEAR,
            fillcolor=round(strength * 255) if edge else 0)
        layer = Image.new("RGBA", (w, h), color)
        layer.putalpha(mask)
        image.alpha_composite(layer)
    return image


def _grain(w, h, strength):
    # Use the same 128px tile as the preview and scroll it by whole pixels.
    seed = 17
    pixels = bytearray()
    for _ in range(128 * 128):
        seed = (1664525 * seed + 1013904223) & 0xffffffff
        pixels.append(seed >> 24)
    tile = Image.frombytes("L", (128, 128), bytes(pixels))
    image = Image.new("L", (w + 128, h + 128))
    for y in range(0, h + 128, 128):
        for x in range(0, w + 128, 128):
            image.paste(tile, (x, y))
    image.putalpha(round(255 * strength * .25))
    return image


def _film_marks(preset, w, h, strength):
    vhs = preset == "fx-vhs"
    image = Image.new("RGBA", (w, 2 * h))
    draw = ImageDraw.Draw(image)
    for i in range(1, 41 if vhs else 91):
        x = int((i * .618034 % 1) * w)
        y = int((i * .414214 % 1) * (.09 if vhs else 1) * h)
        alpha = round(255 * strength * (.2 + i * .73 % .5))
        width = max(1, round(w * (.06 + i * .13 % .4 if vhs else .0014)))
        height = max(1, round(h * (.002 if vhs else .003 if i % 8 else .2)))
        for top in (y - h, y, y + h):
            draw.rectangle((x, top, x + width - 1, top + height - 1), (255, 255, 255, alpha))
    return image


def _frame(preset, w, h, strength):
    image = Image.new("RGBA", (w, h))
    draw = ImageDraw.Draw(image)
    side = min(w, h)
    alpha = round(255 * strength)
    white, black = (255, 255, 255, alpha), (0, 0, 0, alpha)
    if preset == "fx-scan":
        step = max(3, int(h / 100 + .5))
        for y in range(0, h, step):
            draw.rectangle((0, y, w, y + max(1, int(step / 4 + .5)) - 1), black)
    elif preset == "fx-finder":
        pad, arm, line = .06 * side, .13 * side, max(1, round(.006 * side))
        for x, dx in ((pad, 1), (w - pad, -1)):
            for y, dy in ((pad, 1), (h - pad, -1)):
                draw.line((x + dx * arm, y, x, y, x, y + dy * arm), white, line)
        x, y, r = w - 2 * pad, 2 * pad, .019 * side
        draw.ellipse((x - r, y - r, x + r, y + r), (255, 69, 69, alpha))
    elif preset == "fx-matte":
        draw.rectangle((0, 0, w - 1, h - 1), outline=white, width=max(1, round(.045 * side)))
    elif preset in ("fx-film", "fx-cinema"):
        bar = max(1, int((.085 * side if preset == "fx-film" else .115 * h) + .5))
        for y in (0, h - bar):
            draw.rectangle((0, y, w, y + bar - 1), black)
            if preset == "fx-film":
                x = .25 * bar
                while x < w:
                    draw.rectangle((round(x), y + round(.27 * bar), round(x + .72 * bar) - 1, y + round(.73 * bar) - 1), white)
                    x += 1.25 * bar
    else:
        raise ValueError(f"Unknown video effect: {preset}")
    return image


def _focus(preset, strength, side, start, end, fps, tag, enable):
    first, last = round(start * fps), round(end * fps) - 1
    radius = side * .03 * strength
    if first == last:
        return f"gblur=sigma={radius}:steps=3:enable='{enable}'"
    # Anchor both endpoints to actual frames, including for range exports.
    frame = f"floor(T*{fps}+.5)"
    at = f"{last}-{frame}" if preset == "fx-focus-in" else f"{frame}-{first}"
    sigma = f"{radius}*(.5-.5*cos(PI*({at})/{last-first}))"
    # FFmpeg 6.0 addresses a named filter by id, 7.1 by filter@id.
    commands = ", ".join(f"[expr] {target} {axis} {sigma}"
                         for target in (tag, f"gblur@{tag}") for axis in ("sigma", "sigmaV"))
    interval = f"{max(0, first-.5)/fps:.9f}-{(last+.5)/fps:.9f}"
    sharp = last if preset == "fx-focus-in" else first
    return (f"sendcmd=c='{interval} {commands}',"
            f"gblur@{tag}=sigma={radius}:steps=3:enable='({enable})*not(eq(n,{sharp}))'")


def _in_aperture(preset, x, y):
    if preset == "fx-bokeh-heart":
        u, v = x * 1.15, .12 - y * 1.14
        return (u*u + v*v - 1) ** 3 <= u*u * v**3
    if preset == "fx-bokeh-star":
        a = math.pi / 5
        t = abs(abs(math.atan2(x, -y)) % (2*a) - a)
        return math.hypot(x, y) * (math.cos(a-t) + 2.4 * math.sin(a-t)) <= 1
    if preset == "fx-bokeh-hex":
        return abs(y) <= .866 and abs(x) + abs(y) / math.sqrt(3) <= 1
    return x*x + y*y <= 1


def _bokeh(preset, strength, w, h, tag, input_index, enable):
    # Keep the light map and aperture proportional at every output resolution.
    scale = 192 / min(w, h)
    mw, mh = int(w * scale + .5), int(h * scale + .5)
    radius = 12
    mask = Image.new("RGB", (2 * radius + 1, 2 * radius + 1))
    for y in range(-radius, radius + 1):
        for x in range(-radius, radius + 1):
            if _in_aperture(preset, x / radius, y / radius):
                # morpho reflects the structuring element during dilation.
                mask.putpixel((radius - x, radius - y), (255, 255, 255))
    chain = (f"format=gbrp,split[{tag}src][{tag}in];"
             f"[{tag}in]scale={mw}:{mh}:flags=area,split[{tag}small][{tag}avg];"
             f"[{tag}avg]gblur=sigma=5:steps=3:enable='{enable}'[{tag}mean];"
             f"[{tag}small][{tag}mean]blend=all_expr='clip((A-.65*B-112)*2.1,0,255)':enable='{enable}'[{tag}lights];"
             f"[{input_index}:v]format=gbrp[{tag}mask];"
             f"[{tag}lights][{tag}mask]morpho=mode=dilate:structure=first:enable='{enable}',"
             f"scale={w}:{h}:flags=bilinear,gblur=sigma={.65*w/mw}:steps=3:enable='{enable}'[{tag}out];"
             f"[{tag}src][{tag}out]blend=all_mode=screen:all_opacity={strength}:enable='{enable}'")
    return chain, mask


def _camera(preset, strength, start, end, fps):
    # perspective counts input frames from 1, including disabled frames.
    t = f"((in-1)/{fps}-{start})"
    progress = f"({t}/{end-start})"
    zoom, x, y = ".095", "0", "0"
    if preset == "fx-push":
        zoom = f".17*{progress}"
    elif preset == "fx-pull":
        zoom = f".17*(1-{progress})"
    elif preset == "fx-breath":
        zoom = f".055*(1-cos({t}*2.5))"
    elif preset == "fx-beat":
        zoom = f".14*(.5+.5*cos({t}*PI*4))^4"
    elif preset == "fx-zoom-echo":
        zoom = f"(.105+.065*sin({t}*4))"
        strength = 1
    elif preset == "fx-shake":
        zoom = ".028"
        x, y = f".65*sin({t}*24)+.35*cos({t}*41)", f".7*cos({t}*31)+.3*sin({t}*47)"
    elif preset == "fx-sway":
        x = f"sin({t}*2)"
    elif preset == "fx-rise":
        y = f"1-2*{progress}"
    elif preset == "fx-orbit":
        x, y = f"cos({t}*3)", f"sin({t}*3)"
    else:
        return None
    inset = f"({strength}*{zoom})"
    left, right = f"W*{inset}*(1+({x}))", f"W*(1-{inset}*(1-({x})))"
    top, bottom = f"H*{inset}*(1+({y}))", f"H*(1-{inset}*(1-({y})))"
    return (f"perspective=x0='{left}':y0='{top}':x1='{right}':y1='{top}':"
            f"x2='{left}':y2='{bottom}':x3='{right}':y3='{bottom}':eval=frame")


def _split(preset, tag):
    cols = 1 if preset == "fx-mirror-y" else 2
    rows = 1 if preset == "fx-mirror-x" else 2
    tile = preset == "fx-quad"
    chain = "scale=iw/2:ih/2" if tile else f"crop=iw/{cols}:ih/{rows}:0:0"
    for axis, count in (("h", cols), ("v", rows)):
        if count == 1:
            continue
        pair = tag + axis
        flip = "null" if tile else axis + "flip"
        chain += f",split[{pair}a][{pair}b];[{pair}b]{flip}[{pair}c];[{pair}a][{pair}c]{axis}stack"
    return chain


def _displace(preset, w, h, strength, clock, tag, enable):
    strips = preset == "fx-tear"
    step = f"floor({clock}*8+.0001)"
    shift = max(1, int(w * .087 * strength + .5))
    bw = w - shift if strips else max(1, int(w * .23 + .5))
    chain = "format=yuv444p"
    for i in range(2 if strips else 5):
        bh = max(1, int(h * (.044 if i % 2 else .092) + .5))
        dx = -shift if i % 2 else shift
        x = "0" if strips else f"floor({w-bw-shift}*mod({i*37}+{step}*23,97)/97)"
        phase = f"(.5+.48*sin({clock}*7+{i*3}))" if strips else f"(mod({i*29}+{step}*41,101)/101)"
        y = f"floor({h-bh}*{phase})"
        key = f"{tag}b{i}"
        chain += (f",split[{key}src][{key}in];[{key}in]crop={bw}:{bh}:x='{x}+{max(0,-dx)}':y='{y}'[{key}cut];"
                  f"[{key}src][{key}cut]overlay=format=yuv444:x='{x}+{max(0,dx)}':y='{y}':enable='{enable}'")
    return chain


def video_effect_filter(effect, width, height, fps, enable, index, input_index):
    """Return one compositing step and its optional static RGBA input."""
    preset, strength, start = effect["preset"], effect["strength"], effect["start"]
    tag = f"fx{index}"
    clock = f"(t-{start})"
    if preset in ("fx-focus-in", "fx-focus-out"):
        return _focus(preset, strength, min(width, height), start, effect["end"], fps, tag, enable), None
    if preset in ("fx-bokeh-heart", "fx-bokeh-star", "fx-bokeh-hex", "fx-bokeh-round"):
        return _bokeh(preset, strength, width, height, tag, input_index, enable)
    image = None
    chain = _camera(preset, strength, start, effect["end"], fps)
    if preset in ("fx-blocks", "fx-tear"):
        return _displace(preset, width, height, strength, clock, tag, enable), None
    if preset in ("fx-rgb", "fx-vhs"):
        shift = max(1, min(255, int(width * (.008 if preset == "fx-vhs" else .024) * strength + .5)))
        chain = f"rgbashift=rh={shift}:bh={-shift}"
        if preset == "fx-vhs":
            image = _film_marks(preset, width, height, strength)
            chain += f":enable='{enable}'[{tag}rgb];[{tag}rgb][{input_index}:v]overlay=y='H*(mod({clock}*.36,1)-1)'"
    elif preset == "fx-sepia":
        matrix = (.393, .769, .189, .349, .686, .168, .272, .534, .131)
        terms = [f"{channel}={value*strength + (1-strength if channel[0] == channel[1] else 0)}"
                 for channel, value in zip(("rr", "rg", "rb", "gr", "gg", "gb", "br", "bg", "bb"), matrix)]
        chain = "colorchannelmixer=" + ":".join(terms)
    elif preset == "fx-mono":
        chain = f"hue=s={1-strength}"
    elif preset == "fx-negative":
        invert = f"val*{1-2*strength}+{255*strength}"
        chain = f"lutrgb=r='{invert}':g='{invert}':b='{invert}'"
    elif preset in ("fx-mosaic", "fx-mirror-x", "fx-mirror-y", "fx-mirror-xy", "fx-quad",
                    "fx-zoom-echo", "fx-double", "fx-flash", "fx-dip", "fx-bloom", "fx-silk"):
        mode = "normal"
        fmt = "yuv444p"
        if preset in ("fx-bloom", "fx-silk"):
            fmt = "gbrp"
            mode = "screen" if preset == "fx-bloom" else "multiply"
            transform = f"gblur=sigma={max(1, min(width, height)*.022)}:steps=3:enable='{enable}'"
            opacity = .82 * strength
        elif preset in ("fx-flash", "fx-dip"):
            first, end = round(start * fps), round(effect["end"] * fps)
            peak = (first + end) // 2
            color = "white" if preset == "fx-flash" else "black"
            transform = (f"fade=t=out:color={color}:s={first}:n={max(1, peak-first)}:enable='gte(n,{first})*lt(n,{peak})',"
                         f"fade=t=in:color={color}:s={peak}:n={end-peak}:enable='gte(n,{peak})*lt(n,{end})'")
            opacity = 1 - strength
        elif preset in ("fx-double", "fx-zoom-echo"):
            transform = f"hflip=enable='{enable}'" if preset == "fx-double" else f"{chain}:enable='{enable}'"
            opacity = 1 - strength * (.5 if preset == "fx-double" else .55)
        elif preset == "fx-mosaic":
            block = max(1, .064 * min(width, height) * strength)
            cols, rows = int(width / block + .5), int(height / block + .5)
            transform = f"scale={cols}:{rows}:flags=area,scale={width}:{height}:flags=neighbor"
            opacity = 0
        else:
            transform = _split(preset, tag)
            opacity = 1 - strength
        # Keep the original on the first blend input so disabled frames pass through.
        chain = (f"format={fmt},split[{tag}src][{tag}in];[{tag}in]{transform}[{tag}out];"
                 f"[{tag}src][{tag}out]blend=all_mode={mode}:all_opacity={opacity}")
    elif chain is None:
        x = y = "0"
        if preset in _PARTICLES:
            image = _particle_tile(preset, width, height, strength)
            speed = _PARTICLES[preset][1]
            y = f"H*(mod(mod((t-{start})*{speed},1)+1,1)-1)"
        elif preset == "fx-grain":
            image = _grain(width, height, strength)
            x = f"-mod(floor({clock}*12+.0001)*46,128)"
            y = f"-mod(floor({clock}*12+.0001)*74,128)"
        elif preset == "fx-scratches":
            image = _film_marks(preset, width, height, strength)
            y = f"H*(mod({clock}*.67,1)-1)"
        elif preset in _LIGHTS or preset in _MOVING_LIGHTS:
            image = _light(preset, width, height, strength)
            if preset == "fx-streak":
                y = f"H*.18*sin({clock}*1.8)"
            elif preset == "fx-flare":
                x = f"W*.13*sin({clock}*1.5)"
            elif preset == "fx-leak":
                x = f"W*(-.27+.22*sin({clock}*2.3))"
        else:
            image = _frame(preset, width, height, strength)
        chain = f"[{input_index}:v]overlay=x='{x}':y='{y}':eof_action=repeat"
    return f"{chain}:enable='{enable}'", image
