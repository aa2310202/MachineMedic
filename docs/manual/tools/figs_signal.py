# SPDX-License-Identifier: MIT
"""Plots of Chapters 3, 9 and 10: signals and spectra computed with the firmware's conventions.

The signals are simulated (a pump at 1,482 RPM with unbalance and an outer-race bearing defect, like the demo
machine of the device screens) and every plot says so.  Spectra are RMS amplitude per FFT bin, Hann window,
amplitude corrected; band values are sqrt(sum of squares / ENBW), as in the firmware.
"""
from __future__ import annotations

import numpy as np

from figkit import (ACCENT, AQUA, BLUE, FULL_W, GREEN, INK, INK2, INK3, MAGENTA, NAVY, ORANGE, RED, RULE, TINT,
                    T_AQUA, T_BLUE, T_ORANGE, T_VIOLET, T_YELLOW, VIOLET, YELLOW, Z_A, Z_B, Z_C, Z_D, figure, mpl, panel)

FS, N = 800.0, 2048
F1 = 24.7                          # running speed, Hz (1,482 RPM)
BPFO = 3.585 * F1                  # outer-race defect frequency of a 6205 bearing
G = 9806.65                        # mm/s^2 per g
ENBW_HANN = 1.5


def demo_signal(fs: float = FS, n: int = N, seed: int = 3, impacts: float = 1.0, noise: float = 1.0,
                max_order: int = 8):
    """Acceleration (g) of the demo pump on the radial axis: shaft harmonics, bearing impacts, sensor noise."""
    rng = np.random.default_rng(seed)
    t = np.arange(n) / fs
    vel = {1: 3.90, 2: 1.10, 3: 0.45, 4: 0.30, 5: 0.10, 6: 0.20, 7: 0.08, 8: 0.06}   # mm/s RMS per order
    if impacts:
        vel[BPFO / F1] = 0.21                              # the bearing tone itself (3.59X)
    x = np.zeros(n)
    for k, v in vel.items():
        if k > max_order:
            continue
        f = k * F1
        a = v * 2 * np.pi * f / G * np.sqrt(2)             # g peak
        x += a * np.sin(2 * np.pi * f * t + rng.uniform(0, 2 * np.pi))
    # bearing: one impact per ball pass rings a structural mode at 270 Hz
    if impacts:
        period = 1.0 / BPFO
        k = np.arange(0, t[-1] / period + 1)
        ring = np.zeros(n)
        for tk in k * period + 0.003:
            tk += rng.normal(0, 0.0002)
            m = t >= tk
            ring[m] += (0.07 * (1 + 0.15 * rng.normal())) * np.exp(-(t[m] - tk) * 420) * np.sin(
                2 * np.pi * 270 * (t[m] - tk))
        x += impacts * ring
    x += noise * rng.normal(0, 0.0086, n)                   # ADXL345 Z: 430 ug/sqrt(Hz) over 400 Hz
    return t, x


def window(name: str, n: int) -> np.ndarray:
    k = 2 * np.pi * np.arange(n) / n
    if name == "hann":
        return 0.5 - 0.5 * np.cos(k)
    if name == "hamming":
        return 0.54 - 0.46 * np.cos(k)
    if name == "blackman":
        return 0.42 - 0.5 * np.cos(k) + 0.08 * np.cos(2 * k)
    if name == "flattop":
        return (0.21557895 - 0.41663158 * np.cos(k) + 0.277263158 * np.cos(2 * k) - 0.083578947 * np.cos(3 * k)
                + 0.006947368 * np.cos(4 * k))
    return np.ones(n)


def spectrum(x: np.ndarray, fs: float, win: str = "hann"):
    """Frequencies and RMS amplitude per bin (amplitude-corrected window)."""
    n = len(x)
    w = window(win, n)
    X = np.fft.rfft((x - x.mean()) * w)
    amp = 2 * np.abs(X) / w.sum() / np.sqrt(2)
    return np.fft.rfftfreq(n, 1 / fs), amp


def velocity(f: np.ndarray, a: np.ndarray) -> np.ndarray:
    v = np.zeros_like(a)
    v[1:] = a[1:] * G / (2 * np.pi * f[1:])
    return v


def _sim_note(ax, where: str = "right") -> None:
    x, ha = (0.995, "right") if where == "right" else (0.005, "left")
    ax.text(x, 1.03, "simulated signal", transform=ax.transAxes, ha=ha, va="bottom", fontsize=6.4, color=INK3,
            style="italic")


def _sim_fig(fig) -> None:
    """Says in the figure itself that the signal is simulated."""
    fig.text(1.0, -0.005, "simulated signal", ha="right", va="top", fontsize=6.4, color=INK3, style="italic")


