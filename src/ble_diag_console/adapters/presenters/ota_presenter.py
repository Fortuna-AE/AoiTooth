"""OTA ViewModel: drives :class:`~ble_diag_console.application.ota.OtaSession` and
formats progress for the GUI's OTA tab. Qt-independent.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass

from ...application.ota import OtaSession
from ...domain.ota import OtaProgress, OtaState

ProgressCallback = Callable[["OtaProgressViewModel"], None]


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


class OtaPresenter:
    """One instance is good for one upload attempt; the GUI builds a new one per run."""

    def __init__(self, session: OtaSession) -> None:
        self._session = session
        self._cancelled = False
        self._start_time: float | None = None

    def request_cancel(self) -> None:
        self._cancelled = True

    async def run(
        self, image: bytes, on_progress: ProgressCallback, *, name: str = ""
    ) -> OtaProgress:
        self._cancelled = False
        self._start_time = time.monotonic()

        def handle_progress(progress: OtaProgress) -> None:
            on_progress(self._to_view_model(progress))

        return await self._session.run(
            image, on_progress=handle_progress, is_cancelled=self._is_cancelled, name=name
        )

    def _is_cancelled(self) -> bool:
        return self._cancelled

    def _to_view_model(self, progress: OtaProgress) -> OtaProgressViewModel:
        fraction = progress.fraction or 0.0
        elapsed = time.monotonic() - self._start_time if self._start_time is not None else 0.0
        remaining = elapsed * (1 - fraction) / fraction if fraction > 0 else None
        return OtaProgressViewModel(
            state=progress.state,
            bytes_written=progress.bytes_written,
            image_size=progress.image_size or 0,
            percent=int(fraction * 100),
            elapsed_seconds=elapsed,
            estimated_remaining_seconds=remaining,
        )
