# itos: wavelength calibration using ITOS filter.
import os.path as pth
import numpy as np
from numpy.polynomial import Polynomial
from scipy.integrate import simpson
from edyx.io import FILE_AXIS, TIME_AXIS
from edyx.utils import between


__REF_FNAME = pth.join(pth.dirname(__file__), "itos_190319b_varian.dat")


def load_itos_spectrum(fname = __REF_FNAME):
    """
    Load the absorbance spectrum of ITOS for use as a reference.

    The spectrum is in mOD vs wavelength. Wavelengths are in increasing order.

    Parameters
    ----------
    fname : string, path-like
        The filename with the reference spectrum.

    Returns
    -------
    wl :  (N,) np.ndarray
        Wavelength axis, in ascending nm.
    spectrum : (N,) np.ndarray
        Absorbance spectrum, in mOD.
    """
    wl, spectrum = np.loadtxt(fname, skiprows=1)[::-1, :].T
    spectrum *= 1000 # to mOD
    return wl, spectrum


def itos_peaks(wl, itos, bounds=None, ref=None, **find_peaks_kw):
    """
    Peaks of a measured ITOS spectrum and of the reference, for `itos_calibration`.

    The same peak picking (`scipy.signal.find_peaks` with `find_peaks_kw`) is applied
    to both spectra, within `bounds` and the range common to both axes. A different
    count is not an error here: plot both spectra with their peaks to choose the
    parameters, then pass the peaks to `itos_calibration`.

    Parameters
    ----------
    wl : (W,) array
        Measured wavelength axis, ascending, in nm.
    itos : (W,) array
        Measured ITOS absorbance spectrum, in mOD. NaN (or masked) points are never
        peaks, e.g. a saturated region set to NaN by the user.
    bounds : (lo, hi), optional
        Search range in nm, exclusive, applied to both spectra (on their own axes).
        Default: the range common to the measured and reference axes.
    ref : ((N,) array, (N,) array), optional
        Reference wavelengths and spectrum (mOD). Default: `load_itos_spectrum()`.
    **find_peaks_kw
        Peak picking parameters, e.g. `width=4, prominence=40, height=200`
        (scientific choice). Distances and widths are in samples of `wl`: the
        reference (1 nm steps) is first interpolated onto the spacing of `wl`, so the
        same values select alike in both spectra. The reference peaks are then on
        that grid (on 250709, 0.24 nm from peaks on the 1 nm samples).

    Returns
    -------
    observed : (P,) array
        Peak wavelengths in the measured spectrum, on the measured axis.
    assigned : (Q,) array
        Peak wavelengths in the reference spectrum.
    """
    from scipy.signal import find_peaks  # here: scipy.signal is slow to import

    wl = np.asarray(wl, dtype=float)
    itos = np.ma.filled(np.ma.asarray(itos, dtype=float), np.nan)
    wl_ref, spec_ref = load_itos_spectrum() if ref is None else ref
    # regrid the reference on the spacing of wl
    dwl = wl[1] - wl[0]
    wl_ref_ = np.arange(wl_ref[0], wl_ref[-1] + dwl, dwl)
    spec_ref = np.interp(wl_ref_, wl_ref, spec_ref)
    wl_ref = wl_ref_
    lo, hi = max(wl.min(), wl_ref.min()), min(wl.max(), wl_ref.max())
    if bounds is not None:
        lo, hi = max(lo, bounds[0]), min(hi, bounds[1])
    m, r = between(wl, lo, hi), between(wl_ref, lo, hi)
    observed = wl[m][find_peaks(itos[m], **find_peaks_kw)[0]]
    assigned = wl_ref[r][find_peaks(spec_ref[r], **find_peaks_kw)[0]]
    return observed, assigned


