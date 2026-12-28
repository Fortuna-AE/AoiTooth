"""Bug report ViewModel: the files of the report and the zip that holds them
(REQ-RPT-001〜003). Qt-independent. Requirement IDs refer to
``docs/20-requirements/requirements.md``.

Everything comes from what the app still holds about the viewed device — its
recording and log outlive the session — so a report can be saved after the device
disconnected (REQ-RPT-003).
"""

import io
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ...application.ble_log import COMMON, BleLog, hex_text
from ...application.devices import DeviceManager
from ...application.ota import OtaRecord, StepState
from ...application.recording import Recording
from ...domain.errors import BleDiagError, UnknownCharacteristicError
from ...domain.profile import Profile
from ...domain.uuids import normalize_uuid
from ..codec import Codec
from ..recording_csv import csv_text, file_part
from .device_presenter import security_text, status_text
from .log_presenter import LogPresenter

NO_DEVICE = "no-device"
DESCRIPTIONS = {
    "report.md": "環境・デバイス・characteristic の値・直近の OTA",
    "ble-log.txt": "このデバイスとスキャンの BLE ログ全件（表示中のレベルに関係なく DEBUG まで）",
    "diagnostics.csv": "接続開始からの記録",
}
_STEP_MARKS = {StepState.OK: "[OK]", StepState.NG: "[NG]", StepState.RUNNING: "[..]"}


@dataclass(frozen=True)
class Environment:
    app: str  # "ble-diag-console 0.7.0"
    os: str


@dataclass(frozen=True)
class ReportFile:
    name: str
    data: bytes
    description: str

    @property
    def size_text(self) -> str:
        n = len(self.data)
        return f"{n} B" if n < 1024 else f"{n / 1024:.1f} KB"


