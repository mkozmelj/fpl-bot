"""The xP model behind each ``ModelName``."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from fplbot.prediction.baseline import baseline_xp
from fplbot.prediction.settings import XpSettings
from fplbot.prediction.snapshot import Override, Snapshot
from fplbot.prediction.xp_model import core_xp
from fplbot.prediction.xp_table import ModelName, XpTable


class XpModel(Protocol):
    def __call__(
        self, snapshot: Snapshot, overrides: Sequence[Override], settings: XpSettings = ...
    ) -> XpTable: ...


XP_MODELS: Mapping[ModelName, XpModel] = {"core": core_xp, "baseline": baseline_xp}
