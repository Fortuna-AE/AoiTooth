# アクションアイテム

　次に行うことと、まだ決めていないことの一覧（2026-12-08 時点）。実装済みの範囲は [README.md](../README.md) の「状態」、設計の根拠と既知の制約は [docs/design-decisions.md](design-decisions.md) を参照。完了した項目はこの文書から消す。

## 要求仕様への追従

　[docs/20-requirements/requirements.md](20-requirements/requirements.md) の「現行実装との差分」を、次の順で埋める。各項目を 1 ブランチ・1 区切りとする。1 を先に置くのは、後の画面がすべてセッションの状態を表示するだけになり、Quint で検査した状態遷移（[docs/20-requirements/formal/session.qnt](20-requirements/formal/session.qnt)）をテストの手本にできるためである。

| 順 | 項目 | 対応する要求 | 主な作業 |
| --- | --- | --- | --- |
| 1 | セッション状態機械 | `REQ-CON-0xx` | 1 台分の接続・自動再接続（最大 3 回）・諦め・読み取りのみ・ユーザー切断を、Qt に依存しない `application/` の状態機械として実装する。切断の検知のため `BleTransportPort` に切断コールバックを追加する。Quint モデルの 4 つの不変条件は pytest でも確認する。 |
| 2 | 複数台対応 | `REQ-CON`、`REQ-UI` | デバイスごとに transport とセッションを持つ。`Container` は `BleakTransport` を 1 個だけ持つ構成から、スキャンとセッション群を管理する構成に変える。 |
| 3 | 画面の骨組み | `REQ-UI`、`REQ-SCN` | 左にデバイス一覧（表示中のデバイスを強調）、右に Diagnostics / OTA の 2 タブを置く。Settings タブは廃止する。 |
| 4 | Characteristic 表 | `REQ-DIA-03x`、`REQ-WRT` | 行ごとの Read / Notify、値と hex の書き込み、プロファイルに無い characteristic、factory_reset の確認、Notify の ON/OFF の記憶（`QSettings`）を実装する。 |
| 5 | グラフと記録 | `REQ-DIA-01x`、`REQ-REC` | `pyqtgraph` による推移グラフ、時刻と接続からの経過の切り替え、CSV 保存、自動記録を実装する。 |
| 6 | BLE ログと不具合報告 | `REQ-LOG`、`REQ-RPT` | デバイスごとの BLE ログと、不具合報告用の zip 出力を実装する。 |
| 7 | OTA の続き | `REQ-OTA-006`〜`REQ-OTA-010`、`REQ-DIA-034`、`REQ-DIA-036` | 再起動後の自動再接続と firmware_version の確認、OTA 中の `ota_status` 購読の扱いを実装する。 |

　アドバタイズへの firmware 情報の掲載（`REQ-SCN-007`）は、Manufacturer data の形式が firmware 側と未合意のため、上記に含めず後回しにする。

## 実機確認

　実機は `XIAO-BLE-7EE1EA` である。scan・接続・discover・Read・Notify と、GUI での scan から切断までの流れは確認済み（2026-09-14 時点）。残りは暗号化必須の Write に関わる確認で、macOS の制約（[docs/design-decisions.md](design-decisions.md) の「既知の制約」）により **firmware 側の対応待ちでブロック中**である。

| 順 | 項目 | 前提 | 現状 |
| --- | --- | --- | --- |
| 1 | firmware に `security_probe` があるかの確認。プロファイルと同じ UUID（service `C6AF5B44-...`、characteristic `735BA3AC-...`）で `BLE_GATT_CHR_F_READ_ENC` 付きの characteristic を探し、無ければ firmware 側で追加する | — | **未確認** |
| 2 | Write の確認。接続直後に暗号化が確立すること、Settings の Write が成功することを macOS 実機で確認する | 1 | security probe 追加前は `ATT 0x0F Insufficient Encryption` で全て失敗した |
| 3 | OTA の転送の確認。firmware.bin を用意し、開始・転送・SUCCESS まで実機で実行する | 2 | GUI で Start OTA の押下までは確認済み。転送はユニットテスト（`FakeTransport`）のみ |

## 配布と運用

| 項目 | 内容 | 現状 |
| --- | --- | --- |
| CI の結果確認 | 2026-12-08 の `main` への push で起動した CI が、GUI（PySide6）を含む状態で緑になったかを確認する | **未確認**（`gh` CLI を使用できない環境のため） |
| 着手順 (6): Briefcase パッケージング | .dmg / .msi の生成、署名・notarize。[docs/packaging.md](packaging.md) を参照 | 未着手 |
| プロファイルの firmware 側への移管 | 機械可読 GATT プロファイルを firmware リポジトリに置き、`vX.Y.Z` ごとにリリース成果物へ添付する。できたら `resources/profiles/xiao-esp32c3.yml` の手書きをそれに置き換える（vendor する） | 未着手（このリポジトリの外の作業） |

## まだ決めていないこと

　要求仕様に関わる未決事項は、[docs/20-requirements/requirements.md](20-requirements/requirements.md) の「未決事項」に置く。ここには開発の進め方に関わるものだけを置く。

| 事項 | 現状の扱い |
| --- | --- |
| CI で GUI を起動するか | CI は GUI を一切起動しない（安全側）。ubuntu-latest で PySide6 が import・起動できるかは未検証。CI が緑にならなければ、`QT_QPA_PLATFORM=offscreen` で `MainWindow` を構築するだけの smoke を足すか検討する |
| firmware リポジトリへの記録 | firmware リポジトリの `docs/action-items.md` に、この PC ツールの構想を記録するか未定 |
| コミットメッセージ規約 | firmware と同じ `:: type(scope) 概要 ::` にするか未定。これまでは Conventional Commits 風（`feat(core) ...`）で行っている |