def zip_bytes(files: list[ReportFile], when: datetime) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for f in files:
            info = zipfile.ZipInfo(f.name, date_time=when.timetuple()[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, f.data)
    return buffer.getvalue()


def _cell(text: object) -> str:
    return str(text if text is not None else "").replace("|", "\\|").replace("\n", " ")


class ReportPresenter:
    def __init__(
        self,
        manager: DeviceManager,
        profile: Profile,
        logs: LogPresenter,
        *,
        environment: Environment,
        last_ota: Callable[[str], OtaRecord | None] = lambda _address: None,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._manager = manager
        self._profile = profile
        self._codec = Codec(profile)
        self._logs = logs
        self._log: BleLog = manager.log
        self._environment = environment
        self._last_ota = last_ota
        self._now = now

    # ---- REQ-RPT-001, REQ-RPT-002 ----

    def files(self, address: str | None, memo: str = "") -> list[ReportFile]:
        recording = self._manager.recorder.recording(address) if address else None
        files = [
            self._file("report.md", self.report_md(address, memo)),
            self._file("ble-log.txt", self._logs.report_text(address or COMMON)),
        ]
        if recording is not None and recording.rows:
            files.append(self._file("diagnostics.csv", csv_text(self._profile, recording)))
        return files

    @staticmethod
    def _file(name: str, text: str) -> ReportFile:
        return ReportFile(name, text.encode("utf-8"), DESCRIPTIONS[name])

    def filename(self, address: str | None) -> str:
        name = file_part(self._logs.name(address)) if address else NO_DEVICE
        return f"ble-report_{name}_{self._now():%Y-%m-%dT%H-%M-%S}.zip"

    def save(self, address: str | None, memo: str, path: Path) -> str:
        path.write_bytes(zip_bytes(self.files(address, memo), self._now()))
        self._log.info(f"不具合報告を保存: {path}", address or COMMON, ok=True)
        return f"{path.name} を保存しました"

    # ---- report.md ----

    def report_md(self, address: str | None, memo: str) -> str:
        out = [
            "# BLE 不具合報告",
            "",
            f"- 作成: {self._now().isoformat(timespec='seconds')}",
            "",
            "## 起きたこと・直前の操作",
            "",
            memo.strip() or "（未記入）",
            "",
            "## 環境",
            "",
            f"- アプリ: {self._environment.app}",
            f"- プロファイル: {self._profile.name}",
            f"- OS: {self._environment.os}",
            "",
        ]
        out += self._device_section(address)
        ota = self._last_ota(address) if address else None
        if ota is not None:
            out += self._ota_section(ota)
        return "\n".join(out)

    def _device_section(self, address: str | None) -> list[str]:
        session = self._manager.session(address) if address else None
        state = session.state if session else None
        status = status_text(state)
        out = [f"## デバイス（表示中、{status}）" if address else "## デバイス", ""]
        others = [
            f"{self._logs.name(e.address)}（{status_text(e.session.state)}）"
            for e in self._manager.entries
            if e.session is not None and e.address != address
        ]
        if others:
            out += [f"- ほかに接続中のデバイス: {'、'.join(others)}", ""]
        recording = self._manager.recorder.recording(address) if address else None
        if address is None or recording is None:
            out += ["表示中のデバイスに接続していません。", ""]
            return out
        security = security_text(state).split("暗号化: ")[-1] if state else ""
        ended = (
            f"- 切断: {recording.ended_at.isoformat(timespec='seconds')}"
            if recording.ended_at
            else None
        )
        out += [
            f"- 名前: {self._logs.name(address)}",
            f"- アドレス: {address}",
            f"- 接続状態: {status}",
            f"- 暗号化: {security or '-'}",
            f"- firmware_version: {self._latest(recording, 'firmware_version') or '-'}",
            f"- RSSI: {self._rssi(address, recording)}",
            f"- 接続開始: {recording.started_at.isoformat(timespec='seconds')}",
            *([ended] if ended else []),
            "",
        ]
        out += self._characteristics(recording)
        return out

    def _characteristics(self, recording: Recording) -> list[str]:
        out = [
            "## Characteristic（保存時点の値）",
            "",
            "| characteristic | UUID | 値 | 生の値 | 最終更新 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for c in self._profile.characteristics():
            raw = recording.latest.get(c.uuid)
            value = self._decoded(c.name, raw) if raw is not None else "-"
            out.append(self._row(c.name, c.uuid, value, raw, recording))
        declared = {c.uuid for c in self._profile.characteristics()}
        for service in recording.services:
            for d in service.characteristics:
                uuid = normalize_uuid(d.uuid)
                if uuid in declared:
                    continue
                raw = recording.latest.get(uuid)
                props = ", ".join(sorted(d.properties))
                out.append(self._row("（プロファイルに未定義）", uuid, props, raw, recording))
        out.append("")
        return out

    def _row(
        self, name: str, uuid: str, value: str, raw: bytes | None, recording: Recording
    ) -> str:
        updated = recording.updated.get(uuid)
        when = f"{updated:%H:%M:%S}" if updated else "-"
        raw_text = hex_text(raw) if raw is not None else "-"
        return f"| {_cell(name)} | {uuid} | {_cell(value)} | {raw_text} | {when} |"

    def _ota_section(self, ota: OtaRecord) -> list[str]:
        out = [
            "## 直近の OTA",
            "",
            f"- ファイル: {ota.file}（{ota.size:,} B）",
            f"- 開始: {ota.started_at.isoformat(timespec='seconds')}",
            f"- 期待するバージョン: {ota.expected or '不明'}",
            f"- OTA 前の firmware_version: {ota.before or '不明'}",
            f"- 結果: {ota.state.value}{f'。{ota.message}' if ota.message else ''}",
            "",
        ]
        for step in ota.steps:
            note = f": {step.note}" if step.note else ""
            out.append(f"- {_STEP_MARKS.get(step.state, '[--]')} {step.label}{note}")
        out.append("")
        return out

    # ---- values ----

    def _decoded(self, name: str, raw: bytes) -> str:
        try:
            return str(self._codec.decode(name, raw))
        except BleDiagError as exc:
            return str(exc)

    def _latest(self, recording: Recording, name: str) -> str | None:
        try:
            uuid = self._profile.characteristic(name).uuid
        except UnknownCharacteristicError:
            return None
        raw = recording.latest.get(uuid)
        return self._decoded(name, raw) if raw is not None else None

    def _rssi(self, address: str, recording: Recording) -> str:
        value = self._latest(recording, "rssi")
        if value is not None:
            return value
        entry = next((e for e in self._manager.entries if e.address == address), None)
        if entry is not None and entry.device.rssi is not None:
            return f"{entry.device.rssi} dBm（アドバタイズ）"
        return "-"