def _label(ax, x, y, s, dx=0, dy=6, color=INK, size=7.2, ha="center", weight="normal"):
    ax.annotate(s, (x, y), xytext=(dx, dy), textcoords="offset points", ha=ha, va="bottom", fontsize=size,
                color=color, fontweight=weight)


# --------------------------------------------------------------------------- Chapter 3
@figure("time-features")
def time_features():
    plt = mpl()
    fig, axes = plt.subplots(1, 2, figsize=(FULL_W, 2.25), sharey=True)
    t, smooth = demo_signal(impacts=0.0, seed=5)
    rng = np.random.default_rng(11)
    t2 = np.arange(N) / FS
    imp = 0.02 * np.sin(2 * np.pi * F1 * t2) + rng.normal(0, 0.008, N)
    for tk in np.arange(0.004, t2[-1], 3 / BPFO):
        m = t2 >= tk
        imp[m] += 0.36 * np.exp(-(t2[m] - tk) * 300) * np.sin(2 * np.pi * 270 * (t2[m] - tk))
    for ax, x, title in ((axes[0], smooth, "a|Smooth: unbalance"), (axes[1], imp, "b|Impacting: a bearing defect")):
        sl = slice(0, 256)
        xs = x[sl] - x.mean()
        rms = np.sqrt(np.mean((x - x.mean()) ** 2))
        pk = np.max(np.abs(x - x.mean()))
        kurt = np.mean((x - x.mean()) ** 4) / rms ** 4
        ax.axhspan(-rms, rms, color=T_BLUE, lw=0)
        ax.plot(t[sl] * 1000, xs, color=BLUE, lw=1.0)
        ax.axhline(pk, color=ORANGE, lw=0.9, ls=(0, (4, 2)))
        panel(ax, *title.split("|"))
        ax.set_xlabel("time (ms)")
        ax.set_xlim(0, 320)
        ax.text(316, rms, "RMS", ha="right", va="bottom", fontsize=7, color=ACCENT)
        ax.text(316, pk, "peak", ha="right", va="bottom", fontsize=7, color="#b4500f")
        ax.text(0.02, 0.04, f"RMS {rms:.3f} g  ·  peak {pk:.3f} g\ncrest factor {pk / rms:.1f}  ·  kurtosis {kurt:.1f}",
                transform=ax.transAxes, fontsize=7.4, color=INK, va="bottom", linespacing=1.5,
                bbox=dict(boxstyle="round,pad=0.35", fc="white", ec=RULE, lw=0.5))
    axes[0].set_ylabel("acceleration (g)")
    axes[0].set_ylim(-0.42, 0.42)
    fig.tight_layout(w_pad=1.2)
    _sim_fig(fig)
    return fig


@figure("time-to-spectrum")
def time_to_spectrum():
    plt = mpl()
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(FULL_W, 2.35), gridspec_kw={"width_ratios": [1, 1.45]})
    t, x = demo_signal()
    a1.plot(t[:256] * 1000, x[:256], color=BLUE, lw=0.9)
    panel(a1, "a", "Waveform: 0.32 s of the record")
    a1.set_xlabel("time (ms)")
    a1.set_ylabel("acceleration (g)")
    a1.set_xlim(0, 320)
    f, a = spectrum(x, FS)
    a2.plot(f, a, color=BLUE, lw=0.9)
    a2.fill_between(f, a, color=T_BLUE, lw=0)
    panel(a2, "b", "Spectrum of the whole 2.56 s record")
    a2.set_xlabel("frequency (Hz)")
    a2.set_ylabel("acceleration (g RMS per bin)")
    a2.set_xlim(0, 360)
    a2.set_ylim(0, 0.078)
    for k, name in ((1, "1X\n24.7 Hz"), (2, "2X"), (3, "3X"), (4, "4X"), (6, "6X")):
        i = int(round(k * F1 / (FS / N)))
        j = i - 2 + int(np.argmax(a[i - 2:i + 3]))
        _label(a2, f[j], a[j], name, dy=3, size=7)
    i = int(round(BPFO / (FS / N)))
    j = i - 2 + int(np.argmax(a[i - 2:i + 3]))
    a2.annotate("bearing tone\n88.6 Hz = 3.59X", (f[j], a[j] + 0.001), xytext=(112, 0.052), fontsize=7,
                color="#b4500f", ha="left", va="center",
                arrowprops=dict(arrowstyle="-", color="#b4500f", lw=0.6, shrinkA=2, shrinkB=1))
    a2.axvspan(225, 320, color=T_ORANGE, lw=0, alpha=0.6)
    a2.text(272, 0.03, "ringing of the\nstructure after\neach impact", ha="center", va="bottom", fontsize=6.8,
            color="#b4500f")
    fig.tight_layout(w_pad=1.4)
    _sim_fig(fig)
    return fig


