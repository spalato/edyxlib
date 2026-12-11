import matplotlib

matplotlib.use("module://ipympl.backend_nbagg")

import matplotlib.pyplot as plt
import numpy as np
import pytest

from pyspan import Linear

L, M, N = 2, 50, 20


@pytest.fixture
def lin():
    rng = np.random.default_rng(0)
    return Linear(
        wl=np.linspace(400, 700, M),
        od=rng.normal(size=(L, M, N)),
        fnames=["a.txt", "b.txt"],
    )


def test_shapes(lin):
    assert len(lin.rmsd) == L and lin.rmsd[0].shape == (N,)
    assert len(lin.od) == L and lin.od[0].shape == (M, N)
    assert lin.threshold.shape == (L,)
    assert lin.mean_spectra.shape == (L, M)
    assert list(lin.spectra_dict) == ["a.txt", "b.txt"]
    assert lin.spectra_dict["a.txt"].shape == (2, M)


def test_plot_smoke(lin):
    lay = lin.plot()
    lin.idx.value = 3
    lin.thresh_widget.value = 0.0  # reject everything in file 0
    assert lin.od[0].mask.all() and not lin.od[1].mask.any()
    assert lay is lin.main_lyt
    plt.close("all")


def test_calc_rmsd_is_rmsd_vs_median(lin):
    from pyspan.decisions import rmsd_vs_median
    np.testing.assert_array_equal(lin.rmsd, rmsd_vs_median(np.stack(lin.od), axis=-1))


def test_threshold_given_is_applied():
    rng = np.random.default_rng(0)
    od = rng.normal(size=(L, M, N))
    lin = Linear(wl=np.linspace(400, 700, M), od=od, fnames=["a", "b"], threshold=[7.0, 1e9])
    bad = lin.rmsd[0] > 7.0
    assert bad.any() and not bad.all()
    np.testing.assert_array_equal(lin.od[0].mask, np.broadcast_to(bad, (M, N)))
    assert not lin.od[1].mask.any()
    s = Linear(wl=np.linspace(400, 700, M), od=od, fnames=["a", "b"], threshold=7.0)
    np.testing.assert_array_equal(s.threshold, [7.0, 7.0])


def test_print_decisions_round_trip(lin, capsys):
    lin.plot()
    lin.thresh_widget.value = 5.0
    lin.print_decisions()
    ns = {"np": np}
    exec(capsys.readouterr().out, ns)
    again = Linear(wl=lin.wl, od=[o.data for o in lin.od], fnames=lin.fnames,
                   threshold=ns["threshold"])
    for a, b in zip(again.od, lin.od):
        np.testing.assert_array_equal(a.mask, b.mask)
    assert "Done" not in [w.description for w in lin.ctrl_lyt.children]
    plt.close("all")


def write_ab(path, wl, od):
    """A linear `.dat` file as `read_ab_dat` reads it: a first row of repetition
    indices, then wl and one column per repetition."""
    first = np.r_[0, np.arange(od.shape[1])]
    np.savetxt(path, np.vstack([first, np.column_stack([wl, od])]))


def test_from_files_forwards_threshold(tmp_path):
    rng = np.random.default_rng(0)
    wl = np.linspace(400, 700, M)
    fnames = [tmp_path / "a.dat", tmp_path / "b.dat"]
    for fn in fnames:
        write_ab(fn, wl, rng.normal(size=(M, N)))
    lin = Linear.from_files(fnames, threshold=7.0)
    np.testing.assert_array_equal(lin.threshold, [7.0, 7.0])
    assert any(o.mask.any() for o in lin.od)


def test_ragged_repetitions(tmp_path, capsys):
    """Files with different numbers of repetitions (issue #3: 100 and 50 on 261204)."""
    rng = np.random.default_rng(0)
    wl = np.linspace(400, 700, M)
    fnames = [tmp_path / "a.dat", tmp_path / "b.dat"]
    write_ab(fnames[0], wl, rng.normal(size=(M, 2 * N)))
    write_ab(fnames[1], wl, rng.normal(size=(M, N)))
    lin = Linear.from_files(fnames)
    assert [o.shape for o in lin.od] == [(M, 2 * N), (M, N)]
    assert [r.size for r in lin.rmsd] == [2 * N, N]
    assert lin.mean_spectra.shape == (2, M)
    lin.plot()
    lin.idx.value = 2 * N - 1  # last repetition of file a
    lin.file_select.value = fnames[1]
    assert lin.idx.max == N - 1 and lin.idx.value == N - 1
    lin.thresh_widget.value = 0.0  # reject everything in file b
    assert lin.od[1].mask.all() and np.isnan(lin.mean_spectra[1]).all()
    lin.print_decisions()
    ns = {"np": np}
    exec(capsys.readouterr().out, ns)
    again = Linear.from_files(fnames, threshold=ns["threshold"])
    np.testing.assert_array_equal(again.mean_spectra, lin.mean_spectra)
    plt.close("all")


def test_from_files_wavelengths_differ(tmp_path):
    wl = np.linspace(400, 700, M)
    write_ab(tmp_path / "a.dat", wl, np.ones((M, N)))
    write_ab(tmp_path / "b.dat", wl + 1, np.ones((M, N)))
    with pytest.raises(ValueError, match="wavelengths differ"):
        Linear.from_files([tmp_path / "a.dat", tmp_path / "b.dat"])


def test_default_threshold_applied_at_once(capsys):
    # The default threshold applies to all files at once, visited or not, so the
    # `print_decisions` literal reproduces the session.
    rng = np.random.default_rng(0)
    od = rng.normal(size=(L, M, N))
    od[:, :, 7] += 5  # one outlier repetition per file
    lin = Linear(wl=np.linspace(400, 700, M), od=od, fnames=["a", "b"])
    expected = np.zeros((L, M, N), dtype=bool)
    expected[:, :, 7] = True
    np.testing.assert_array_equal(np.stack([o.mask for o in lin.od]), expected)
    lin.plot()
    lin.file_select.value = "b"
    lin.file_select.value = "a"
    np.testing.assert_array_equal(np.stack([o.mask for o in lin.od]), expected)
    lin.print_decisions()
    ns = {"np": np}
    exec(capsys.readouterr().out, ns)
    again = Linear(wl=lin.wl, od=od, fnames=["a", "b"], threshold=ns["threshold"])
    np.testing.assert_array_equal(np.stack([o.mask for o in again.od]), expected)
    plt.close("all")
