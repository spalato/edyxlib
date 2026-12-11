import matplotlib

matplotlib.use("module://ipympl.backend_nbagg")

import types
from pathlib import Path

import ipywidgets as widgets
import matplotlib.pyplot as plt
import numpy as np
import pytest
from edyx.tana import itos_calibration, itos_peaks

from pyspan import ItosCalibrator

DATA = Path(__file__).parents[2] / "edyx" / "examples" / "250709"  # monorepo checkout
PEAKS = dict(width=4, prominence=40, height=200)  # the lab's choice on 250709


@pytest.fixture(autouse=True)
def _close():
    yield
    plt.close("all")


@pytest.fixture
def itos():
    return np.loadtxt(DATA / "s00_ITOS_ab_250709.dat").T


def test_initial_calibration(itos):
    wl, spec = itos
    calib = ItosCalibrator(wl, spec, peaks=PEAKS)
    expected = itos_calibration(wl, *itos_peaks(wl, spec, **PEAKS))
    assert calib.ok
    np.testing.assert_array_equal(calib.calibration["y"], expected["y"])
    np.testing.assert_array_equal(calib.observed, expected["fit"]["points"][:, 0])
    assert "6 pairs" in calib.status and "max |residual|" in calib.status
    assert calib.ax.get_title().startswith("calibrated")


def test_count_mismatch_shows_status(itos):
    calib = ItosCalibrator(*itos, peaks=PEAKS)
    calib.set_peaks(height=None)  # 6 vs 7 peaks
    assert calib.peaks == dict(width=4, prominence=40)
    assert not calib.ok
    assert calib.status.startswith("6 peaks in the measured spectrum")
    assert calib.ax.get_title() == "6 vs 7 peaks: no calibration"
    assert len(calib._cal_meas.get_xdata()) == 0
    with pytest.raises(ValueError, match="peaks in the measured spectrum"):
        calib.calibration


def test_bounds_and_saturation_follow_itos_peaks(itos):
    wl, spec = itos
    calib = ItosCalibrator(wl, spec, peaks=PEAKS)
    calib.set_bounds((500.04, 300))
    assert calib.bounds == (300.0, 500.0)
    o, a = itos_peaks(wl, spec, bounds=(300, 500), **PEAKS)
    np.testing.assert_array_equal(calib.observed, o)
    np.testing.assert_array_equal(calib.assigned, a)
    calib.set_bounds(None)
    calib.set_saturation(1000.4)
    assert calib.saturation == 1000.0
    o, _ = itos_peaks(wl, np.where(spec > 1000, np.nan, spec), **PEAKS)
    np.testing.assert_array_equal(calib.observed, o)


def test_invalid_peak_parameters():
    with pytest.raises(ValueError, match="unknown peak parameter"):
        ItosCalibrator(np.arange(10.0), np.zeros(10), peaks=dict(wlen=3))


def test_print_decisions_round_trip(itos, capsys):
    calib = ItosCalibrator(*itos, peaks=PEAKS)
    calib.set_bounds((320, 560))
    calib.set_saturation(1800)
    assert calib.ok
    calib.print_decisions()
    ns = {"np": np}
    exec(capsys.readouterr().out, ns)
    again = ItosCalibrator(*itos, peaks=ns["peaks"], bounds=ns["bounds"],
                           saturation=ns["saturation"])
    np.testing.assert_array_equal(again.calibration["y"], calib.calibration["y"])


def event(calib, xdata, ydata):
    """A mouse event on the plot at data coordinates (xdata, ydata)."""
    x, y = calib.ax.transData.transform((xdata, ydata))
    return types.SimpleNamespace(inaxes=calib.ax, x=x, y=y, xdata=xdata, ydata=ydata)


def test_drag_bound_and_saturation(itos):
    calib = ItosCalibrator(*itos, peaks=PEAKS, bounds=(300, 600))
    calib._on_press(event(calib, 600, 500))      # on the upper bound
    calib._on_motion(event(calib, 500, 500))
    assert calib.bounds == (300, 600)             # not committed while dragging
    calib._on_release(event(calib, 500, 500))
    assert calib.bounds == (300.0, 500.0)
    assert calib.observed.max() < 500
    calib.set_saturation(1500)
    calib._on_press(event(calib, 450, 1500))     # on the saturation line
    calib._on_motion(event(calib, 450, 1200))
    calib._on_release(event(calib, 450, 1200))
    assert calib.saturation == 1200.0


def test_press_far_from_lines_does_nothing(itos):
    calib = ItosCalibrator(*itos, peaks=PEAKS, bounds=(300, 600), saturation=1500)
    calib._on_press(event(calib, 450, 500))
    calib._on_motion(event(calib, 420, 600))
    calib._on_release(event(calib, 420, 600))
    assert calib.bounds == (300, 600) and calib.saturation == 1500


def test_boxes(itos):
    calib = ItosCalibrator(*itos, peaks=PEAKS)
    calib._on_box("height", "  ")
    assert "height" not in calib.peaks
    calib._on_box("height", "200")
    assert calib.peaks["height"] == 200 and calib.ok
    calib._on_box("width", "abc")
    assert calib.peaks["width"] == 4 and "not a number" in calib.status
    calib._on_box("width", "3.5")
    assert calib.peaks["width"] == 3.5


def test_show(itos):
    calib = ItosCalibrator(*itos, peaks=PEAKS)
    lay = calib.show()
    assert isinstance(lay, widgets.VBox)
    boxes = lay.children[0].children
    assert [b.description for b in boxes] == ["width", "prominence", "height", "distance"]
    assert [b.value for b in boxes] == ["4", "40", "200", ""]
    boxes[2].value = ""  # height removed: 6 vs 7 peaks
    assert "7 in the reference" in lay.children[2].value


def test_click_on_default_saturation_line_leaves_nothing_out(itos):
    """With no level, the line sits above the maximum: a click without a drag keeps
    every point and the calibration."""
    wl, spec = itos
    calib = ItosCalibrator(wl, spec, peaks=PEAKS)
    y = calib._sat.get_ydata()[0]
    assert y == np.nanmax(spec) + 20
    calib._on_press(event(calib, 450, y))
    calib._on_release(event(calib, 450, y))
    assert calib.saturation > np.nanmax(spec)
    assert calib.ok and calib.observed.size == 6


def test_calibrated_spectrum_in_view(itos):
    """The x range covers both the measured and the calibrated axes."""
    wl, spec = itos
    calib = ItosCalibrator(wl, spec, peaks=PEAKS)
    y = calib.calibration["y"]
    lo, hi = calib.ax.get_xlim()
    assert lo <= min(wl.min(), y.min()) and hi >= max(wl.max(), y.max())


def test_changes_keep_the_zoom(itos):
    """A change keeps the current view; the range only widens when the calibrated axis
    goes beyond what was shown."""
    wl, spec = itos
    calib = ItosCalibrator(wl, spec, peaks=PEAKS)
    calib.ax.set_xlim(400, 450)  # a toolbar zoom
    calib.set_saturation(1800)
    calib.set_peaks(height=None)  # 6 vs 7 peaks: no calibration
    calib.set_peaks(height=200)
    np.testing.assert_allclose(calib.ax.get_xlim(), (400, 450))
