"""Characteristic table ViewModel: one row per characteristic, with the decoded and
raw value, where it last came from, Read / Notify controls and the write input.
Qt-independent — the GUI only renders what this produces and calls back in.
Requirement IDs refer to ``docs/20-requirements/requirements.md``.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum

from ...application.characteristics import CharacteristicSession, TableRow, TableSection
from ...application.security import PROBE_CHARACTERISTIC_NAME
from ...domain.errors import (
    AoiToothError,
    AttError,
    EncodingError,
    ValueLengthError,
    ValueRangeError,
)
from ...domain.profile import AccessRequirement, Characteristic, Property
from ...domain.value_types import BytesType, IntType, StructType, Utf8Type, ValueType
from ..codec import Codec

MAX_HEX_BYTES = 512  # REQ-WRT: the longest attribute value a Write can carry
UNDECLARED = "プロファイルに未定義"
_WRITTEN = "書き込みました"


class WriteKind(Enum):
    NONE = "none"  # not writable
    VALUE = "value"  # 値 / hex (REQ-WRT-003)
    HEX_ONLY = "hex"  # type unknown (REQ-WRT-003)
    RESET = "reset"  # 定型 / hex, with confirmation (REQ-WRT-010)


class InputKind(Enum):
    CHOICE = "choice"
    INTEGER = "integer"
    DECIMAL = "decimal"
    TEXT = "text"


@dataclass(frozen=True)
class RowViewModel:
    key: str
    title: str
    known: bool
    uuid: str
    properties: str
    type_text: str
    can_read: bool
    can_notify: bool
    write: WriteKind
    input: InputKind | None = None
    choices: tuple[str, ...] = ()
    max_bytes: int | None = None
    hex_placeholder: str = ""
    hex_note: str = ""
    value: str = "—"
    raw: str = ""
    updated: str = ""
    is_error: bool = False
    notify_on: bool = False
    changed: bool = False  # the value differs from what was shown before (REQ-DIA-014)
    message: str = ""
    message_ok: bool = True


@dataclass(frozen=True)
class SectionViewModel:
    title: str
    uuid: str
    known: bool
    rows: tuple[RowViewModel, ...]


RowCallback = Callable[[RowViewModel], None]


def parse_hex(text: str, max_bytes: int = MAX_HEX_BYTES) -> bytes:
    """REQ-WRT-005: whitespace, ``,``, ``:`` and ``0x`` are ignored."""
    digits = re.sub(r"[\s,:]", "", re.sub(r"0x", "", text, flags=re.IGNORECASE))
    if not digits:
        raise ValueError("バイト列を入力してください")
    if not re.fullmatch(r"[0-9a-fA-F]+", digits):
        raise ValueError("0–9 と A–F 以外の文字が含まれています")
    if len(digits) % 2:
        raise ValueError("桁数が奇数です。1 バイトは 2 桁で入力してください")
    if len(digits) // 2 > max_bytes:
        raise ValueError(f"{max_bytes} バイト以内で入力してください")
    return bytes.fromhex(digits)


def hex_text(data: bytes) -> str:
    return data.hex(" ").upper()


def type_text(c: Characteristic) -> str:
    parts = [_value_type_text(c.value)]
    if c.scale is not None:
        parts.append(f"scale {c.scale:g}")
    if c.enum:
        parts.append("enum")
    if c.const is not None:
        parts.append(f"const 0x{c.const:X}")
    return ", ".join(parts)


def _value_type_text(v: ValueType) -> str:
    if isinstance(v, IntType):
        return f"{'int' if v.signed else 'uint'}{v.bits}"
    if isinstance(v, Utf8Type):
        return f"utf8, max {v.max_bytes} B" if v.max_bytes else "utf8"
    if isinstance(v, BytesType):
        return f"bytes, max {v.max_len} B" if v.max_len else "bytes"
    if isinstance(v, StructType):
        fields = ", ".join(f"{_value_type_text(f.type)} {f.name}" for f in v.fields)
        return f"struct {{ {fields} }}"
    return type(v).__name__


_ENCRYPTED = "（暗号化必須）"
_DISCOVERED_NAMES = {
    "read": "Read",
    "write": "Write",
    "write-without-response": "Write without response",
    "notify": "Notify",
    "indicate": "Indicate",
}


def properties_text(row: TableRow) -> str:
    """REQ-DIA-011, in Read / Write / Notify order."""
    c = row.characteristic
    if c is None:
        order = list(_DISCOVERED_NAMES)
        known = [_DISCOVERED_NAMES[p] for p in order if p in row.discovered]
        other = sorted(p for p in row.discovered if p not in _DISCOVERED_NAMES)
        return ", ".join(known + other)
    enc_read = _ENCRYPTED if c.read_requirement == AccessRequirement.ENCRYPTION else ""
    enc_write = _ENCRYPTED if c.write_requirement == AccessRequirement.ENCRYPTION else ""
    names = [
        (Property.READ, f"Read{enc_read}"),
        (Property.WRITE, f"Write{enc_write}"),
        (Property.WRITE_NO_RESPONSE, f"Write without response{enc_write}"),
        (Property.NOTIFY, "Notify"),
        (Property.INDICATE, "Indicate"),
    ]
    return ", ".join(text for prop, text in names if prop in c.properties)


@dataclass
class _State:
    row: TableRow
    vm: RowViewModel
    updated_how: str = ""
    updated_at: datetime | None = None


class CharacteristicPresenter:
    def __init__(
        self,
        session: CharacteristicSession,
        codec: Codec,
        *,
        can_write: Callable[[], bool],
        security: Callable[[], str],
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._session = session
        self._codec = codec
        self._can_write = can_write
        self._security = security
        self._clock = clock
        self._rows: dict[str, _State] = {}
        self._on_row: RowCallback | None = None

    # ---- loading ----

    async def load(self, on_row: RowCallback) -> list[SectionViewModel]:
        """Discover, read every readable row once, then start the Notify the rows
        begin with (REQ-DIA-032). Later changes arrive through ``on_row``."""
        self._on_row = on_row
        sections = await self._session.load_table()
        self._rows = {row.key: _State(row, self._blank(row)) for s in sections for row in s.rows}
        for state in self._rows.values():
            if state.row.readable:
                await self._read_into(state, "Read")
        for state in self._rows.values():
            if self._session.initial_notify(state.row):
                await self._subscribe(state)
        return [self._section(s) for s in sections]

    async def stop(self) -> None:
        self._on_row = None
        await self._session.unsubscribe_all()
        for state in self._rows.values():
            state.vm = replace(self._refresh(state), changed=False)

    def row(self, key: str) -> RowViewModel:
        return self._rows[key].vm

    # ---- Read and Notify (REQ-DIA-030, REQ-DIA-031) ----

    async def read(self, key: str) -> RowViewModel:
        state = self._rows[key]
        await self._read_into(state, "Read")
        return state.vm

    async def set_notify(self, key: str, on: bool) -> RowViewModel:
        state = self._rows[key]
        try:
            if on:
                await self._subscribe(state)
            else:
                await self._session.unsubscribe(state.row)
        except Exception as exc:
            state.vm = replace(self._refresh(state), changed=False, **_failure(exc))
            return state.vm
        self._session.remember_notify(state.row, on)
        state.vm = replace(self._refresh(state), changed=False, message="")
        return state.vm

    # ---- writing (REQ-WRT) ----

    async def write_value(self, key: str, text: str) -> RowViewModel:
        state = self._rows[key]
        c = state.row.characteristic
        try:
            if c is None or state.vm.input is None:
                raise ValueError("値では入力できません。hex で入力してください")
            data = self._codec.encode(c.name, self._parse_value(state.vm, c, text))
        except (ValueError, AoiToothError) as exc:
            return self._reject(state, _input_error(exc, c))
        return await self._write(state, data)

    async def write_hex(self, key: str, text: str) -> RowViewModel:
        """REQ-WRT-005: sent as-is, even when the length does not fit the type."""
        state = self._rows[key]
        try:
            data = parse_hex(text)
        except ValueError as exc:
            return self._reject(state, str(exc))
        return await self._write(state, data)

    def needs_confirmation(self, key: str, text: str) -> bool:
        """REQ-WRT-011: only the value that really resets asks first."""
        c = self._rows[key].row.characteristic
        if c is None or c.const is None:
            return False
        try:
            return parse_hex(text) == self._codec.encode(c.name, None)
        except ValueError, AoiToothError:
            return False

    async def reset(self, key: str) -> RowViewModel:
        """Write the fixed value (REQ-WRT-011). Call only after the user confirmed."""
        state = self._rows[key]
        c = state.row.characteristic
        assert c is not None and c.const is not None
        done = "初期化を送信しました。デバイスが再起動します"
        return await self._write(state, self._codec.encode(c.name, None), done=done)

    # ---- internals ----

    async def _write(self, state: _State, data: bytes, done: str = _WRITTEN) -> RowViewModel:
        if not self._can_write():  # REQ-WRT-002
            return self._reject(state, "読み取りのみのため、書き込めません")
        try:
            await self._session.write(state.row, data)
        except Exception as exc:  # REQ-WRT-006: an ATT error names its code
            state.vm = replace(self._refresh(state), changed=False, **_failure(exc))
            return state.vm
        if state.row.readable:
            await self._read_into(state, "Write → Read")
        state.vm = replace(state.vm, message=done, message_ok=True)
        return state.vm

    def _reject(self, state: _State, message: str) -> RowViewModel:
        state.vm = replace(state.vm, changed=False, message=message, message_ok=False)
        return state.vm

    async def _read_into(self, state: _State, how: str) -> None:
        try:
            raw = await self._session.read(state.row)
        except Exception as exc:
            state.vm = replace(state.vm, value=str(exc), raw="", is_error=True, changed=False)
            return
        self._apply(state, raw, how)

    async def _subscribe(self, state: _State) -> None:
        def on_notify(raw: bytes) -> None:
            self._apply(state, raw, "Notify")
            if self._on_row is not None:
                self._on_row(state.vm)

        await self._session.subscribe(state.row, on_notify)
        state.vm = replace(self._refresh(state), changed=False)

    def _apply(self, state: _State, raw: bytes, how: str) -> None:
        before, had_value = state.vm, state.updated_at is not None
        value, raw_text, is_error = self._format(state.row, raw)
        state.updated_how, state.updated_at = how, self._clock()
        placeholder = state.vm.hex_placeholder
        if state.vm.write in (WriteKind.VALUE, WriteKind.HEX_ONLY):
            placeholder = hex_text(raw)  # REQ-WRT-005: the current value as an example
        state.vm = replace(
            state.vm,
            value=value,
            raw=raw_text,
            is_error=is_error,
            hex_placeholder=placeholder,
        )
        state.vm = self._refresh(state)
        changed = had_value and before.value != state.vm.value
        state.vm = replace(state.vm, changed=changed, message="")

    def _format(self, row: TableRow, raw: bytes) -> tuple[str, str, bool]:
        c = row.characteristic
        if c is None:
            return hex_text(raw), f"{len(raw)} B", False
        if c.name == PROBE_CHARACTERISTIC_NAME:  # REQ-DIA-013
            return self._security(), hex_text(raw), False
        try:
            return str(self._codec.decode(c.name, raw)), hex_text(raw), False
        except AoiToothError as exc:
            return str(exc), hex_text(raw), True

    def _refresh(self, state: _State) -> RowViewModel:
        notify_on = self._session.is_subscribed(state.row)
        updated = ""
        if state.updated_at is not None:
            updated = f"{state.updated_how} {state.updated_at:%H:%M:%S}"
        if state.row.notifiable and not notify_on:
            updated = f"{updated}（Notify 停止中）" if updated else "Notify 停止中"  # REQ-DIA-035
        return replace(state.vm, notify_on=notify_on, updated=updated)

    def _section(self, s: TableSection) -> SectionViewModel:
        title = s.name or f"{UNDECLARED}の service"
        rows = tuple(self._rows[row.key].vm for row in s.rows)
        return SectionViewModel(title, s.uuid, s.name is not None, rows)

    def _blank(self, row: TableRow) -> RowViewModel:
        c = row.characteristic
        base = RowViewModel(
            key=row.key,
            title=c.name if c else UNDECLARED,
            known=c is not None,
            uuid=row.uuid,
            properties=properties_text(row),
            type_text=type_text(c) if c else "型不明（生の値のみ）",
            can_read=row.readable,
            can_notify=row.notifiable,
            write=WriteKind.NONE,
        )
        if not row.writable:
            return base
        if c is None:
            return replace(
                base,
                write=WriteKind.HEX_ONLY,
                hex_placeholder="例: 01 00 7F 3C",
                hex_note="型が不明なため、バイト列を hex で入力します（空白区切り可）",
            )
        if c.const is not None and not c.readable:
            fixed = hex_text(self._codec.encode(c.name, None))
            return replace(
                base,
                value="—",
                raw=f"0x{c.const:X}",
                write=WriteKind.RESET,
                hex_placeholder=fixed,
                hex_note=(
                    f"{fixed}（0x{c.const:X}）のときだけ初期化されます。"
                    "それ以外の値は firmware の拒否動作の確認に使用します"
                ),
            )
        kind, choices, max_bytes = _input_of(c)
        return replace(
            base,
            write=WriteKind.VALUE if kind else WriteKind.HEX_ONLY,
            input=kind,
            choices=choices,
            max_bytes=max_bytes,
            hex_note=_hex_note(c.value),
        )

    @staticmethod
    def _parse_value(vm: RowViewModel, c: Characteristic, text: str) -> object:
        text = text.strip()
        if text == "":
            raise ValueError("値を入力してください")
        if vm.input is InputKind.CHOICE:
            if text not in vm.choices:
                raise ValueError("選択肢から選んでください")
            return text
        if vm.input is InputKind.INTEGER:
            try:
                return int(text)
            except ValueError:
                raise ValueError("整数で入力してください") from None
        if vm.input is InputKind.DECIMAL:
            try:
                return float(text)
            except ValueError:
                raise ValueError("数値で入力してください") from None
        return text


def _input_of(c: Characteristic) -> tuple[InputKind | None, tuple[str, ...], int | None]:
    """REQ-WRT-004: an input that fits the type."""
    if c.enum:
        return InputKind.CHOICE, tuple(c.enum.values()), None
    if isinstance(c.value, IntType):
        return (InputKind.DECIMAL if c.scale is not None else InputKind.INTEGER), (), None
    if isinstance(c.value, Utf8Type):
        return InputKind.TEXT, (), c.value.max_bytes
    return None, (), None


def _hex_note(v: ValueType) -> str:
    if isinstance(v, (IntType, StructType)):
        size = f"{v.size} バイト固定"
    elif isinstance(v, Utf8Type):
        size = f"1〜{v.max_bytes} バイト、UTF-8" if v.max_bytes else "可変長、UTF-8"
    elif isinstance(v, BytesType):
        size = f"1〜{v.max_len} バイト" if v.max_len else "可変長"
    else:
        size = "不明"
    return f"リトルエンディアンのバイト列（型は {size}）。型と合わない長さもそのまま送信します"


def _input_error(exc: Exception, c: Characteristic | None) -> str:
    if isinstance(exc, ValueRangeError) and c is not None:
        low, high = exc.low, exc.high
        if c.scale is not None:
            return f"{low * c.scale:g}〜{high * c.scale:g} の範囲で入力してください"
        return f"{low}〜{high} の範囲で入力してください"
    if isinstance(exc, ValueLengthError):
        return f"{exc.expected} バイト以内で入力してください（UTF-8 で {exc.actual} バイト）"
    if isinstance(exc, EncodingError):
        return "選択肢から選んでください" if c is not None and c.enum else str(exc)
    return str(exc)


def _failure(exc: Exception) -> dict[str, object]:
    message = str(exc) if isinstance(exc, AttError) else f"失敗しました: {exc}"
    return {"message": message, "message_ok": False}