def itos_calibration(wl, observed, assigned):
    """
    Linear wavelength calibration from paired ITOS peaks.

    Peaks are paired in order (see `itos_peaks`) and the reference wavelengths are
    fitted linearly against the measured ones. The curve covers the whole measured
    axis `wl`, whatever range the peaks came from.

    Parameters
    ----------
    wl : (W,) array
        Measured wavelength axis, in nm: where the curve is sampled.
    observed, assigned : (P,) arrays
        Measured and reference peak wavelengths, from `itos_peaks`. Equal counts do
        not guarantee the right pairs: check them on a plot, and the residuals.

    Returns
    -------
    dict
        `x`: `wl`; `y`: calibrated wavelengths at `wl`; `fit`: `model`, `coef` (low
        order first) and `points` (rows: measured, reference peak wavelength).
        Ready for `write_calibration(path, "wl", "wl_raw", **cal, ...)`.

    Raises
    ------
    ValueError
        If the peak counts differ, or are below 2.
    """
    wl = np.asarray(wl, dtype=float)
    observed = np.asarray(observed, dtype=float)
    assigned = np.asarray(assigned, dtype=float)
    if observed.size != assigned.size:
        raise ValueError(
            f"{observed.size} peaks in the measured spectrum, at {np.round(observed, 1)}, "
            f"and {assigned.size} in the reference, at {np.round(assigned, 1)}: "
            "change the peak picking parameters or bounds of itos_peaks"
        )
    if observed.size < 2:
        raise ValueError(
            f"{observed.size} peak(s) found, a linear fit needs at least 2: "
            "change the peak picking parameters or bounds of itos_peaks"
        )
    pol = Polynomial.fit(observed, assigned, 1).convert()
    return {
        "x": wl,
        "y": pol(wl),
        "fit": {"model": "linear, low order first", "coef": pol.coef,
                "points": np.column_stack([observed, assigned])},
    }

# ══════════════════════════  BAND INTEGRALS  ═══════════════════════════════

def _band_simpson(wl, z, bounds, norm, weight=False):
    """Simpson integral over `wl` within `bounds` (exclusive), divided by `norm`.

    Per column of `z` (W, T), or of one spectrum `z` (W,) (scalar out). `weight`:
    integrate `z / wl`. Masked points are left out, as if their rows were removed;
    a column with fewer than 2 points left is masked, with NaN under the mask.
    Plain in gives plain out.
    """
    keep = between(wl, *bounds)
    x = wl[keep]
    y = np.compress(keep, z, axis=0)  # keeps the mask
    one = y.ndim == 1
    if one:
        y = y[:, np.newaxis]
    if weight:
        y = y / x[:, np.newaxis]
    if not np.ma.isMaskedArray(z):
        out = simpson(y, x=x, axis=0) / norm
        return out[0] if one else out
    data, mask = np.ma.getdata(y), np.ma.getmaskarray(y)
    bad = np.count_nonzero(~mask, axis=0) < 2
    res = np.full(data.shape[1], np.nan)
    # one simpson call per mask pattern, not per column
    patterns, group = np.unique(mask, axis=1, return_inverse=True)
    group = group.ravel()
    for g, pattern in enumerate(patterns.T):
        ok = ~pattern
        if np.count_nonzero(ok) >= 2:
            cols = group == g
            res[cols] = simpson(data[ok][:, cols], x=x[ok], axis=0)
    res = res / norm
    if one:
        return np.ma.masked_array(res[0], mask=bad[0])
    return np.ma.masked_array(res, mask=bad)


def band_integral(wl, da, bounds):
    """Compute band integral weighted by 1/λ.

    Computes the band integral I of signal DA over interval λ₁, λ₂,
    exclusive of bounds.

    I = 1/ln(λ₂/λ₁) Int_λ₁^λ₂ ΔA dλ/λ
    Also works with frequency instead of wavelength.

    Parameters
    ----------
    wl : (N,) ndarray
        Spectral axis
    da : (N, M) or (N,) ndarray or masked array
        TA signal, or one spectrum. Masked points are left out of the integral, as if their rows
        were removed; a delay with fewer than 2 points left in the band is masked.
    bounds: (λ₁, λ₂) 2-tuple
        Bounds of the integral.

    Returns
    -------
    I : (M,) np.ndarray or masked array, or a scalar for one spectrum
        Band integral (masked in gives masked out, NaN under the mask).
    """
    return _band_simpson(wl, da, bounds, np.log(bounds[1] / bounds[0]), weight=True)


def band_average(wl, z, bounds):
    """Compute integral over a wl band, without weighting.

    I = 1/(λ₂-λ₁) Int_λ₁^λ₂ ΔA dλ

    Parameters
    ----------
    wl : (N,) ndarray
        Spectral axis
    z : (N, M) or (N,) ndarray or masked array
        TA signal, or one spectrum. Masked points are left out, as in `band_integral`.
    bounds: (lo, hi) 2-tuple
        Bounds of the integral.

    Returns
    -------
    I : (M,) np.ndarray or masked array, or a scalar for one spectrum
        Band average (masked in gives masked out, NaN under the mask).
    """
    return _band_simpson(wl, z, bounds, bounds[1] - bounds[0])


# ══════════════════════════  TRACE PROCESSING  ═════════════════════════════

