# ble-diag-console

　プロファイル駆動の BLE 診断・OTA コンソール。機械可読な GATT プロファイル 1 ファイルを入力に、
スキャン / 接続 / ペアリング / 診断 / 設定書き込み / BLE-OTA を行う。XIAO ESP32 系 firmware
向けのプロファイルを同梱する。

設計は `docs/` を参照:

- [docs/architecture.md](docs/architecture.md) — クリーンアーキテクチャの層構成と依存規則
- [docs/design-decisions.md](docs/design-decisions.md) — スタック選定の根拠と既知の制約
- [docs/gatt-profile-format.md](docs/gatt-profile-format.md) — 同梱プロファイルの YAML スキーマ
- [docs/packaging.md](docs/packaging.md) — 配布（Briefcase）
- [docs/20-requirements/requirements.md](docs/20-requirements/requirements.md) — 要求仕様
  （振る舞い検証用の試作で決めた画面・機能・操作手順）
- [docs/20-requirements/formal/session.qnt](docs/20-requirements/formal/session.qnt) — 接続セッションの
  Quint モデル（検査方法は要求仕様の「形式検証」）
- [docs/action-item.md](docs/action-item.md) — アクションアイテム（次に行うことと未決事項）

## 開発

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"

ruff check .
ruff format --check .
python scripts/check_architecture.py   # アーキテクチャ境界の検査
pytest
python -m ble_diag_console             # GUI 起動（実機に接続して使用する）
```

　Python 3.14 以上が必要。

　振る舞い検証用の試作 `prototype/behavior/index.html` は、ブラウザで開くだけで動く。実機は不要で、
偽デバイスとシミュレータの上で画面と操作手順を確認できる。

## 状態

　着手順 (1)〜(5) を実装済みで、残りは (6) Briefcase パッケージングである（2026-12-27 時点）。
実装済みの範囲は、`domain/`（プロファイルモデル・値型・UUID 正規化・OTA 規則）、`adapters/`
（YAML プロファイルリポジトリ・codec・`bleak_transport.py`・`presenters/`）、`application/`
（devices・connection・diagnostics・settings・ota・security のユースケース）、`ui/gui/`、境界検査、CI である。

　GUI は PySide6 + `qasync` による 1 ウィンドウ構成で、左にデバイス一覧、右に表示中のデバイスの
画面を置く。デバイス一覧はスキャンで見つかったデバイスを並べ、未接続のデバイスを選ぶと
アドバタイズの内容と RSSI の推移を表示する。接続したデバイスはそれぞれタブ（Diagnostics /
Settings / OTA）を持ち、一覧で選び直しても入力内容を保持する。Diagnostics タブは read-only な
characteristic をサービス横断でカード表示し、値を Notify でライブ更新する。グラフ表示は無く、
数値表示のみである。Settings タブは characteristic ごとに値を書き込み、OTA タブはファイル選択・
進捗表示・キャンセルを備える。

　接続はデバイスごとのセッションで管理し、意図しない切断では自動で再接続する（最大 3 回）。
複数台を同時に接続し、一覧で切り替えて表示できる。この GUI は要求仕様より前の部分を含み、
要求仕様とは差分がある。差分は [docs/action-item.md](docs/action-item.md) の
「要求仕様への追従」の順で埋める。

　macOS では、暗号化必須の Write（Settings・OTA）が `ATT 0x0F Insufficient Encryption` で失敗する
制約がある。対応として、接続直後に暗号化必須の `security_probe` を Read する処理をアプリ側に
実装した。firmware 側の対応状況は未確認である。詳細は
[docs/design-decisions.md](docs/design-decisions.md) の「既知の制約」を参照。

　`adapters/bleak_transport.py` と `ui/` は実機・手動確認のみで、CI には含まれない
（[docs/architecture.md](docs/architecture.md) のテスト戦略を参照）。実機では
`scan → connect → discover → read → notify` と、GUI の `MainWindow` による一連の流れ（scan → 接続 →
Diagnostics 反映 → 切断）を確認済みである。同梱プロファイルの検証は `pytest`
（`tests/infrastructure/test_resources.py`）に含まれる。次に行うことは
[docs/action-item.md](docs/action-item.md) にまとめている。
