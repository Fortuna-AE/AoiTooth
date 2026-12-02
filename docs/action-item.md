# 引き継ぎ

　新しいセッション・別の担当者がここから続けるための現状記録。設計の根拠は
[docs/design-decisions.md](design-decisions.md)、構成は
[docs/architecture.md](architecture.md) を参照。ここには「今どこまでで、次に何をするか」だけを置く。

## 現状（2026-12-02 時点）

- ブランチ `feat/pure-core` に着手順 (1)〜(5)（純コア／BLE 層／GUI: Diagnostics・Settings・
  OTA）が全て入っており、コミット `7bc7c32` まで `origin/feat/pure-core` へ push 済み。
  `main` への統合（PR）はまだ。残る着手順は (6) Briefcase パッケージングのみ。
- **未 push のコミットがある**: macOS の暗号化 Write 問題に対する、アプリ側の security probe 対応
  （下記「実装済み」の最後の項目）と、この文書を含むドキュメントの更新はコミット済みで未 push。
  `.claude/skills/document-style/`（文書規約の skill）は未コミット。
- **重大な制約（2026-09-14 に発見）**: Settings・OTA の Write（暗号化必須）が macOS で常に
  `ATT 0x0F Insufficient Encryption` で失敗する。原因は macOS の CoreBluetooth の仕様で、
  解消には firmware 側の対応が必要。アプリ側の対応は実装したが、firmware 側の対応状況は
  **未確認**。詳細は [docs/design-decisions.md](design-decisions.md) の「既知の制約」に記載。
- GUI はワイヤーフレーム `docs/30-design/gui-layout.drawio.svg` の方向性で実装済み
  （① 未接続/スキャン画面、② 接続中/Diagnostics ダッシュボード、③ Settings、④ OTA をタブで
  切り替える 1 ウィンドウ構成）。**初期版はグラフ無し、値の数値表示のみ**（`pyqtgraph` は後で追加）。
- ローカルで緑: `ruff check .` / `ruff format --check .` /
  `python scripts/check_architecture.py` / `pytest`（103 件）。
  `python -m ble_diag_console` は GUI を起動する（プロファイル検証は起動前フックとして
  実行し、失敗時は非 0 で終了してウィンドウは開かない。検証ロジック自体は
  `tests/infrastructure/test_resources.py` に pytest として置いている）。
- 同梱プロファイル `xiao-esp32c3.yml` は 4 service / 19 characteristic（diagnostics 8、
  security 1、settings 7、ota 3）。security service は security probe 対応で追加した。
- 実機（`XIAO-BLE-7EE1EA`）での確認結果（2026-09-14 時点。security probe 追加前）:
  - BLE 層: 接続、`discover()` とプロファイルの突合（当時の 3 service / 18 characteristic、
    過不足無し）、diagnostics 8 種・settings 6 種の Read が全て正しくデコード、`temperature` の
    Notify 購読・受信・解除。
  - GUI 層: `QT_QPA_PLATFORM=offscreen` で実際の `MainWindow`/`Container` を実機に対して
    駆動（scan → 接続 → Diagnostics 9 枚（8 種 + `ota_status`）のカードにライブ更新反映 →
    切断）まで一通り確認。`window.grab()` のスクリーンショットで表示も目視確認済み。
  - Settings 層: Read 側は 7 フィールド全て実機で正しくデコード（ドロップダウンのプリセレクト
    含む）。**Write 側は実機で全滅**（`Insufficient Encryption`）。原因調査の過程で
    「Write 成功後も現在値表示が更新されない」バグを発見・修正済み（`reload_field`）。
  - OTA 層: ユーザーが実機で GUI を操作し、ファイル選択 → Start OTA 押下まで到達することを
    確認済み（クラッシュ無し）。Start 押下後の実データ転送（暗号化必須の Write）は上記の
    制約が解消するまで失敗する見込みで、`OtaSession.run` の実機フル確認
    （開始 → 転送 → SUCCESS）は保留中。ユニットテストは `FakeTransport` で全パス
    （成功・キャンセル・書き込み失敗）通過済み。
  - security probe: 実機では**未確認**（firmware 側に `security_probe` が無い状態では、
    warm-up は「未確立」を表示するだけで接続処理は継続する設計）。
- CI（`.github/workflows/ci.yml`）は `main` への push と `pull_request` でのみ起動する設定で、
  `feat/pure-core` への push では起動しない。PR をまだ作っていないため、CI はこのブランチで
  一度も実行されていない見込み（`gh` CLI を使用できない環境だったため未確認）。