@figure("windows")
def windows():
    plt = mpl()
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(FULL_W, 2.4), gridspec_kw={"width_ratios": [1, 1.25]})
    n = 512
    names = [("rect", "Rect", INK3, (0, (1, 1.5))), ("hann", "Hann", BLUE, "-"), ("hamming", "Hamming", INK2, (0, (5, 2))),
             ("blackman", "Blackman", INK, (0, (6, 2, 1, 2))), ("flattop", "Flat-top", ORANGE, "-")]
    for key, lab, col, ls in names:
        a1.plot(np.arange(n) / n, window(key, n), color=col, lw=1.1, ls=ls, label=lab)
    panel(a1, "a", "The five windows")
    a1.set_xlabel("position in the record")
    a1.set_ylabel("weight")
    a1.set_xticks([0, 0.5, 1])
    a1.set_xticklabels(["start", "middle", "end"])
    a1.legend(loc="upper center", ncol=3, handlelength=2.4, labelspacing=0.25, columnspacing=1.0, fontsize=7)
    a1.set_ylim(-0.12, 1.62)
    a1.set_yticks([0, 0.5, 1.0])
    # reading error against the position of the tone between two bins (the window's own spectrum)
    delta = np.linspace(0, 0.5, 51)
    idx = np.arange(n)
    ends = []
    for key, lab, col, ls in names:
        w = window(key, n)
        err = [(abs(np.sum(w * np.exp(-2j * np.pi * dlt * idx / n))) / w.sum() - 1) * 100 for dlt in delta]
        a2.plot(delta, err, color=col, lw=1.1, ls=ls)
        ends.append([err[-1], lab, col])
    ends.sort(key=lambda e: -e[0])
    ypos = None
    for val, lab, col in ends:                              # labels at the line ends, kept apart
        ypos = val if ypos is None else min(val, ypos - 3.6)
        a2.text(0.508, ypos, f"{lab} {val:+.1f} %".replace("-", "\u2212"), fontsize=7, color=col, va="center")
    panel(a2, "b", "Reading of a tone between two lines")
    a2.set_xlabel("distance of the tone from the nearest line (lines)")
    a2.set_ylabel("amplitude error (%)")
    a2.set_xlim(0, 0.74)
    a2.set_xticks([0, 0.1, 0.2, 0.3, 0.4, 0.5])
    a2.set_ylim(-40, 5)
    fig.tight_layout(w_pad=1.4)
    return fig


@figure("acc-vel-disp")
def acc_vel_disp():
    plt = mpl()
    fig, axes = plt.subplots(3, 1, figsize=(FULL_W, 3.5), sharex=True)
    t, x = demo_signal()
    f, a = spectrum(x, FS)
    v = velocity(f, a)
    dsp = np.zeros_like(v)
    dsp[1:] = v[1:] / (2 * np.pi * f[1:]) * 1000 * 2 * np.sqrt(2)       # um peak-to-peak
    m = f >= 5
    rows = [(a, "Acceleration", "g RMS", BLUE, T_BLUE, "favours high frequencies: impacts, bearings, gears"),
            (v, "Velocity", "mm/s RMS", ORANGE, T_ORANGE, "the ISO quantity: running-speed faults, 10 to 1,000 Hz"),
            (dsp, "Displacement", "µm peak-to-peak", AQUA, T_AQUA, "favours low frequencies: slow machines, clearances")]
    for ax, (y, name, unit, col, tint, note) in zip(axes, rows):
        ax.plot(f[m], y[m], color=col, lw=0.9)
        ax.fill_between(f[m], y[m], color=tint, lw=0)
        ax.set_ylabel(unit, fontsize=7.4)
        ax.set_xlim(0, 360)
        ax.set_ylim(0, y[m].max() * 1.3)
        ax.text(0.99, 0.9, name, transform=ax.transAxes, ha="right", va="top", fontsize=8.4, fontweight="bold")
        ax.text(0.99, 0.72, note, transform=ax.transAxes, ha="right", va="top", fontsize=7.2, color=INK2)
        ax.yaxis.set_label_coords(-0.07, 0.5)
    axes[2].set_xlabel("frequency (Hz)")
    for k in (1, 2, 3, 4):
        i = int(round(k * F1 / (FS / N)))
        axes[1].text(k * F1 + 2, v[i - 2:i + 3].max(), f"{k}X", fontsize=7, va="center", ha="left")
    i = int(round(BPFO / (FS / N)))
    axes[0].annotate("bearing tone 3.59X", (BPFO, a[i - 2:i + 3].max()), xytext=(108, 0.05), fontsize=7,
                     color="#b4500f", va="center",
                     arrowprops=dict(arrowstyle="-", color="#b4500f", lw=0.6, shrinkA=2, shrinkB=1))
    fig.tight_layout(h_pad=0.5)
    _sim_fig(fig)
    return fig


