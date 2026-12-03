"""Per-clip color grading, shared in project coordinates with the timeline preview."""

import os

import numpy as np


_ANGLES = (0, 30, 60, 120, 180, 240, 270, 310)
_BANDS = ("red", "orange", "yellow", "green", "cyan", "blue", "purple", "magenta")
_HSL = {f"{band}_{axis}" for band in _BANDS for axis in ("hue", "sat", "light")}
_BASIC = {"temperature", "tint", "saturation", "brightness", "contrast", "highlights",
          "shadows", "brilliance", "sharpen", "grain", "fade", "vignette"}


def active_adjustments(raw):
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return {}
    result = {}
    for key in (_BASIC | _HSL) & raw.keys():
        value = raw[key]
        low = 0 if key in ("sharpen", "grain", "fade") else -100
        if type(value) in (int, float) and np.isfinite(value):
            value = max(low, min(100, value))
            if value:
                result[key] = value
    return result


def adjustment_cube(state, size=17):
    v = {key: value / 100 for key, value in state.items()}
    axis = np.linspace(0, 1, size)
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
    rgb = np.stack((r, g, b), axis=-1)
    if _HSL.intersection(v):
        hi, lo = rgb.max(axis=-1), rgb.min(axis=-1)
        chroma = hi - lo
        d = np.where(chroma > 0, chroma, 1)
        hue = (np.where(r == hi, (g-b)/d, np.where(g == hi, 2+(b-r)/d, 4+(r-g)/d)) * 60) % 360
        def band_values(key):
            return np.interp(hue, _ANGLES, [v.get(f"{band}_{key}", 0) for band in _BANDS], period=360)
        light = (hi + lo) / 2
        sat = np.clip(chroma / np.maximum(1e-12, 1-abs(2*light-1)) * (1+band_values("sat")), 0, 1)
        light = np.clip(light + band_values("light") * 0.35 * np.minimum(1, chroma*4), 0, 1)
        hue = (hue + band_values("hue") * 45) / 60
        c = (1-abs(2*light-1))*sat
        rgb = np.stack([light+c*(np.clip(abs((hue+shift)%6-3)-1, 0, 1)-0.5)
                        for shift in (0, 4, 2)], axis=-1)
    temp, tint = v.get("temperature", 0)*0.13, v.get("tint", 0)*0.10
    rgb += (temp+tint/2, -tint, -temp+tint/2)
    luma = rgb @ [0.2126, 0.7152, 0.0722]
    y = np.clip(luma, 0, 1)
    lift = (v.get("brightness", 0)*0.32 + v.get("highlights", 0)*0.36*y**3
            + v.get("shadows", 0)*0.36*(1-y)**3 + v.get("brilliance", 0)*0.22*np.sin(np.pi*y))
    rgb = luma[..., None] + (rgb-luma[..., None])*(1+v.get("saturation", 0))
    rgb = (rgb-0.5)*2**(v.get("contrast", 0)*1.5) + 0.5 + lift[..., None]
    fade = v.get("fade", 0)
    return np.clip(rgb*(1-0.32*fade)+0.20*fade, 0, 1)


def grain_vignette_filter(grain, vignette, start_frame=0):
    gain, noise = "1", "0"
    if vignette:
        gain = f"(1-({vignette*2})*(pow((X+0.5)/W-0.5,2)+pow((Y+0.5)/H-0.5,2)))"
    if grain:
        seed = f"mod(37*X+17*Y+13*mod(N+{start_frame},251),251)"
        noise = f"(mod(({seed}+19)*({seed}+71)+mod(X,251),251)/250-0.5)*{grain*255}"
    planes = [f"{p}='clip({p}(X,Y)*{gain}+{noise},0,255)'" for p in "rgb"]
    return "geq=" + ":".join(planes) + ":a='alpha(X,Y)':interpolation=nearest"


def adjustment_filters(state, start_frame, cube_directory, cube_paths):
    chain = ["format=gbrap"]
    if "sharpen" in state:
        k = round(state["sharpen"]*0.5)
        matrix = f"0 {-k} 0 {-k} {100+4*k} {-k} 0 {-k} 0"
        planes = [f"{i}m='{matrix}':{i}rdiv=0.01" for i in range(3)]
        chain.append("convolution=" + ":".join(planes))
    color = {k:v for k,v in state.items() if k not in ("sharpen", "grain", "vignette")}
    if color:
        key = tuple(sorted(color.items()))
        if key not in cube_paths:
            cube = adjustment_cube(color)
            path = os.path.join(cube_directory, f"grade_{len(cube_paths)}.cube")
            cube_paths[key] = path
            with open(path, "w", encoding="ascii") as stream:
                stream.write(f"LUT_3D_SIZE {len(cube)}\n")
                np.savetxt(stream, cube.reshape(-1, 3), fmt="%.7f")
        escaped = cube_paths[key].replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
        chain.append(f"lut3d=file='{escaped}':interp=trilinear")
    if "grain" in state or "vignette" in state:
        chain.append(grain_vignette_filter(state.get("grain", 0)*0.0022, state.get("vignette", 0)*0.008, start_frame))
    return ",".join(chain) + ","