### 実装済み

　`domain/`（プロファイルモデル・値型・UUID 正規化・OTA 純ロジック。`decode_status` で
`build_start_command` / `build_abort_command` と対になるフレーミング一式が揃っている）、
`application/ports.py`（`ProfileRepositoryPort` に加え `BleTransportPort` と
`DiscoveredDevice` / `DiscoveredService` / `DiscoveredCharacteristic`）、`application/ota.py`
（`OtaSession`: 進捗コールバック付き OTA オーケストレーション、firmware リポジトリの
`scripts/ble_ota.py` を移植）、`adapters/`（`yaml_profile_repository.py` / `codec.py` /
`bleak_transport.py` — `BleTransportPort` の bleak 実装、bleak を import する唯一のモジュール）、
`infrastructure/resources.py`、同梱プロファイル `resources/profiles/xiao-esp32c3.yml`
（firmware リポジトリの `docs/bsw/90-reference/ble-gatt-uuids.md` から手書き）、
境界チェック `scripts/check_architecture.py`。

　`pyproject.toml` の依存に `bleak>=0.22`、`PySide6>=6.7`、`qasync>=0.27` を追加した
（動作確認は bleak 3.0.2 / PySide6 6.11.2。3.14 は `cp310-abi3` wheel で両方とも問題なくインストールできる）。

　GUI 一式: `application/device.py`（`DeviceSession`: scan/connect/disconnect/discover）、
`application/diagnostics.py`（`DiagnosticsSession`: characteristic 名で read/subscribe、
UUID 解決とバイト列の受け渡しのみ）、`adapters/presenters/`（`device_presenter.py` /
`diagnostics_presenter.py` — Qt 非依存の ViewModel。Diagnostics の対象は
「read かつ write ではない characteristic」をサービス横断で機械的に抽出しており、
プロファイル固有の名前をハードコードしていない）、`infrastructure/container.py`
（DI 配線、`BleakTransport` を 1 個だけ保持して再利用する）、`ui/gui/`（`app.py` の
qasync ブートストラップ、`main_window.py` の接続バー + タブ、`diagnostics_view.py` の
カードグリッド）。`codec.py` の `DecodedValue.__str__` に struct 型（dict）の整形を追加した
（`{'state': 0, ...}` ではなく `state=0, bytes_written=0`）。

　`__main__.py`（＝`python -m ble_diag_console` / `ble-diag-console` コマンド）は
composition root として GUI を起動する。起動前に同梱プロファイルを検証し
（`Container.profile`）、不正なら stderr にメッセージを出して非 0 で終了し、ウィンドウは
開かない（fail-fast の手動確認済み）。`ui/gui/app.py:main()` は `Container` を引数で受け取れる
ため、`python -m ble_diag_console.ui.gui.app` でも既定配線のまま直接起動できる。
CI の "Profile smoke" ステップは削除した（プロファイル検証は pytest 側でカバーし、CI は GUI を
一切起動しない）。

　Settings: `application/settings.py`（`SettingsSession`: characteristic 名で read/write、
`requires_encryption()` で暗号化要否を公開）、`adapters/presenters/settings_presenter.py`
（対象は「writable かつ（readable または const 持ち）」——device_label 等の通常設定と
factory_reset は含むが、ota_control/ota_data のような独自フレーミングの write-only
characteristic は除外）、`ui/gui/settings_view.py`（enum→ドロップダウン、
write-only const→ボタン、それ以外→テキスト欄。行ごとに独立した Apply）。
`docs/30-design/gui-layout.drawio.svg` に③ Settings のワイヤーフレームを追加した。

　OTA: `ui/gui/ota_view.py`（ファイル選択・Start/Cancel・進捗バー・経過/推定残り時間）、
`adapters/presenters/ota_presenter.py`（`OtaPresenter`: `OtaSession.run` を薄くラップし、
進捗を `OtaProgressViewModel`（%・バイト数・経過/推定残り秒）に整形。`request_cancel()` で
次のチャンク送信前のキャンセルチェックに反映）。`main_window.py` の OTA タブを実装に差し替えた。
`docs/30-design/gui-layout.drawio.svg` に④ OTA のワイヤーフレームを追加した。