ISO_ROWS = [("ISO I  <15 kW", 0.71, 1.8, 4.5), ("ISO II  15–75 kW", 1.12, 2.8, 7.1),
            ("ISO III  large, rigid", 1.8, 4.5, 11.2), ("ISO IV  large, soft", 2.8, 7.1, 18.0),
            ("G2 rigid", 1.4, 2.8, 4.5), ("G2 flexible", 2.3, 4.5, 7.1),
            ("G1 rigid", 2.3, 4.5, 7.1), ("G1 flexible", 3.5, 7.1, 11.0)]


@figure("iso-zones")
def iso_zones():
    plt = mpl()
    fig, ax = plt.subplots(figsize=(FULL_W, 3.3))
    lo, hi = 0.28, 45.0
    cols = [Z_A, Z_B, Z_C, Z_D]
    ypos = [8.9, 7.9, 6.9, 5.9, 3.9, 2.9, 1.9, 0.9]          # two groups with a heading above each
    for i, (name, ab, bc, cd) in enumerate(ISO_ROWS):
        y = ypos[i]
        edges = [lo, ab, bc, cd, hi]
        for j in range(4):
            ax.barh(y, edges[j + 1] - edges[j], left=edges[j], height=0.66, color=cols[j], lw=0)
            ax.text(np.sqrt(edges[j] * edges[j + 1]), y, "ABCD"[j], ha="center", va="center", color="white",
                    fontsize=8, fontweight="bold")
        for e in (ab, bc, cd):
            ax.plot([e, e], [y - 0.33, y + 0.33], color="white", lw=1.6)
            ax.text(e, y + 0.36, f"{e:g}", ha="center", va="bottom", fontsize=6.4, color=INK2)
    ax.set_yticks(ypos)
    ax.set_yticklabels([r[0] for r in ISO_ROWS], fontsize=7.8)
    ax.set_xscale("log")
    ax.set_xlim(lo, hi)
    ticks = [0.28, 0.45, 0.71, 1.12, 1.8, 2.8, 4.5, 7.1, 11.2, 18, 28, 45]
    ax.set_xticks(ticks)
    ax.set_xticklabels([f"{t:g}" for t in ticks])
    ax.minorticks_off()
    ax.set_xlabel("overall vibration velocity (mm/s RMS, 10 to 1,000 Hz)")
    ax.grid(False)
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    ax.set_ylim(0.4, 10.3)
    ax.text(lo, 9.72, "ISO 10816-1 machine classes (ISO 2372 values)", ha="left", va="bottom", fontsize=7.6,
            color=INK, fontweight="bold")
    ax.text(lo, 4.72, "ISO 10816-3 machine groups: 2 = 15 to 300 kW, 1 = 300 kW to 50 MW", ha="left", va="bottom",
            fontsize=7.6, color=INK, fontweight="bold")
    fig.tight_layout()
    return fig


