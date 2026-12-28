"""OTA ViewModel: the chosen image and its version (REQ-OTA-002, 003), the transfer's
progress (REQ-OTA-004) and the five steps with their outcome (REQ-OTA-005).
Qt-independent. One instance per device, kept for the whole session, so the last
OTA's outcome stays on the tab after the reboot and reconnect.
Requirement IDs refer to ``docs/20-requirements/requirements.md``.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass

from ...application.ota import STEP_LABELS, FlowState, OtaFlow, OtaRecord, StepState

__all__ = ["STEP_LABELS", "StepState"]  # for the view, which binds to this module only
from ...domain.ota import OtaProgress, OtaState, image_version

UNKNOWN = "不明"
MARKS = {StepState.OK: "✓", StepState.NG: "✗", StepState.RUNNING: "…", StepState.PENDING: "・"}

ChangeCallback = Callable[["OtaViewModel"], None]


@dataclass(frozen=True)
class OtaProgressViewModel:
    state: OtaState
    bytes_written: int
    image_size: int
    percent: int
    elapsed_seconds: float
    estimated_remaining_seconds: float | None

    @property
    def display(self) -> str:
        return f"{self.percent}%  ({self.bytes_written:,} / {self.image_size:,} バイト)"

    @property
    def time_text(self) -> str:
        """REQ-OTA-004: elapsed, and a rough remaining time."""
        rest = self.estimated_remaining_seconds
        remaining = f"、残り 約 {_duration(rest)}" if rest is not None else ""
        return f"経過 {_duration(self.elapsed_seconds)}{remaining}"


@dataclass(frozen=True)
class StepViewModel:
    label: str
    mark: str
    note: str
    state: StepState


@dataclass(frozen=True)
class OtaViewModel:
    state: FlowState
    state_text: str
    message: str
    tone: str  # "green", "amber", "red" or "" for the message colour
    steps: tuple[StepViewModel, ...]
    running: bool  # not finished yet: 「Start OTA」 and 「切断」 are refused
    cancellable: bool  # REQ-OTA-010: during the transfer only


def _duration(seconds: float) -> str:
    s = max(int(round(seconds)), 0)
    return f"{s // 60}:{s % 60:02d}"


def _tone(state: FlowState) -> str:
    return {
        FlowState.VERIFIED: "green",
        FlowState.MISMATCH: "amber",
        FlowState.ERROR: "red",
        FlowState.LOST: "red",
    }.get(state, "")


def describe(record: OtaRecord) -> OtaViewModel:
    return OtaViewModel(
        state=record.state,
        state_text=record.state.value,
        message=record.message,
        tone=_tone(record.state),
        steps=tuple(StepViewModel(s.label, MARKS[s.state], s.note, s.state) for s in record.steps),
        running=not record.state.finished,
        cancellable=record.state.cancellable,
    )


class OtaPresenter:
    def __init__(
        self,
        flow: OtaFlow,
        *,
        current_version: Callable[[], str | None] = lambda: None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._flow = flow
        self._current_version = current_version
        self._clock = clock
        self._image: bytes | None = None
        self._name = ""
        self._cancelled = False
        self._start_time: float | None = None

    # ---- the image (REQ-OTA-001〜003) ----

    def choose(self, image: bytes, name: str) -> None:
        self._image, self._name = image, name

    @property
    def has_image(self) -> bool:
        return bool(self._image)

    def image_text(self) -> str:
        if not self._image:
            return "イメージサイズ: —"
        return f"イメージサイズ: {len(self._image):,} バイト"

    def versions_text(self) -> str:
        """REQ-OTA-003: the running firmware next to the file's."""
        current = self._current_version() or UNKNOWN
        expected = (image_version(self._image) if self._image else None) or UNKNOWN
        return f"現在の firmware: {current}　→　ファイル: {expected}"

    # ---- the run ----

    def view(self) -> OtaViewModel | None:
        record = self._flow.record
        return describe(record) if record is not None else None

    def request_cancel(self) -> None:
        self._cancelled = True

    async def run(
        self,
        on_progress: Callable[[OtaProgressViewModel], None],
        on_change: ChangeCallback,
    ) -> OtaViewModel:
        if not self._image:
            raise ValueError("no image chosen")
        self._cancelled = False
        self._start_time = self._clock()
        record = await self._flow.run(
            self._image,
            name=self._name,
            on_progress=lambda p: on_progress(self._to_view_model(p)),
            on_change=lambda r: on_change(describe(r)),
            is_cancelled=lambda: self._cancelled,
        )
        return describe(record)

    def _to_view_model(self, progress: OtaProgress) -> OtaProgressViewModel:
        fraction = progress.fraction or 0.0
        start = self._start_time if self._start_time is not None else self._clock()
        elapsed = self._clock() - start
        remaining = elapsed * (1 - fraction) / fraction if fraction > 0 else None
        return OtaProgressViewModel(
            state=progress.state,
            bytes_written=progress.bytes_written,
            image_size=progress.image_size or 0,
            percent=int(fraction * 100),
            elapsed_seconds=elapsed,
            estimated_remaining_seconds=remaining,
        )
