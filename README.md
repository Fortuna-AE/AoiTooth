# ble-diag-console

プロファイル駆動の BLE 診断・OTA コンソール。機械可読な GATT プロファイル 1 ファイルを入力に、
スキャン / 接続 / ペアリング / 診断 / 設定書き込み / BLE-OTA を行う。XIAO ESP32 系ファームウェア
向けのプロファイルを同梱する。

設計は `docs/` を参照:

- [docs/architecture.md](docs/architecture.md) — クリーンアーキテクチャの層構成と依存規則
- [docs/design-decisions.md](docs/design-decisions.md) — スタック選定の根拠と既知の制約
- [docs/gatt-profile-format.md](docs/gatt-profile-format.md) — 同梱プロファイルの YAML スキーマ
- [docs/packaging.md](docs/packaging.md) — 配布（Briefcase）

## 開発

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"

ruff check .
ruff format --check .
python scripts/check_architecture.py   # アーキテクチャ境界の検査
pytest
python -m ble_diag_console             # GUI 起動（実機接続して使う）
```

Python 3.14 以上が必要。

## 状態

着手順 (1)「純コア」+ (2)「BLE 層」+ (3)「GUI: scan + diagnostics」まで実装済み:
`domain/`（プロファイルモデル・値型・OTA 規則）、`adapters/`（YAML プロファイルリポジトリ・
codec・`bleak_transport.py`・`presenters/`）、`application/`（device・diagnostics・ota の
ユースケース）、`ui/gui/`（PySide6 + `qasync`。接続バー + タブ切り替えの 1 ウィンドウ、
Diagnostics タブは read-only な characteristic をサービス横断でカード表示、値は Notify で
ライブ更新。グラフ表示は無し、数値表示のみ）、境界検査、CI。Settings / OTA タブはまだ
プレースホルダー。

`adapters/bleak_transport.py` と `ui/` は実機・手動確認のみで CI には含まれない
（`docs/architecture.md` のテスト戦略を参照）。実機で `scan → connect → discover → read →
notify` に加え、GUI の `MainWindow` を実機に対して駆動する一連の流れ（scan → 接続 →
ダッシュボード反映 → 切断）も確認済み。同梱プロファイルの検証は `pytest`
（`tests/infrastructure/test_resources.py`）に含まれる。