@figure("speed-search")
def speed_search():
    plt = mpl()
    fig, ax = plt.subplots(figsize=(FULL_W, 2.35))
    t, x = demo_signal()
    f, a = spectrum(x, FS)
    v = velocity(f, a)
    m = (f >= 4) & (f <= 130)
    lo, hi = 1480 * 0.8 / 60, 1480 * 1.2 / 60
    ax.axvspan(lo, hi, color=T_BLUE, lw=0)
    ax.plot(f[m], v[m], color=BLUE, lw=1.0)
    ax.set_xlim(4, 130)
    ax.set_ylim(0, 4.9)
    ax.set_xlabel("frequency (Hz)")
    ax.set_ylabel("velocity (mm/s RMS)")
    ax.text((lo + hi) / 2, 4.75, "search window\n1,480 RPM ± 20 %", ha="center", va="top", fontsize=7.2,
            color=ACCENT)
    ax.plot([F1], [v[m].max()], "v", color=ORANGE, ms=5, transform=ax.transData, clip_on=False, zorder=5)
    ax.annotate("1X found: 24.7 Hz = 1,482 RPM", (F1, v[m].max()), xytext=(34, -4), textcoords="offset points",
                fontsize=7.4, color="#b4500f", va="center",
                arrowprops=dict(arrowstyle="-", color="#b4500f", lw=0.6, shrinkA=1, shrinkB=5))
    for k in range(2, 6):
        ax.axvline(k * F1, color=INK3, lw=0.6, ls=(0, (2, 3)))
        ax.text(k * F1, 2.75, f"{k}X", ha="center", va="bottom", fontsize=7.2, color=INK2,
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none"))
    ax.text(BPFO + 2, 0.9, "3.59X: not a shaft harmonic", fontsize=7.2, color=INK2, va="bottom")
    ax.annotate("", (BPFO, 0.25), xytext=(BPFO + 6, 0.88), arrowprops=dict(arrowstyle="-", color=INK2, lw=0.6))
    fig.tight_layout()
    _sim_fig(fig)
    return fig


BAND_EDGES = [0.2, 0.8, 1.2, 2.2, 3.8, 10.2]
BAND_NAMES = ["Sub-sync", "1X", "2X", "3X", "4–10X", ">10X"]
BAND_TINTS = ["#eef1f5", T_BLUE, "#eef1f5", T_BLUE, "#eef1f5", T_BLUE]


def six_bands(f, v, f1=F1, lo=10.0, hi=360.0):
    edges = BAND_EDGES + [hi / f1]
    out = []
    for i in range(6):
        m = (f >= max(edges[i] * f1, lo)) & (f < min(edges[i + 1] * f1, hi + 1e-9))
        out.append(float(np.sqrt(np.sum(v[m] ** 2) / ENBW_HANN)) if m.any() else float("nan"))
    return out


@figure("six-bands")
def six_bands_fig():
    plt = mpl()
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(FULL_W, 2.7), gridspec_kw={"width_ratios": [2.1, 1]})
    t, x = demo_signal()
    f, a = spectrum(x, FS)
    v = velocity(f, a)
    o = f / F1
    edges = BAND_EDGES + [360 / F1]
    for i in range(6):
        a1.axvspan(edges[i], edges[i + 1], color=BAND_TINTS[i], lw=0)
        a1.text(np.sqrt(edges[i] * edges[i + 1]), 7.6, f"{i + 1}", ha="center", va="top", fontsize=9,
                fontweight="bold", color=ACCENT)
        a1.text(np.sqrt(edges[i] * edges[i + 1]), 4.6, BAND_NAMES[i], ha="center", va="top", fontsize=6.8,
                color=INK2)
    m = (o >= 0.2) & (f <= 360)
    a1.plot(o[m], np.maximum(v[m], 1e-4), color=BLUE, lw=0.9)
    a1.set_xscale("log")
    a1.set_yscale("log")
    a1.set_xlim(0.2, 360 / F1)
    a1.set_ylim(0.004, 9)
    a1.set_xticks(BAND_EDGES + [14.6])
    a1.set_xticklabels(["0.2", "0.8", "1.2", "2.2", "3.8", "10.2", "14.6"])
    a1.minorticks_off()
    a1.set_yticks([0.01, 0.1, 1])
    a1.set_yticklabels(["0.01", "0.1", "1"])
    a1.set_xlabel("order (multiples of the running speed 1X = 24.7 Hz)")
    a1.set_ylabel("velocity (mm/s RMS per bin)")
    panel(a1, "a", "The velocity spectrum, cut at fixed orders")
    a1.grid(False)
    vals = six_bands(f, v)
    cols = [BLUE if i != int(np.nanargmax(vals)) else ORANGE for i in range(6)]
    a2.bar(range(6), vals, color=cols, width=0.62, edgecolor=INK, linewidth=0.5)
    for i, val in enumerate(vals):
        a2.text(i, val + 0.08, f"{val:.2f}", ha="center", va="bottom", fontsize=7.2)
    a2.set_xticks(range(6))
    a2.set_xticklabels(["1", "2", "3", "4", "5", "6"])
    a2.set_xlabel("band")
    a2.set_ylabel("band velocity (mm/s RMS)")
    panel(a2, "b", "One value per band")
    a2.set_ylim(0, max(vals) * 1.18)
    fig.tight_layout(w_pad=1.2)
    _sim_fig(fig)
    return fig


