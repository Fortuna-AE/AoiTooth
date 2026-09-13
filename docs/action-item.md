# 引き継ぎ

新しいセッション・別の担当者がここから続けるための現状記録。設計の根拠は
[docs/design-decisions.md](design-decisions.md)、構成は
[docs/architecture.md](architecture.md) を参照。ここには「今どこまでで、次に何をするか」だけを置く。

## 現状（2026-09-14 時点）

- ブランチ `feat/pure-core` に着手順 (1)〜(5)（純コア／BLE 層／GUI: Diagnostics・Settings・
  OTA）が全て入っている。**(3)以降はまだ push していない**（(1)+(2) は
  `origin/feat/pure-core` へ push 済み、CI 結果は次の人が GitHub で確認すること。
  `main` への統合＝PRはまだ）。残るのは着手順(6) Briefcase パッケージングのみ。
- **重大な発見（2026-09-14）**: Settings の Write（暗号化必須）が macOS で常に
  `ATT 0x0F Insufficient Encryption` で失敗する。実機で確認済み・ボンド情報を消しても
  再現・アプリ側リトライでも回避不可。原因は macOS 固有の CoreBluetooth の制約（後述）で、
  firmware 側の対応が必要。ユーザー判断で**一旦保留**、`ble-diag-console` 側を先に進める。
  詳細と対応方針は [docs/design-decisions.md](design-decisions.md) の「既知の制約」に記載。
- GUI のワイヤーフレーム `docs/30-design/gui-layout.drawio.svg` の方向性で実装済み
  （① 未接続/スキャン画面、② 接続中/Diagnostics ダッシュボード、タブで Settings/OTA を切り替える
  1 ウィンドウ構成）。**初期版はグラフ無し、値の数値表示のみ**（`pyqtgraph` は後で追加）。
- ローカルで緑: `ruff check .` / `ruff format --check .` /
  `python scripts/check_architecture.py` / `pytest`（96 件）。
  `python -m ble_diag_console` は GUI を起動する（プロファイル検証は起動前フックとして
  実行し、失敗時は非0で終了してウィンドウは開かない。検証ロジック自体は
  `tests/infrastructure/test_resources.py` に pytest として移した）。
- 実機（`XIAO-BLE-7EE1EA`）で確認済み:
  - BLE 層: 接続、`discover()` とプロファイルの突合（3 service / 18 characteristic、過不足無し）、
    diagnostics 8 種・settings 6 種の Read が全て正しくデコード、`temperature` の Notify
    購読・受信・解除。
  - GUI 層: `QT_QPA_PLATFORM=offscreen` で実際の `MainWindow`/`Container` を実機に対して
    駆動（scan → 接続 → Diagnostics 9 枚（8 種 + `ota_status`）のカードにライブ更新反映 →
    切断）まで一通り確認。`window.grab()` のスクリーンショットで表示も目視確認済み。
  - Settings 層: Read 側は 7 フィールド全て実機で正しくデコード（ドロップダウンのプリセレクト
    含む）。**Write 側は実機で全滅**（`Insufficient Encryption`）。原因調査の過程で
    「Write成功後も現在値表示が更新されない」バグを発見・修正済み（`reload_field`）。
  - OTA 層: ユーザーが実機で GUI を操作し、ファイル選択 → Start OTA 押下まで到達することを
    確認済み（クラッシュ無し）。Start 押下後の実データ転送（暗号化必須の Write）は下記の
    ペアリング問題が解消するまで失敗する見込みで、`OtaSession.run` 自体の実機フル確認
    （開始 → 転送 → SUCCESS）は保留中。ユニットテストは FakeTransport で全パス
    （成功・キャンセル・書き込み失敗）通過済み。
- CI（`.github/workflows/ci.yml`）は (1)+(2) の push 後に GitHub Actions 上で走っているはずだが、
  `gh` CLI が使えない環境だったため実行結果は未確認（次に見る人は GitHub 上で確認すること）。
  GUI 分（PySide6）はまだ push しておらず、CI 側で headless 実行できるかも未検証。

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

`pyproject.toml` の依存に `bleak>=0.22`、`PySide6>=6.7`、`qasync>=0.27` を追加
（動作確認は bleak 3.0.2 / PySide6 6.11.2。3.14 は `cp310-abi3` wheel で両方問題なく入る）。

GUI 一式: `application/device.py`（`DeviceSession`: scan/connect/disconnect/discover）、
`application/diagnostics.py`（`DiagnosticsSession`: characteristic 名で read/subscribe、
UUID 解決とバイト列の受け渡しのみ）、`adapters/presenters/`（`device_presenter.py` /
`diagnostics_presenter.py` — Qt 非依存の ViewModel。Diagnostics の対象は
「read かつ write ではない characteristic」をサービス横断で機械的に抽出しており、
プロファイル固有の名前をハードコードしていない）、`infrastructure/container.py`
（DI 配線、`BleakTransport` を 1 個だけ保持して使い回す）、`ui/gui/`（`app.py` の
qasync ブートストラップ、`main_window.py` の接続バー+タブ、`diagnostics_view.py` の
カードグリッド）。`codec.py` の `DecodedValue.__str__` に struct 型（dict）の整形を追加
（`{'state': 0, ...}` ではなく `state=0, bytes_written=0`）。

