from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    field_validator,
    model_validator,
)

Name = Annotated[str, Field(pattern=r"^[\w-]+$")]
Url = Annotated[str, Field(pattern=r"^https?://[^/\s?#]+(/[^\s?#]*)?$")]
Ratio = Annotated[float, Field(ge=0, le=1)]
Norm = tuple[Ratio, Ratio]


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Gateway(Settings):
    base_url: Url
    rack_id: Name
    profile: Name = "human_default"
    request_timeout_sec: PositiveFloat = 15
    seed: NonNegativeInt | None = None


class Virtual(Settings):
    daemon_base_url: Url = "http://127.0.0.1:8770"
    channel: Literal["mock_phone", "stage"] = "mock_phone"
    connect_timeout_sec: PositiveFloat = 5


class Web(Settings):
    host: str = "0.0.0.0"
    port: int = Field(default=8780, ge=1, le=65535)
    wait_for_client_timeout_sec: PositiveFloat = 60
    clock_sync_rounds: PositiveInt = 5

    @field_validator("port")
    @classmethod
    def reserved(cls, v: int) -> int:
        if v in (8760, 8761, 8770):
            raise ValueError("reserved Loom port")
        return v


class Target(Settings):
    mode: Literal["virtual_stage", "web_target"]
    phone_id: Name
    virtual_stage: Virtual = Virtual()
    web_target: Web = Web()


class Runner(Settings):
    default_suite: Name = "standard"
    inter_action_quiet_ms: NonNegativeFloat = 300
    attribution_pad_before_ms: NonNegativeFloat = 120
    attribution_pad_after_ms: NonNegativeFloat = 180
    post_action_settle_ms: NonNegativeFloat = 150


class GridLimits(Settings):
    max_rms_px: NonNegativeFloat
    max_rms_mm: NonNegativeFloat
    max_single_error_px: NonNegativeFloat
    max_single_error_mm: NonNegativeFloat


class SwipeLimits(Settings):
    max_frechet_px: NonNegativeFloat
    max_frechet_mm: NonNegativeFloat
    max_mean_normal_px: NonNegativeFloat
    max_mean_normal_mm: NonNegativeFloat
    min_velocity_corr: float = Field(ge=-1, le=1)
    min_sample_rate_hz: NonNegativeFloat


class TimingLimits(Settings):
    max_abs_dwell_bias_ms: NonNegativeFloat
    max_dwell_rmse_ms: NonNegativeFloat
    slope_min: float
    slope_max: float

    @model_validator(mode="after")
    def bounds(self) -> Self:
        if self.slope_min > self.slope_max:
            raise ValueError("inverted slope bounds")
        return self


class HealthLimits(Settings):
    max_miss_rate: Ratio
    max_split_touch_rate: Ratio
    max_stuck_touch_rate: Ratio
    max_contact_area_cv: NonNegativeFloat


class Thresholds(Settings):
    grid_accuracy: GridLimits
    swipe_fidelity: SwipeLimits
    timing_solenoid: TimingLimits
    touch_health: HealthLimits


class Output(Settings):
    artifacts_dir: Path = Path("artifacts")


class EvalConfig(Settings):
    gateway: Gateway
    target: Target
    runner: Runner = Runner()
    thresholds: Thresholds
    output: Output = Output()


class Module(Settings):
    enabled: bool = True


class Grid(Module):
    normalized_points: list[Norm] = Field(min_length=1)
    repeats: PositiveInt = 1
    dwell_ms: PositiveFloat


class Swipe(Settings):
    label: str
    start_norm: Norm
    end_norm: Norm
    duration_ms: PositiveFloat


class Swipes(Module):
    swipes: list[Swipe] = Field(min_length=1)


class Timing(Module):
    point_norm: Norm
    dwell_gradient_ms: list[PositiveFloat] = Field(min_length=1)
    repeats_per_level: PositiveInt
    burst_tap_count: NonNegativeInt
    burst_dwell_ms: PositiveFloat
    burst_inter_action_quiet_ms: NonNegativeFloat


class SuiteInfo(Settings):
    name: Name
    description: str = ""


class SuiteConfig(Settings):
    suite: SuiteInfo
    grid_accuracy: Grid
    swipe_fidelity: Swipes
    timing_solenoid: Timing
    touch_health: Module

    @model_validator(mode="after")
    def has_actions(self) -> Self:
        if not any(
            x.enabled for x in (self.grid_accuracy, self.swipe_fidelity, self.timing_solenoid)
        ):
            raise ValueError("no enabled actions")
        return self


def _find(relative: Path, start: Path) -> Path:
    for root in (start, *start.parents, Path(__file__).resolve().parents[2]):
        candidate = root / "config" / relative
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError(relative)


def resolve_eval_config_path(config: str | Path | None = None, preset: str | None = None) -> Path:
    if config is not None:
        if preset is not None:
            raise ValueError("choose --config or --preset")
        return Path(config).resolve(strict=True)
    if preset is not None and preset not in ("virtual", "web_target"):
        raise ValueError("unknown preset")
    return _find(Path(f"presets/{preset}.yaml" if preset else "eval.yaml"), Path.cwd())


def resolve_suite_path(suite: str = "standard", config_path: Path | None = None) -> Path:
    if Path(suite).suffix in (".yaml", ".yml"):
        return Path(suite).resolve(strict=True)
    if Path(suite).name != suite:
        raise ValueError("invalid suite name")
    base = config_path.resolve().parent if config_path else Path.cwd()
    for folder in (base, base.parent):
        local = folder / "suites" / f"{suite}.yaml"
        if local.is_file():
            return local
    return _find(Path("suites") / f"{suite}.yaml", base)


def load_config(path: Path) -> EvalConfig:
    return EvalConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf8")))


def load_suite(path: Path) -> SuiteConfig:
    return SuiteConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf8")))
