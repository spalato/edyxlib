"""ITOS wavelength calibration: drag the bounds and the saturation level, edit the peak
picking, see the peaks and the calibrated spectrum at once."""
import html
import logging

import ipywidgets as widgets
import matplotlib.pyplot as plt
import numpy as np
from edyx.tana import itos_calibration, itos_peaks, load_itos_spectrum

from pyspan.decisions import format_literal

logger = logging.getLogger(__name__)

PEAK_KEYS = ("width", "prominence", "height", "distance")
PICK_PX = 8  # a press this close to a line (in pixels) grabs it
SATURATION_MARGIN = 20  # mOD above the maximum: where the line sits with no level


def _number(text):
    """Parse a box: int if possible, else float. Raises ValueError."""
    text = text.strip()
    try:
        return int(text)
    except ValueError:
        return float(text)


class ItosCalibrator:
    """Choose the ITOS peak picking, bounds and saturation level, with live feedback.

    Every change runs `edyx.tana.itos_peaks` on the measured spectrum, with values above
    `saturation` set to NaN, then `edyx.tana.itos_calibration` when the peak counts
    match. The upper panel shows the measured (measured axis) and reference spectra and
    their peaks, the bounds (vertical lines) and the saturation level (horizontal line),
    all draggable. The lower panel shows the measured spectrum on the calibrated axis
    when the calibration succeeds. The box under the figure holds the latest status.

    Parameters
    ----------
    wl : (W,) array
        Measured wavelength axis, ascending, in nm.
    itos : (W,) array
        Measured ITOS spectrum, in mOD (NaN or masked points are never peaks).
    peaks : dict, optional
        Peak picking parameters, keys among width, prominence, height, distance (as in
        `itos_peaks`). E.g. pasted from `print_decisions`.
    bounds : (lo, hi), optional
        Peak search range in nm. None: the range common to both spectra.
    saturation : float, optional
        Level in mOD above which the measured spectrum is left out. None: no level.
    ref : ((N,) array, (N,) array), optional
        Reference wavelengths and spectrum. Default: `load_itos_spectrum()`.

    Attributes
    ----------
    peaks, bounds, saturation
        The current decisions.
    observed, assigned : (P,) np.ndarray
        Peaks found with the current decisions (measured, reference).
    status : str
        The latest status: the calibration and residuals, or why it failed.
    fig, ax_raw, ax_cal : matplotlib Figure and Axes
    """

    def __init__(self, wl, itos, peaks=None, bounds=None, saturation=None, ref=None):
        self.wl = np.asarray(wl, dtype=float)
        self.itos = np.ma.filled(np.ma.asarray(itos, dtype=float), np.nan)
        wl_ref, spec_ref = load_itos_spectrum() if ref is None else ref
        self.ref = (np.asarray(wl_ref, dtype=float), np.asarray(spec_ref, dtype=float))
        peaks = dict(peaks or {})
        self._check_keys(peaks)
        self.peaks = {k: v for k, v in peaks.items() if v is not None}
        self.bounds = None if bounds is None else (float(bounds[0]), float(bounds[1]))
        self.saturation = None if saturation is None else float(saturation)
        self.observed = self.assigned = np.empty(0)
        self._cal = None
        self.status = ""
        self._drag = None
        self._cids = []
        self._status_box = None

        with plt.ioff():
            self.fig, (self.ax_raw, self.ax_cal) = plt.subplots(2, 1, figsize=(7, 6.5),
                                                                layout="constrained")
        ax = self.ax_raw
        ax.plot(self.wl, self.itos, lw=0.8, color="0.7", label="measured, left out")
        (self._meas,) = ax.plot(self.wl, self.itos, lw=0.8, color="C0",
                                label="measured (measured axis)")
        ax.plot(*self.ref, lw=0.8, color="C1", label="reference")
        (self._obs_pts,) = ax.plot([], [], "+", color="C0", ms=9, mew=1.5)
        (self._ref_pts,) = ax.plot([], [], "x", color="C1", ms=7, mew=1.5)
        lo, hi = self._bounds_shown()
        self._lo = ax.axvline(lo, color="k", lw=1, ls=":")
        self._hi = ax.axvline(hi, color="k", lw=1, ls=":")
        self._sat = ax.axhline(self._saturation_shown(), color="0.3", lw=1, ls="--")
        ax.set_xlim(self.wl.min(), self.wl.max())
        ax.set_xlabel("wavelength / nm")
        ax.set_ylabel("A / mOD")
        ax.legend(fontsize=8, loc="upper right")
        (self._cal_meas,) = self.ax_cal.plot([], [], lw=0.8, color="C0",
                                             label="measured (calibrated)")
        self.ax_cal.plot(*self.ref, lw=0.8, color="C1", label="reference")
        self.ax_cal.set_xlabel("wavelength / nm")
        self.ax_cal.set_ylabel("A / mOD")
        self.ax_cal.legend(fontsize=8, loc="upper right")
        self._update()

    # -- decisions ---------------------------------------------------------------

    def set_bounds(self, bounds):
        """Set the peak search range `(lo, hi)` in nm (rounded to 0.1 nm); None: common range."""
        if bounds is not None:
            lo, hi = sorted(float(b) for b in bounds)
            bounds = (round(lo, 1), round(hi, 1))
        self.bounds = bounds
        logger.info("bounds = %r", bounds)
        self._update()

    def set_saturation(self, value):
        """Set the saturation level in mOD (rounded to 1 mOD); None: no level."""
        self.saturation = None if value is None else float(round(float(value)))
        logger.info("saturation = %r", self.saturation)
        self._update()

    def set_peaks(self, **kw):
        """Change peak picking parameters; a value of None removes the parameter."""
        self._check_keys(kw)
        for k, v in kw.items():
            if v is None:
                self.peaks.pop(k, None)
            else:
                self.peaks[k] = v
        logger.info("peaks = %r", self.peaks)
        self._update()

    def print_decisions(self):
        """Print the decisions as code to paste in the decisions cell."""
        print(format_literal("peaks", self.peaks))
        print(format_literal("bounds", self.bounds))
        print(format_literal("saturation", self.saturation))

    # -- results -----------------------------------------------------------------

    @property
    def ok(self):
        """True when the current decisions give a calibration."""
        return self._cal is not None

    @property
    def calibration(self):
        """`itos_calibration` of the current peaks; raises its ValueError if it fails."""
        return itos_calibration(self.wl, self.observed, self.assigned)

    def clipped(self):
        """The measured spectrum with values above `saturation` set to NaN."""
        if self.saturation is None:
            return self.itos
        with np.errstate(invalid="ignore"):
            return np.where(self.itos > self.saturation, np.nan, self.itos)

    # -- internals ---------------------------------------------------------------

    def _check_keys(self, kw):
        unknown = sorted(set(kw) - set(PEAK_KEYS))
        if unknown:
            raise ValueError(f"unknown peak parameter(s) {unknown}: use {list(PEAK_KEYS)}")

    def _bounds_shown(self):
        if self.bounds is not None:
            return self.bounds
        wl_ref = self.ref[0]
        return max(self.wl.min(), wl_ref.min()), min(self.wl.max(), wl_ref.max())

    def _saturation_shown(self):
        if self.saturation is not None:
            return self.saturation
        return np.nanmax(self.itos) + SATURATION_MARGIN  # a click on it leaves nothing out

    def _update(self):
        clipped = self.clipped()
        try:
            self.observed, self.assigned = itos_peaks(self.wl, clipped, bounds=self.bounds,
                                                      ref=self.ref, **self.peaks)
        except (TypeError, ValueError) as e:  # invalid find_peaks parameters
            self.observed = self.assigned = np.empty(0)
            self._cal = None
            self.status = f"peak picking failed: {e}"
            title = "peak picking failed"
        else:
            try:
                self._cal = itos_calibration(self.wl, self.observed, self.assigned)
            except ValueError as e:
                self._cal = None
                self.status = str(e)
                title = f"{self.observed.size} vs {self.assigned.size} peaks: no calibration"
            else:
                self.status, title = self._success_text()
        self._redraw(clipped, title)

    def _success_text(self):
        coef = self._cal["fit"]["coef"]
        res = self.assigned - (coef[0] + coef[1] * self.observed)
        lines = [f"{self.observed.size} pairs: measured -> reference, residual / nm"]
        lines += [f"  {o:7.2f} -> {a:7.2f}   {r:+.2f}"
                  for o, a, r in zip(self.observed, self.assigned, res)]
        lines.append(f"wl = {coef[0]:.4f} + {coef[1]:.6f} * wl_raw")
        lines.append(f"max |residual| = {np.max(np.abs(res)):.2f} nm")
        title = f"calibrated: {self.observed.size} pairs, max |residual| {np.max(np.abs(res)):.2f} nm"
        return "\n".join(lines), title

    def _redraw(self, clipped, title):
        self._meas.set_ydata(clipped)
        self._obs_pts.set_data(self.observed, np.interp(self.observed, self.wl, self.itos))
        self._ref_pts.set_data(self.assigned, np.interp(self.assigned, *self.ref))
        lo, hi = self._bounds_shown()
        self._lo.set_xdata([lo, lo])
        self._hi.set_xdata([hi, hi])
        self._sat.set_ydata([self._saturation_shown()] * 2)
        self.ax_raw.set_title(f"measured: {self.observed.size} peaks, "
                              f"reference: {self.assigned.size} peaks", fontsize=10)
        if self.ok:
            y = self._cal["y"]
            self._cal_meas.set_data(y, clipped)
            self.ax_cal.set_xlim(y.min(), y.max())
            self.ax_cal.relim()
            self.ax_cal.autoscale_view(scalex=False)
        else:
            self._cal_meas.set_data([], [])
        self.ax_cal.set_title(title, fontsize=10)
        self._show_status()
        self.fig.canvas.draw_idle()

    def _status_html(self):
        return f"<pre style='margin:0'>{html.escape(self.status)}</pre>"

    def _show_status(self):
        if self._status_box is not None:
            self._status_box.value = self._status_html()

    def _on_box(self, key, text):
        if not text.strip():
            self.set_peaks(**{key: None})
            return
        try:
            value = _number(text)
        except ValueError:
            self.status = f"{key}: {text!r} is not a number; kept {self.peaks.get(key)!r}"
            self._show_status()
            return
        self.set_peaks(**{key: value})

    def _pick(self, event):
        """Name of the line within PICK_PX pixels of the press, or None."""
        trans = self.ax_raw.transData
        dist = [(abs(event.x - trans.transform((line.get_xdata()[0], 0))[0]), name)
                for name, line in (("lo", self._lo), ("hi", self._hi))]
        dist.append((abs(event.y - trans.transform((0, self._sat.get_ydata()[0]))[1]), "sat"))
        d, name = min(dist)
        return name if d <= PICK_PX else None

    def _on_press(self, event):
        toolbar = getattr(self.fig.canvas, "toolbar", None)
        if getattr(toolbar, "mode", "") != "":
            return
        if event.inaxes is self.ax_raw and event.x is not None:
            self._drag = self._pick(event)

    def _on_motion(self, event):
        if self._drag is None or event.inaxes is not self.ax_raw or event.xdata is None:
            return
        if self._drag == "sat":
            self._sat.set_ydata([event.ydata] * 2)
        else:
            line = self._lo if self._drag == "lo" else self._hi
            line.set_xdata([event.xdata] * 2)
        self.fig.canvas.draw_idle()

    def _on_release(self, event):
        name, self._drag = self._drag, None
        if name == "sat":
            self.set_saturation(self._sat.get_ydata()[0])
        elif name is not None:
            self.set_bounds((self._lo.get_xdata()[0], self._hi.get_xdata()[0]))

    def show(self):
        """Build the controls and return a `VBox`."""
        boxes = []
        for key in PEAK_KEYS:
            value = self.peaks.get(key)
            box = widgets.Text(value="" if value is None else str(value), description=key,
                               continuous_update=False, style={"description_width": "initial"},
                               layout=widgets.Layout(width="150px"))
            box.observe(lambda ch, key=key: self._on_box(key, ch["new"]), names="value")
            boxes.append(box)
        self._status_box = widgets.HTML(
            self._status_html(),
            layout=widgets.Layout(height="9em", overflow="auto", border="1px solid #ccc",
                                  padding="2px 6px"),
        )
        if not self._cids:
            canvas = self.fig.canvas
            self._cids = [canvas.mpl_connect("button_press_event", self._on_press),
                          canvas.mpl_connect("motion_notify_event", self._on_motion),
                          canvas.mpl_connect("button_release_event", self._on_release)]
        return widgets.VBox([widgets.HBox(boxes), self.fig.canvas, self._status_box])