@figure("envelope-steps")
def envelope_steps():
    from scipy import signal
    plt = mpl()
    fig, axes = plt.subplots(2, 2, figsize=(FULL_W, 3.5))
    t, x = demo_signal(impacts=1.5, max_order=4)
    sos = signal.butter(4, [150, 360], btype="band", fs=FS, output="sos")
    bp = signal.sosfiltfilt(sos, x)
    env = np.abs(signal.hilbert(bp))
    ms = t * 1000
    sl = slice(100, 100 + 144)
    tt = ms[sl] - ms[sl][0]
    ax = axes[0, 0]
    ax.plot(tt, x[sl], color=BLUE, lw=0.9)
    panel(ax, "a", "Raw acceleration")
    ax.set_ylabel("g")
    ax = axes[0, 1]
    ax.plot(tt, bp[sl], color=BLUE, lw=0.9)
    panel(ax, "b", "After the band-pass, 150 to 360 Hz")
    ax = axes[1, 0]
    ax.plot(tt, bp[sl], color="#b9cde6", lw=0.7)
    ax.plot(tt, env[sl], color=ORANGE, lw=1.3)
    panel(ax, "c", "Envelope")
    ax.set_ylabel("g")
    ax.set_xlabel("time (ms)")
    pk, _ = signal.find_peaks(env[sl], distance=6)
    pk = [q for q in pk if 30 < tt[q] < 120]
    top = float(env[sl].max())
    if len(pk) >= 2:
        x0, x1 = tt[pk[0]], tt[pk[1]]
        ax.annotate("", (x1, top * 1.16), xytext=(x0, top * 1.16),
                    arrowprops=dict(arrowstyle="<->", color=INK2, lw=0.7, shrinkA=0, shrinkB=0))
        ax.text(x1 + 4, top * 1.16, f"{1000 / BPFO:.1f} ms = 1 / BPFO", ha="left", va="center", fontsize=7,
                color=INK2)
    ax.set_ylim(-top * 1.05, top * 1.36)
    ax = axes[1, 1]
    e = env - env.mean()
    f, a = spectrum(e, FS)
    m = (f >= 3) & (f <= 300)
    ax.plot(f[m], a[m], color=ORANGE, lw=0.9)
    ax.fill_between(f[m], a[m], color=T_ORANGE, lw=0)
    panel(ax, "d", "Spectrum of the envelope")
    ax.set_xlabel("frequency (Hz)")
    ax.set_xlim(0, 300)
    ax.set_ylim(0, a[m].max() * 1.35)
    for k, name in ((1, "BPFO\n88.6 Hz"), (2, "2 × BPFO"), (3, "3 × BPFO")):
        i = int(round(k * BPFO / (FS / N)))
        _label(ax, f[i], a[i - 2:i + 3].max(), name, dy=2, size=7)
    for axx in axes[0]:
        axx.set_xlabel("")
    fig.tight_layout(h_pad=0.9, w_pad=1.2)
    _sim_fig(fig)
    return fig


@figure("averaging")
def averaging():
    plt = mpl()
    fig, axes = plt.subplots(1, 2, figsize=(FULL_W, 2.1), sharey=True)
    specs = []
    for s in range(8):
        _t, x = demo_signal(seed=20 + s, noise=2.2)
        f, a = spectrum(x, FS)
        specs.append(velocity(f, a))
    m = (f >= 8) & (f <= 360)
    for ax, y, title in ((axes[0], specs[0], "a|One capture"),
                         (axes[1], np.sqrt(np.mean(np.array(specs) ** 2, axis=0)), "b|Linear average of eight captures")):
        ax.plot(f[m], y[m], color=BLUE, lw=0.8)
        ax.set_yscale("log")
        ax.set_ylim(0.003, 8)
        ax.set_xlim(8, 360)
        panel(ax, *title.split("|"))
        ax.set_xlabel("frequency (Hz)")
        ax.set_yticks([0.01, 0.1, 1])
        ax.set_yticklabels(["0.01", "0.1", "1"])
        ax.minorticks_off()
    axes[0].set_ylabel("velocity (mm/s RMS)")
    fig.tight_layout(w_pad=1.0)
    _sim_fig(fig)
    return fig


def a_weight(f: np.ndarray) -> np.ndarray:
    f2 = f ** 2
    ra = (12194.217 ** 2 * f2 ** 2) / ((f2 + 20.598997 ** 2) * np.sqrt((f2 + 107.65265 ** 2) * (f2 + 737.86223 ** 2))
                                       * (f2 + 12194.217 ** 2))
    return 20 * np.log10(ra) + 2.0


