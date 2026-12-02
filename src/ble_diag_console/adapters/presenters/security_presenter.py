"""Security status ViewModel: formats the encryption warm-up result for the
GUI's connection bar. Qt-independent.
"""

from dataclasses import dataclass

from ...application.security import SecuritySession


@dataclass(frozen=True)
class SecurityStatusViewModel:
    supported: bool
    established: bool

    @property
    def display(self) -> str:
        if not self.supported:
            return ""  # profile declares no probe; nothing to show
        return "🔒 セキュア接続: 確立" if self.established else "🔓 セキュア接続: 未確立"


class SecurityPresenter:
    def __init__(self, session: SecuritySession) -> None:
        self._session = session

    async def warm_up(self) -> SecurityStatusViewModel:
        if not self._session.is_supported:
            return SecurityStatusViewModel(supported=False, established=False)
        established = await self._session.warm_up()
        return SecurityStatusViewModel(supported=True, established=established)