　security probe: macOS で暗号化必須の Write が失敗する制約への、アプリ側の
対応である。同梱プロファイルに `security` service（UUID `C6AF5B44-A663-4757-AE27-FF093C13D26F`）
と、その配下の `security_probe` characteristic（UUID `735BA3AC-44F7-4479-B242-DD545BE89E33`、
read のみ・`read_requirement: encryption`・uint8）を追加した。この characteristic は
`application/security.py` の `SecuritySession.warm_up()` が Read する。`warm_up()` は
`main_window.py` の接続処理から、Diagnostics・Settings・OTA の bind より先に呼ばれ、結果は
`adapters/presenters/security_presenter.py` の `SecurityPresenter` を経て接続バーに
「🔒 セキュア接続: 確立」「🔓 セキュア接続: 未確立」として表示される。プロファイルに probe が
無い場合は何も表示しない。ユニットテストは `tests/application/test_security.py` と
`tests/adapters/test_security_presenter.py`。**firmware 側にこの UUID の characteristic が
実装済みかは、このリポジトリからは未確認**。

### 設計からの変更点（要確認事項ではなく、決定済み）

　境界チェックは、stdlib のみの `scripts/check_architecture.py`（`ast` で import を解析）で行う。
当初は `import-linter` を使用する予定だったが、その解析コア `grimp` 3.x が Rust 実装で
Python 3.14 の wheel を提供しておらず、ローカル・CI どちらにも導入できなかった。違反を仕込んで
検出できることは確認済み。3.14 の wheel が出たら `import-linter` へ寄せてよい
（[docs/architecture.md](architecture.md) に理由を記載済み）。

## 次に行うこと

1. **push**（要確認）— security probe のアプリ側実装とドキュメント更新のコミットが未 push。
   `git push` は毎回ユーザーの明示確認を取ってから行う運用にしている（過去に確認無しで push
   して指摘を受けた）。document-style の skill は、どのブランチでコミットするかを検討中。
2. **【要 firmware 対応・状況未確認】`security_probe` の firmware 側実装の確認** — firmware
   リポジトリに、プロファイルと同じ UUID（service `C6AF5B44-...`、characteristic
   `735BA3AC-...`）で `BLE_GATT_CHR_F_READ_ENC` 付きの characteristic が実装されているかを
   確認する。無ければ firmware 側で追加する。
3. **Settings / OTA の Write 側の実機確認**（2 の後）: 接続バーが「確立」になること、
   Settings の Write が成功することを macOS 実機で確認する。
4. **OTA の実データ転送の実機フル確認**（3 の後）: firmware.bin を用意して
   `OtaSession.run` を実機に対して実行する（開始 → 転送 → SUCCESS の確認）。
5. **`main` への PR**: PR を作ると CI が初めて起動する。GUI（PySide6）を含む状態で緑になるかを
   確認する（下記「まだ決めていないこと」の CI の項）。
6. **着手順 (6): Briefcase パッケージング** — [docs/packaging.md](packaging.md) を参照。
   .dmg / .msi 生成、署名・notarize。
7. **firmware 側の宿題（このリポジトリの外、2 とは別件）**: 機械可読 GATT プロファイルを
   firmware リポジトリに追加し、`vX.Y.Z` ごとにリリース成果物へ添付する運用にする。できたら
   `resources/profiles/xiao-esp32c3.yml` の手書きをそれに置き換える（vendor する）。

## まだ決めていないこと

- `security_probe` を Diagnostics タブにも表示するか。Diagnostics の対象は「read かつ write
  ではない characteristic」を機械的に抽出する設計のため、`security_probe` もカードとして
  表示される（Diagnostics のカードは 10 枚になる）。値そのものに意味は無いため、除外するなら
  抽出条件の変更（例: 暗号化必須の Read を除く）か、プロファイル側での明示が必要。現状は
  テスト（`tests/adapters/test_diagnostics_presenter.py`）も表示する前提で書かれている。
  ユーザー判断で当面は表示したままとする（2026-12-03）。
- CI で PySide6 の GUI コードが import・起動できるか（ubuntu-latest に足りないシステム
  ライブラリが無いか）は未検証。現状の CI は GUI を一切起動しない（安全側）。PR 作成後に
  Actions が緑にならなければ、headless smoke（`QT_QPA_PLATFORM=offscreen` で `MainWindow` を
  構築するだけ）を CI に足すかを検討する。
- firmware リポジトリの `docs/action-items.md` に、この PC ツールの構想を記録するかどうか。
- `ble-diag-console` 側で firmware と同じコミットメッセージ規約
  （`:: type(scope) 概要 ::`）を採用するかどうか。これまでのコミットは Conventional Commits
  風（`feat(core) ...`）で行っている。