def shift_kin(t, y, t0):
    """Shift one kinetic trace: the feature at delay `t0` moves to delay 0.

    Linear interpolation, NaN outside the measured range.

    Parameters
    ----------
    t : (T,) ndarray
        Delay axis, ascending.
    y : (T,) ndarray
        Kinetic trace (one wavelength).
    t0 : float
        Time-zero of this trace.

    Returns
    -------
    (T,) ndarray
        Shifted trace, on the same delays `t`.
    """
    return np.interp(t + t0, t, y, left=np.nan, right=np.nan)


def shift_trace(t, s, t0, edges="clip"):
    """Time-zero correction of a trace, one shift per wavelength.

    A feature at delay ``t0[i]`` in row ``i`` is moved to delay 0:
    ``out[i] = shift_kin(t, s[i], t0[i])``.

    Parameters
    ----------
    t : (T,) ndarray
        Delay axis, ascending.
    s : (W, T) ndarray or masked array
        Trace.
    t0 : (W,) ndarray
        Time-zero for each wavelength. How the curve is evaluated is up to
        the caller, e.g. ``t0 = np.polyval(p, nm2ev(wl))`` (see
        `edyx.units.nm2ev`).
    edges : {"clip", "nan"}
        "clip": keep only the delays valid for every wavelength (computed
        from `t0` alone). "nan": keep the full `t`, with NaN (masked) outside
        the measured range.

    Returns
    -------
    t : (T',) ndarray
        Shifted delay axis (T' = T for ``edges="nan"``).
    out : (W, T') ndarray or masked array
        Shifted trace. Masked in gives masked out (masked points and
        out-of-range points are masked); plain in gives plain out (NaN).
    """
    if edges not in ("clip", "nan"):
        raise ValueError(f"edges must be 'clip' or 'nan', got {edges!r}")
    t = np.asarray(t)
    t0 = np.asarray(t0)
    if s.shape != (t0.size, t.size):
        raise ValueError(f"s has shape {s.shape}, expected {(t0.size, t.size)}")
    masked = np.ma.isMaskedArray(s)
    data = np.ma.filled(np.ma.asarray(s, dtype=float), np.nan) if masked else s
    out = np.empty(s.shape, dtype=float)
    for i in range(s.shape[0]):
        out[i] = shift_kin(t, data[i], t0[i])
    if masked:
        out = np.ma.masked_invalid(out)
    if edges == "nan":
        return t, out
    keep = (t + t0.min() >= t[0]) & (t + t0.max() <= t[-1])
    if not keep.any():
        raise ValueError(f"t0 spans {np.ptp(t0):g}, more than the delay range "
                         f"{t[-1] - t[0]:g}: no delay is valid for every wavelength.")
    return t[keep], out[:, keep]


def crop(t, wl, s, t_lim=None, wl_lim=None):
    """Keep delays and wavelengths within inclusive limits.

    Parameters
    ----------
    t : (T,) ndarray
        Delay axis.
    wl : (W,) ndarray
        Wavelength axis.
    s : (..., W, T) ndarray or masked array
        Trace or stack.
    t_lim, wl_lim : (lo, hi) or None
        Inclusive limits. None: no crop on that axis.

    Returns
    -------
    t, wl, s
        Cropped axes and data (masks kept).
    """
    if t_lim is not None:
        keep = (t_lim[0] <= t) & (t <= t_lim[1])
        t, s = t[keep], s[..., keep]
    if wl_lim is not None:
        keep = (wl_lim[0] <= wl) & (wl <= wl_lim[1])
        wl, s = wl[keep], s[..., keep, :]
    return t, wl, s


def subtract_pre_t0(t, s, t_max):
    """Subtract the mean signal before time zero, per wavelength.

    Parameters
    ----------
    t : (T,) ndarray
        Delay axis.
    s : (..., W, T) ndarray or masked array
        Trace or stack (one mean per file and wavelength).
    t_max : float
        Delays ``t < t_max`` (strict) are averaged.

    Returns
    -------
    (..., W, T) ndarray or masked array
        Corrected data. Masked points are ignored in the mean; plain in gives
        plain out.
    """
    pre = np.asarray(t) < t_max
    if not pre.any():
        raise ValueError(f"No delay before t_max={t_max} (first delay: {t[0]}).")
    mean = np.ma.mean if np.ma.isMaskedArray(s) else np.mean
    return s - mean(s[..., pre], axis=TIME_AXIS, keepdims=True)


def avg_scans(stack):
    """Average a stack (F, W, T) over files; masked points are ignored.

    Returns a (W, T) masked array.
    """
    return np.ma.mean(stack, axis=FILE_AXIS)


def avg_spectra(s):
    """Mean spectrum over delays, (..., W, T) -> (..., W); masked points ignored."""
    return np.ma.mean(s, axis=TIME_AXIS)