@figure("a-weighting")
def a_weighting():
    plt = mpl()
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(FULL_W, 2.35), gridspec_kw={"width_ratios": [1.15, 1]})
    f = np.logspace(np.log10(20), np.log10(20000), 400)
    a1.plot(f, a_weight(f), color=BLUE, lw=1.4)
    a1.axhline(0, color=INK3, lw=0.6)
    a1.set_xscale("log")
    a1.set_xlim(20, 20000)
    a1.set_ylim(-52, 6)
    a1.set_xticks([31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000])
    a1.set_xticklabels(["31.5", "63", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"])
    a1.minorticks_off()
    panel(a1, "a", "The A-weighting curve")
    a1.set_xlabel("frequency (Hz)")
    a1.set_ylabel("gain (dB)")
    a1.plot([1000], [0], "o", color=ORANGE, ms=4)
    a1.annotate("0 dB at 1 kHz", (1000, 0), xytext=(0, -20), textcoords="offset points", ha="center", fontsize=7.2,
                color="#b4500f")
    a1.annotate("−26 dB at 63 Hz:\nlow rumble counts little", (63, a_weight(np.array([63.0]))[0]), xytext=(12, -16),
                textcoords="offset points", fontsize=7.2, color=INK2, va="top")
    centres = [63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
    spl = np.array([72.2, 67.6, 69.6, 66.3, 64.3, 62.9, 66.5, 64.3, 52.1])       # the demo of the desktop app
    aw = spl + a_weight(np.array(centres, float))
    xx = np.arange(len(centres))
    a2.bar(xx - 0.2, spl, width=0.36, color=BLUE, edgecolor=INK, linewidth=0.5, label="dB SPL")
    a2.bar(xx + 0.2, aw, width=0.36, color="white", edgecolor=ORANGE, linewidth=0.7, hatch="////", label="dB(A)")
    a2.set_xticks(xx)
    a2.set_xticklabels(["63", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"])
    a2.set_ylim(30, 82)
    panel(a2, "b", "Octave-band levels")
    a2.set_xlabel("octave band (Hz)")
    a2.set_ylabel("level (dB)")
    a2.legend(loc="upper right", ncol=2, handlelength=1.0, columnspacing=1.0)
    fig.tight_layout(w_pad=1.3)
    return fig


# --------------------------------------------------------------------------- Chapter 9
ATLAS = [
    ("Unbalance", {1: 1.0, 2: 0.08, 3: 0.04}, [1], "1X dominates,\nradial", 10),
    ("Misalignment", {1: 0.6, 2: 1.0, 3: 0.35, 4: 0.1}, [2, 3], "2X (and 3X) high,\nstrong axial", 10),
    ("Looseness", {0.5: 0.2, 1: 0.7, 1.5: 0.15, 2: 0.5, 2.5: 0.12, 3: 0.42, 4: 0.34, 5: 0.27, 6: 0.22, 7: 0.16,
                   8: 0.12, 9: 0.08}, [0.5, 1.5, 2.5, 3, 4, 5, 6, 7, 8, 9], "many harmonics,\nhalf orders", 10),
    ("Bearing, outer race", {1: 0.5, 2: 0.1, 3.585: 0.45, 7.17: 0.22}, [3.585, 7.17],
     "non-integer order\nwith harmonics", 10),
    ("Blade or vane pass", {1: 0.5, 2: 0.1, 7: 0.8}, [7], "blades × 1X\n(here 7 vanes)", 10),
    ("Electrical, 2 × line", {1: 0.5, 2: 0.08, 4.05: 0.6}, [4.05], "100 Hz line beside\na harmonic", 10),
    ("Sub-synchronous", {0.43: 0.55, 1: 0.8, 2: 0.1}, [0.43], "a line below 1X:\nwhirl, belt, rub", 10),
    ("Gear mesh", {1: 0.45, 21: 0.14, 22: 0.3, 23: 0.8, 24: 0.32, 25: 0.12}, [21, 22, 23, 24, 25],
     "teeth × 1X with\n± 1X sidebands", 27),
]


@figure("fault-atlas")
def fault_atlas():
    plt = mpl()
    fig, axes = plt.subplots(2, 4, figsize=(FULL_W, 3.55), sharey=True)
    for ax, (name, lines, key, note, xmax) in zip(axes.ravel(), ATLAS):
        for o, amp in lines.items():
            hot = any(abs(o - k) < 1e-6 for k in key)
            ax.vlines(o, 0, amp, color=ORANGE if hot else BLUE, lw=2.0 if xmax <= 10 else 1.6)
        ax.set_xlim(0, xmax + 0.6)
        ax.set_ylim(0, 1.5)
        ax.set_title(name, fontsize=8)
        ax.grid(False)
        ax.set_yticks([])
        ax.spines["left"].set_visible(False)
        if xmax <= 10:
            ax.set_xticks(range(1, 11))
            ax.set_xticklabels(["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"], fontsize=6.4)
        else:
            ax.set_xticks([1, 5, 10, 15, 20, 23])
            ax.set_xticklabels(["1", "5", "10", "15", "20", "23"], fontsize=6.4)
        ax.text(0.97, 0.95, note, transform=ax.transAxes, ha="right", va="top", fontsize=6.8, color="#b4500f",
                linespacing=1.3)
    for ax in axes[1]:
        ax.set_xlabel("order (× running speed)", fontsize=7.2)
    axes[0, 0].plot([], [], color=ORANGE, lw=2, label="the telltale lines")
    axes[0, 0].plot([], [], color=BLUE, lw=2, label="other lines")
    fig.legend(loc="lower center", ncol=2, bbox_to_anchor=(0.5, -0.035), handlelength=1.2, fontsize=7.4)
    fig.text(0.995, -0.02, "schematic spectra, not measurements", ha="right", va="bottom", fontsize=6.4,
             color=INK3, style="italic")
    fig.tight_layout(h_pad=1.1, w_pad=0.6)
    return fig


# --------------------------------------------------------------------------- Chapter 10
def ramp(x, lo, hi):
    return np.clip((np.asarray(x, float) - lo) / (hi - lo), 0, 1)


@figure("scoring")
def scoring():
    plt = mpl()
    fig, (a1, a2, a3) = plt.subplots(1, 3, figsize=(FULL_W, 2.2))
    x = np.linspace(0.3, 1.0, 200)
    a1.plot(x * 100, ramp(x, 0.5, 0.8), color=BLUE, lw=1.5)
    panel(a1, "a", "A soft limit: the ramp")
    a1.set_xlabel("1X as a share of the overall (%)")
    a1.set_ylabel("evidence (0 to 1)")
    a1.set_ylim(-0.05, 1.12)
    a1.text(50, 0.06, "lo = 50 %", ha="right", va="bottom", fontsize=7, color=INK2)
    a1.text(80, 1.02, "hi = 80 %", ha="center", va="bottom", fontsize=7, color=INK2)
    a1.plot([65], [0.5], "o", color=ORANGE, ms=4)
    a1.annotate("65 % counts half", (65, 0.5), xytext=(6, -12), textcoords="offset points", fontsize=7,
                color="#b4500f")
    v = np.linspace(0, 1.2, 200)
    ab = 0.71
    a2.plot(v, ramp(v, 0.3 * ab, ab), color=BLUE, lw=1.5)
    a2.axvspan(0, 0.3 * ab, color="#eef1f5", lw=0)
    panel(a2, "b", "The significance gate")
    a2.set_xlabel("overall velocity (mm/s), ISO I")
    a2.set_ylim(-0.05, 1.12)
    a2.text(0.3 * ab / 2, 0.55, "finding\nvanishes", ha="center", fontsize=6.8, color=INK2)
    a2.axvline(ab, color=Z_B, lw=0.9, ls=(0, (4, 2)))
    a2.text(ab + 0.02, 0.2, "A/B limit\n0.71", fontsize=6.8, color="#4d7a12")
    a = np.linspace(0, 1, 100)
    for b, col, ls in ((0.0, INK3, (0, (1, 1.5))), (0.4, BLUE, "-"), (0.8, ORANGE, (0, (5, 2)))):
        lo_, hi_ = np.minimum(a, b), np.maximum(a, b)
        y = np.clip(hi_ + np.where(lo_ > 0.25, 0.3 * lo_, 0), 0, 1)
        a3.plot(a, y, color=col, lw=1.2, ls=ls, label=f"other sensor {b:.1f}")
    panel(a3, "c", "Fusing two sensors")
    a3.set_xlabel("evidence of sensor one")
    a3.set_ylim(-0.05, 1.12)
    a3.legend(loc="lower right", fontsize=6.6, handlelength=2.4, labelspacing=0.2)
    fig.tight_layout(w_pad=1.0)
    return fig


@figure("health-score")
def health_score():
    plt = mpl()
    fig, ax = plt.subplots(figsize=(FULL_W, 2.2))
    ab, bc, cd = 0.71, 1.8, 4.5
    xs = [0, ab, bc, cd, 1.6 * cd, 9]
    ys = [0, 5, 20, 45, 70, 70]
    for (x0, x1), col in zip(((0, ab), (ab, bc), (bc, cd), (cd, 9)), (Z_A, Z_B, Z_C, Z_D)):
        ax.axvspan(x0, x1, color=col, alpha=0.13, lw=0)
    for x0, name in ((ab / 2, "A"), ((ab + bc) / 2, "B"), ((bc + cd) / 2, "C"), ((cd + 9) / 2, "D")):
        ax.text(x0, 76, name, ha="center", va="center", fontsize=9, fontweight="bold", color=INK2)
    ax.plot(xs, ys, color=NAVY, lw=1.6)
    ax.plot(xs[1:5], ys[1:5], "o", color=NAVY, ms=3.5)
    ax.set_xlim(0, 9)
    ax.set_ylim(0, 82)
    ax.set_xlabel("overall velocity (mm/s RMS), ISO class I")
    ax.set_ylabel("penalty (health points)")
    ax.annotate("zone C: 20 to 45 points", (3.1, 32), xytext=(18, -14), textcoords="offset points", fontsize=7.2,
                color=INK2, arrowprops=dict(arrowstyle="-", color=INK2, lw=0.6))
    ax.text(7.5, 66, "saturates at 1.6 × C/D", ha="center", va="top", fontsize=7.2, color=INK2)
    fig.tight_layout()
    return fig