`__main__.py`（＝`python -m ble_diag_console` / `ble-diag-console` コマンド）を
composition root として書き換え、GUI を起動するようにした。起動前に同梱プロファイルを
検証し（`Container.profile`）、不正なら stderr にメッセージを出して非0で終了、ウィンドウは
開かない（fail-fast の手動確認済み）。`ui/gui/app.py:main()` は `Container` を引数で受け取れる
ようにし、`python -m ble_diag_console.ui.gui.app` でも既定配線のまま直接起動できる。
CI の "Profile smoke" ステップは削除（プロファイル検証は pytest 側でカバー、CI は GUI を
一切起動しない）。

`application/settings.py`（`SettingsSession`: characteristic 名で read/write、
`requires_encryption()` で暗号化要否を公開）、`adapters/presenters/settings_presenter.py`
（対象は「writable かつ（readable または const 持ち）」——device_label 等の通常設定と
factory_reset は含むが、ota_control/ota_data のような独自フレーミングの write-only
characteristic は除外）、`ui/gui/settings_view.py`（enum→ドロップダウン、
write-only const→ボタン、それ以外→テキスト欄。行ごとに独立した Apply）。
`docs/30-design/gui-layout.drawio.svg` に③ Settings のワイヤーフレームを追加。

`ui/gui/ota_view.py`（ファイル選択・Start/Cancel・進捗バー・経過/推定残り時間）、
`adapters/presenters/ota_presenter.py`（`OtaPresenter`: `OtaSession.run` を薄くラップし、
進捗を `OtaProgressViewModel`（%・バイト数・経過/推定残り秒）に整形。`request_cancel()` で
次のチャンク送信前のキャンセルチェックに反映）。`main_window.py` の OTA タブを実装に差し替え
（プレースホルダーだった `_placeholder_tab` は用途が無くなったので削除）。
`docs/30-design/gui-layout.drawio.svg` に④ OTA のワイヤーフレームを追加。

### 設計からの変更点（要確認事項ではなく、決定済み）

`import-linter` を境界チェックに使う予定だったが、依存の `grimp` 3.x が Rust 実装で
Python 3.14 の wheel を提供しておらず、ローカル・CI どちらにも入らなかった。代わりに
stdlib のみの `scripts/check_architecture.py`（`ast` で import を解析）に切り替えた。
違反を仕込んで検出できることも確認済み。3.14 の wheel が出たら import-linter へ寄せてよい
（[docs/architecture.md](architecture.md) に理由を記載済み）。

## 次にやること

1. **push する**（未承認・要確認）— 着手順(3)(4)(5)分をコミット済みだが、`git push` は毎回
   ユーザーの明示確認を取ってから行う運用にしている（過去に確認無しで push して指摘を受けた）。
   次にやるときはまずユーザーに確認すること。
2. **【ブロック中・要 firmware 対応】暗号化必須 characteristic への Write が macOS で失敗する
   問題** — `docs/design-decisions.md` の「既知の制約」に詳細記載。firmware 側で
   `BLE_GATT_CHR_F_READ_ENC` 付きの「セキュリティ probe」characteristic を新設し、接続直後に
   一度 Read してから暗号化必須の操作を行う設計にする必要がある。ユーザー判断で一旦保留中
   （2026-09-14）。firmware リポジトリ側のセッションで対応することになったら、こちらの
   Settings/OTA の実機確認（Write 側）を再開する。
3. **OTA の実データ転送の実機フル確認**（2 が解消してから）: firmware.bin を用意して
   `OtaSession.run` を実機に対して回す（開始 → 転送 → SUCCESS の確認）。
4. **着手順 (6): Briefcase パッケージング** — [docs/packaging.md](packaging.md) を参照。
   .dmg / .msi 生成、署名・notarize。GUI 一式（着手順(3)〜(5)）が揃ったので着手可能。
5. **firmware 側の宿題（このリポジトリの外、2 とは別件）**: 機械可読 GATT プロファイルを
   firmware リポジトリに追加し、`vX.Y.Z` ごとにリリース成果物へ添付する運用にする。できたら
   `resources/profiles/xiao-esp32c3.yml` の手書きをそれに置き換える（vendor する）。

## まだ決めていないこと

- CI で PySide6 の GUI コードが import・起動できるか（ubuntu-latest に足りないシステム
  ライブラリが無いか）は未検証。CI の "Profile smoke" ステップは削除し、プロファイル検証は
  `tests/infrastructure/test_resources.py` に pytest として移した（CI は今 GUI を一切
  起動しようとしない＝現状は安全側）。GUI 分を push した後、Actions が緑になるか見ること。
  緑にならなければ headless smoke（`QT_QPA_PLATFORM=offscreen` で `MainWindow` を構築するだけ）
  を CI に足すかを検討する。
- firmware リポジトリの `docs/action-items.md` に、この PC ツールの構想を記録するかどうか。
- `ble-diag-console` 側で firmware と同じコミットメッセージ規約
  （`:: type(scope) 概要 ::`）を採用するかどうか。今回のコミットは Conventional Commits
  風（`feat(core) ...`）で行った。
