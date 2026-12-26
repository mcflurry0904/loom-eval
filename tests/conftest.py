import pytest

from loom_eval.config import load_config, load_suite, resolve_eval_config_path, resolve_suite_path
from loom_eval.projection import Projection
from loom_eval.schemas import Slot


@pytest.fixture
def cfg():
    return load_config(resolve_eval_config_path())


@pytest.fixture
def suite():
    return load_suite(resolve_suite_path())


@pytest.fixture
def slot():
    return Slot(
        slot_id="phone_01",
        screen_resolution=(1080, 2400),
        safe_margin_mm=2,
        calibration_points={
            "pixel": [(0, 0), (1080, 0), (1080, 2400), (0, 2400)],
            "physical_mm": [(0, 0), (108, 0), (108, 240), (0, 240)],
        },
    )


@pytest.fixture
def proj(slot):
    return Projection(slot)
