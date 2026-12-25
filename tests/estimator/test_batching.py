import numpy as np

from src.estimator.data.batching import pad_and_mask
from src.estimator.data.dataset import LabelScaler, split


def test_pad_and_mask_shapes_and_values():
    sets = [np.ones((2, 3)), np.ones((4, 3)) * 2]
    out, mask = pad_and_mask(sets, 3)
    assert out.shape == (2, 4, 3) and mask.shape == (2, 4, 1)
    assert mask[:, :, 0].tolist() == [[1, 1, 0, 0], [1, 1, 1, 1]]
    assert (out[0, 2:] == 0).all() and (out[1] == 2).all()


def test_empty_set_gets_one_zero_row_with_mask_1():
    out, mask = pad_and_mask([np.zeros((0, 5)), np.ones((2, 5))], 5)
    assert mask[0, :, 0].tolist() == [1, 0]
    assert (out[0] == 0).all()
    out, mask = pad_and_mask([np.zeros((0, 5))], 5)     # whole batch empty
    assert out.shape == (1, 1, 5) and mask[0, 0, 0] == 1


def test_label_scaler_round_trip():
    counts = np.array([0, 1, 10, 1000, 10**6])
    s = LabelScaler.fit(counts)
    y = s.scale(counts)
    assert y.min() == 0 and y.max() == 1
    back = s.unscale(y)
    assert np.allclose(back[1:], counts[1:], rtol=1e-4) and back[0] == 1   # 0 -> 1


def test_split_is_disjoint_and_fixed():
    tr, va = split(100, 0.1, seed=0)
    assert len(va) == 10 and len(tr) == 90
    assert not set(tr) & set(va)
    assert (split(100, 0.1, seed=0)[1] == va).all()
