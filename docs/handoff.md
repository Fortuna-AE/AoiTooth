# 引き継ぎ

新しいセッション・別の担当者がここから続けるための現状記録。設計の根拠は
[docs/design-decisions.md](design-decisions.md)、構成は
[docs/architecture.md](architecture.md) を参照。ここには「今どこまでで、次に何をするか」だけを置く。

## 現状（2026-09-11 時点）

- ブランチ `feat/pure-core` に着手順 (1)「純コア」+ (2)「BLE 層」が入っている。
  **push・`main` への統合はまだしていない。**
- ローカルで緑: `ruff check .` / `ruff format --check .` /
  `python scripts/check_architecture.py` / `pytest`（61 件）/
  `python -m ble_diag_console`（同梱プロファイルの検証スモーク）。
- 実機（`XIAO-BLE-7EE1EA`）で確認済み: 接続、`discover()` とプロファイルの突合（3 service /
  18 characteristic、過不足無し）、diagnostics 8 種・settings 6 種の Read が全て正しくデコード、
  `temperature` の Notify 購読・受信・解除。**OTA の実データ転送（`OtaSession.run`）は実機未検証**
  （ユニットテストは FakeTransport で通過済み）。現在実機に載っている稼働中ファームウェアを
  再起動させたくないため、意図的に見送った。実施する場合は firmware.bin を用意して
  `OtaSession` を実機に対して回す。
- CI（`.github/workflows/ci.yml`）は上記と同じ手順を回すが、まだ GitHub 上で実行されていない
  （push していないため）。

### 実装済み

`domain/`（プロファイルモデル・値型・UUID正規化・OTA純ロジック。`decode_status` 追加で
`build_start_command` / `build_abort_command` と対になるフレーミング一式が揃った）、
`application/ports.py`（`ProfileRepositoryPort` に加え `BleTransportPort` と
`DiscoveredDevice` / `DiscoveredService` / `DiscoveredCharacteristic`）、`application/ota.py`
（`OtaSession`: 進捗コールバック付き OTA オーケストレーション、firmware リポジトリの
`scripts/ble_ota.py` を移植）、`adapters/`（`yaml_profile_repository.py` / `codec.py` /
`bleak_transport.py` — `BleTransportPort` の bleak 実装、bleak を import する唯一のモジュール）、
`infrastructure/resources.py`、同梱プロファイル `resources/profiles/xiao-esp32c3.yml`
（firmware リポジトリの `docs/bsw/90-reference/ble-gatt-uuids.md` から手書き、3 service /
18 characteristic。実機の GATT テーブルと一致することを確認済み）、
境界チェック `scripts/check_architecture.py`。

`pyproject.toml` の依存に `bleak>=0.22` を追加（動作確認は 3.0.2）。

### 設計からの変更点（要確認事項ではなく、決定済み）

`import-linter` を境界チェックに使う予定だったが、依存の `grimp` 3.x が Rust 実装で
Python 3.14 の wheel を提供しておらず、ローカル・CI どちらにも入らなかった。代わりに
stdlib のみの `scripts/check_architecture.py`（`ast` で import を解析）に切り替えた。
違反を仕込んで検出できることも確認済み。3.14 の wheel が出たら import-linter へ寄せてよい
（[docs/architecture.md](architecture.md) に理由を記載済み）。

## 次にやること

1. **`feat/pure-core` を push する** — 実機確認済み（本セッションで承認済み、OTA 実データ転送は
   意図的に対象外）。次のセッションでまだ push 前なら先に `git log`/`git status` で状態を確認する
   こと。
2. **着手順 (3): GUI** — scan + diagnostics（read + notify）。PySide6 + `qasync`。
3. **OTA の実機フル確認**（任意・優先度低）: firmware.bin を用意して `OtaSession.run` を
   実機に対して回す（開始 → 転送 → SUCCESS の確認）。現時点では接続・discover・read・notify の
   確認のみで push を進める判断を取った。
4. **firmware 側の宿題（このリポジトリの外）**: 機械可読 GATT プロファイルを firmware
   リポジトリに追加し、`vX.Y.Z` ごとにリリース成果物へ添付する運用にする。できたら
   `resources/profiles/xiao-esp32c3.yml` の手書きをそれに置き換える（vendor する）。

## まだ決めていないこと

- firmware リポジトリの `docs/action-items.md` に、この PC ツールの構想を記録するかどうか。
- `ble-diag-console` 側で firmware と同じコミットメッセージ規約
  （`:: type(scope) 概要 ::`）を採用するかどうか。今回のコミットは Conventional Commits
  風（`feat(core) ...`）で行った。
