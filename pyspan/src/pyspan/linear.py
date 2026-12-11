"""Linear spectra inspection (moved from the legacy ``pyspan.inspect``)."""
import numpy as np
import numpy.typing as npt
import logging
import matplotlib.pyplot as plt
from mpl_toolkits.axes_grid1.axes_divider import make_axes_locatable
import ipywidgets as widgets
from edyx.io import read_ab_dat
from attrs import define, field

from pyspan.decisions import format_literal, rmsd_vs_median

logger = logging.getLogger(__name__)

# TODO: add a way to save only the required data to a file
# - wl, od, filenames, rmsd, thresholds ...


def calc_rmsd(od):
    """Compute rmsd of data vs median of individual files.

    Parameters
    ---------
    od : (L,M,N) np.ndarray
        OD values for L files, M wavelength and N repetitions.

    Returns
    -------
    rmsd : (L, N) np.ndarray
        Root-mean square difference of individual spectra vs the median for that file.
    """
    return rmsd_vs_median(od, axis=-1)


@define
class Linear:
    """
    Inspect linear spectra, set rejection threshold and compute the mean.

    Refer to the example notebooks for documentation.

    Parameters
    ----------
    wl : (M,) np.ndarray
        Wavelength array
    od : list of (M, N_i) arrays, or (L, M, N) array
        Optical density for L files, M wavelengths and N_i repetitions; the number of
        repetitions may differ between files. Stored as a list of (M, N_i) masked
        arrays, the mask marking the rejected repetitions.
    fnames: list, len(fnames)==L
        List of filenames
    threshold : float or (L,) array, optional
        RMSD thresholds, e.g. pasted from the output of `print_decisions`. Default: mean +
        3.5 std of the RMSD of each file. Applied at once to all files; a large
        value rejects nothing.

    Attributes
    ----------
    rmsd : list of (N_i,) arrays
        RMSD of each repetition against the median of its file.

    """
    wl: npt.NDArray = field(factory=lambda: np.empty((0,))) # ensure 1D
    od: list = field(factory=list)  # list of (M, N_i) masked arrays
    fnames: list = field(factory=list)
    fig: plt.Figure = field(init=False, repr=False)
    ax_spec: plt.Axes = field(init=False, repr=False)
    ax_rmsd: plt.Axes = field(init=False, repr=False)
    curves: list = field(factory=list, init=False, repr=False)
    mean_line = field(default=None, init=False, repr=False)
    rmsd = field(default=None, init=False)
    rmsd_line = field(default=None, init=False, repr=False)
    rmsd_cursor = field(default=None, init=False, repr=False)
    file_select = field(init=False, repr=False)
    idx = field(init=False, repr=False)
    thresh_widget = field(init=False, repr=False)
    threshold = field(factory=lambda: np.empty((0,)))
    thresh_line = field(init=False, repr=False)
    ascale_btn = field(init=False, repr=False)
    ctrl_lyt = field(init=False, repr=False)
    main_lyt = field(init=False, repr=False)

    def __attrs_post_init__(self):
        # one (M, N_i) masked array per file, with a concrete mask, all false
        self.od = [np.ma.masked_array(np.asarray(np.ma.getdata(o), dtype=float), mask=False)
                   for o in self.od]
        for i, o in enumerate(self.od):
            if o.ndim != 2 or o.shape[0] != self.wl.size:
                raise ValueError(f"od[{i}] has shape {o.shape}, expected ({self.wl.size}, N): "
                                 "wavelengths x repetitions")
        if self.fnames and self.od and len(self.fnames) != len(self.od):
            raise ValueError(f"{len(self.fnames)} file names for {len(self.od)} files in od")
        self.rmsd = [calc_rmsd(o.data[np.newaxis])[0] for o in self.od]
        logger.debug("od shapes: %r", [o.shape for o in self.od])
        if np.size(self.threshold) == 0:
            # reasonable default threshold
            self.threshold = np.array([np.round(r.mean() + 3.5 * r.std(), 2) for r in self.rmsd])
        L = len(self.od)
        self.threshold = np.broadcast_to(np.asarray(self.threshold, dtype=float), (L,)).copy()
        for o, r, thr in zip(self.od, self.rmsd, self.threshold):
            o.mask[:] = (r > thr)[np.newaxis, :]
        # if self.autorun:
        #     self.rmsd = calc_rmsd(self.od.data)
        #     return self.plot()

    def plot(self, fig=None, ax=None):
        # Generate new figure and axes if required
        if fig is None:
            with plt.ioff():
                self.fig = plt.figure(figsize=(6, 4.2))
        else:
            self.fig = fig
        if ax is None:
            self.ax_spec = plt.gca() if fig is None else ax[0]
        else:
            self.ax_spec = ax
        self.ax_rmsd = make_axes_locatable(self.ax_spec).append_axes("top", "50%", 0.1)
        self.ax_rmsd.tick_params(axis="x", bottom=False, top=True, labelbottom=False, labeltop=True)
        # generate control widgets
        #   File selection menu
        self.file_select = widgets.Dropdown(options=self.fnames,
                            layout=widgets.Layout(width='150px'))
        #   Spectrum index slider
        self.idx = widgets.IntSlider(
            value=0, min=0, max=self.od[self.file_select.index].shape[1] - 1,
            description="i",
            layout=widgets.Layout(description_width= 'initial'))
        self.thresh_widget = widgets.FloatText(
            value=self.threshold[self.file_select.index], description="Threshold", step=0.5,
        )
        #   Rescale button
        self.ascale_btn = widgets.Button(description="Rescale", icon="arrows-alt-v")

        # Setup layout
        self.ctrl_lyt = widgets.HBox([self.file_select, self.idx, self.thresh_widget, self.ascale_btn])
        self.main_lyt = widgets.VBox([self.ctrl_lyt, self.fig.canvas])

        # Generate curves
        self.curves = self.ax_spec.plot(self.wl, self.od[self.file_select.index].data[:, self.idx.value])
        mean_kw = dict(lw=0.5, c="k")
        self.mean_line = self.ax_spec.plot(
            self.wl,
            self.od[self.file_select.index].mean(axis=-1),
            **mean_kw
        )[0]
        self.rmsd_line = self.ax_rmsd.plot(
            self.rmsd[self.file_select.index],
            lw=0.8,
        )[0]
        self.rmsd_cursor = self.ax_rmsd.axvline(self.idx.value, color="k", lw=0.5, zorder=-10)
        self.thresh_line = self.ax_rmsd.axhline(self.thresh_widget.value, color="r", lw=0.8, ls="--")
        # Connect widgets to callbacks
        self.ascale_btn.on_click(self.autoscale)
        self.file_select.observe(self._update, names="value")
        self.idx.observe(self._update, names="value")
        self.thresh_widget.observe(self.on_thresh_change, names="value")
        # self.set_thresh_btn.on_click(self.apply_threshold)

        # final styling
        self.ax_spec.set_xlabel("wl (nm)")
        self.ax_spec.set_ylabel("A (mOD)")
        self.ax_rmsd.autoscale(axis="x", tight=True)
        self.ax_rmsd.set_ylabel("RMSD")
        self.ax_rmsd.set_xlabel("Index i")
        self.ax_rmsd.xaxis.set_label_position('top')
        self._update()
        self.autoscale()
        self.fig.tight_layout(pad=0.1)
        return self.main_lyt

    def _update(self, change=None, redraw_all=False):
        # get the file index
        fidx = self.file_select.index
        if change and change.owner == self.file_select:
            # repetitions differ between files; may clamp idx, which calls _update again
            self.idx.max = self.od[fidx].shape[1] - 1
        # extra styling
        od_colors = {
            False: "C0",
            True: "C3",
        }
        # update the data
        for j, c in enumerate(self.curves):
            c.set_ydata(self.od[fidx].data[:, self.idx.value])
            # set the correct color
            rejected = np.any(np.ma.getmaskarray(self.od[fidx])[:, self.idx.value])
            c.set_color(od_colors[rejected])
        # update idx cursor in rmds plot
        self.rmsd_cursor.set_xdata([self.idx.value, self.idx.value])
        # update mean line, rmsd line, update threshold widget
        if redraw_all or (change and (change.owner == self.file_select)):
            self.mean_line.set_ydata(self.od[fidx].mean(axis=-1))
            self.rmsd_line.set_data(np.arange(self.rmsd[fidx].size), self.rmsd[fidx])
            self.autoscale()
            self.thresh_widget.value = self.threshold[fidx]

    def on_thresh_change(self, change=None):
        fidx = self.file_select.index
        # get the data from the "change object" if available, otherwise from the widget.
        if change:
            thresh = change.new
            logger.debug(f"Threshold changed: {change.old} -> {change.new}")
        else:
            thresh = self.thresh_widget.value
            logger.debug(f"Threshold value:{thresh}")
        # sync with record
        self.threshold[fidx] = thresh
        logger.info("threshold[%d] (%s) = %r", fidx, self.fnames[fidx] if self.fnames else fidx, thresh)
        # determine if it is bad.
        isbad = self.rmsd[fidx] > thresh
        self.od[fidx].mask[:] = isbad[np.newaxis, :]
        self.thresh_line.set_ydata([thresh, thresh])
        self._update(redraw_all=True)

    def print_decisions(self):
        """Print the thresholds as code to paste in the decisions cell (`Linear(..., threshold=...)`)."""
        print(format_literal("threshold", self.threshold))

    def autoscale(self, *args):
        dat = self.od[self.file_select.index]
        lo = np.min(dat)
        hi = np.max(dat)
        mrg = (hi - lo) * 0.02
        self.ax_spec.set_ylim(lo - mrg, hi + mrg)
        self.ax_spec.set_xlim(self.wl[0], self.wl[-1])
        lo = np.min(self.rmsd[self.file_select.index])
        hi = np.max(self.rmsd[self.file_select.index])
        mrg = (hi - lo) * 0.02
        self.ax_rmsd.set_ylim(lo - mrg, hi + mrg)
        self.ax_rmsd.set_xlim(0, self.rmsd[self.file_select.index].size)
    @property
    def mean_spectra(self):
        """
        Average spectra after rejection of invalid shots. Shape (L, M) for L files and M wavelengths.
        NaN for a file with every repetition rejected.
        """
        return np.array([np.ma.filled(o.mean(axis=-1), np.nan) for o in self.od])

    @property
    def spectra_dict(self):
        """
        Average spectra as dict of `filename: np.array([wl, od])`  pairs.
        """
        return dict(zip(
            self.fnames,
            [np.vstack([self.wl, self.mean_spectra[i,:]]) for i in range(self.mean_spectra.shape[0])]
        ))


    @classmethod
    def from_files(cls, fnames, **kwargs):
        """
        Load a Linear object from a list of files.

        Each file is read with `edyx.io.read_ab_dat`; the number of repetitions may
        differ between files, the wavelengths may not.

        Parameters
        ----------
        fnames : iterable
            List of files to read.
        **kwargs
            Passed to `Linear`, e.g. `threshold=` pasted from `print_decisions`.

        Returns
        -------
        l : Linear
            Linear object for inspection.
        """
        fnames = list(fnames)
        dat = [read_ab_dat(fn) for fn in fnames]
        wl = dat[0][0]
        for fn, (w, _) in zip(fnames, dat):
            if w.shape != wl.shape or not np.allclose(w, wl):
                raise ValueError(f"{fn}: wavelengths differ from those of {fnames[0]}")
        return cls(wl=wl, od=[d[1] for d in dat], fnames=fnames, **kwargs)



