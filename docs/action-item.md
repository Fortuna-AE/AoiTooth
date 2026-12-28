# アクションアイテム

　次に行うことと、まだ決めていないことの一覧（2026-12-28 時点）。実装済みの範囲は [docs/40-development/development.md](40-development/development.md) の「実装の状態」、設計の根拠と既知の制約は [docs/design-decisions.md](design-decisions.md) を参照。完了した項目はこの文書から消す。

## 要求仕様への追従

　[docs/20-requirements/requirements.md](20-requirements/requirements.md) の「現行実装との差分」は、着手順に沿って 1 項目 1 ブランチで埋めた。セッション状態機械（`domain/session.py`、`application/connection.py`）は `v0.2.0` で、複数台対応（`application/devices.py`）は `v0.3.0` で、画面の骨組み（デバイス一覧と継続スキャン、デバイスごとのタブ）は `v0.4.0` で、Characteristic 表（Settings タブの統合、Notify の ON/OFF の記憶）は `v0.5.0` で、グラフと記録（推移グラフ、CSV、自動記録）は `v0.6.0` で、BLE ログと不具合報告は `v0.7.0` で、OTA の続き（再起動後の再接続と firmware_version の確認、OTA 中の `ota_status` 購読の扱い）は `v0.8.0` で実装済みである。

　残る差分は、アドバタイズへの firmware 情報の掲載（`REQ-SCN-007`）だけである。Manufacturer data の形式が firmware 側と未合意のため、後回しにする。

## 実機確認

　実機は `XIAO-BLE-7EE1EA` である。scan・接続・discover・Read・Notify と、GUI での scan から切断までの流れは確認済み（2026-09-14 時点）。残りは暗号化必須の Write に関わる確認で、macOS の制約（[docs/design-decisions.md](design-decisions.md) の「既知の制約」）により **firmware 側の対応待ちでブロック中**である。

| 順 | 項目 | 前提 | 現状 |
| --- | --- | --- | --- |
| 1 | firmware に `security_probe` があるかの確認。プロファイルと同じ UUID（service `C6AF5B44-...`、characteristic `735BA3AC-...`）で `BLE_GATT_CHR_F_READ_ENC` 付きの characteristic を探し、無ければ firmware 側で追加する | — | **未確認** |
| 2 | Write の確認。接続直後に暗号化が確立すること、Characteristic 表から設定の Write が成功することを macOS 実機で確認する | 1 | security probe 追加前は `ATT 0x0F Insufficient Encryption` で全て失敗した |
| 3 | OTA の転送の確認。firmware.bin を用意し、開始・転送・SUCCESS まで実機で実行する | 2 | GUI で Start OTA の押下までは確認済み。転送はユニットテスト（`FakeTransport`）のみ |

## 配布と運用

| 項目 | 内容 | 現状 |
| --- | --- | --- |
| CI の結果確認 | `main` への push で起動する CI が緑になるかを確認する | `v0.9.0` までは緑。`tests/ui/` を加えた `v0.9.1` 以降は、テストを集める段階で失敗していた（`v0.10.2` で確認、2026-12-28）。`--ignore=tests/ui` で直し、CI を `develop` への push でも動くようにした。`develop` への push で緑になった（2026-12-28）。`main` は次のリリースで緑になる見込み |
| GitHub のリポジトリ名の変更 | アプリ名を AoiTooth に改めた（[docs/design-decisions.md](design-decisions.md) の「位置づけ」）。GitHub のリポジトリ `Fortuna-AE/ble-diag-console` の名前も合わせて変える。GitHub は旧 URL から新しい URL へ転送する | 未実施（GitHub 側の操作） |
| 着手順 (6): Briefcase パッケージング | 署名の無い .dmg / .msi をタグの push で作り、GitHub Releases に公開する。[docs/packaging.md](packaging.md) を参照 | `v0.10.1` で、署名の無い .dmg / .msi を添付した Release を公開した（`v0.10.0` は Windows の処理の失敗で公開できなかった）。Windows では、スマート アプリ コントロールをオフにして起動できた。macOS で「このまま開く」から開けるかは**未確認**（2026-12-28 時点） |
| 配布物の署名 | macOS の Developer ID 署名と notarize、Windows の Authenticode 署名（Azure Trusted Signing など）。Windows のスマート アプリ コントロールは署名の無いアプリを例外なく止める | 未着手（当面は署名なしで配る） |
| プロファイルの firmware 側への移管 | 機械可読 GATT プロファイルを firmware リポジトリに置き、`vX.Y.Z` ごとにリリース成果物へ添付する。できたら `resources/profiles/xiao-esp32c3.yml` の手書きをそれに置き換える（vendor する） | 未着手（このリポジトリの外の作業） |

## まだ決めていないこと

　要求仕様に関わる未決事項は、[docs/20-requirements/requirements.md](20-requirements/requirements.md) の「未決事項」に置く。ここには開発の進め方に関わるものだけを置く。

| 事項 | 現状の扱い |
| --- | --- |
| CI で GUI を起動するか | CI は GUI を起動しない（安全側）。`tests/ui/` の GUI テストには `gui` の印を付け、CI は `pytest -m "not gui" --ignore=tests/ui` で除く（2026-12-28）。ubuntu-latest には QtWidgets が必要とする `libEGL.so.1` が無く、`tests/ui/` を集めるだけで失敗した。GUI テストも CI で実行するなら、`libegl1` などを入れて offscreen で起動できるかを確かめる |
| firmware リポジトリへの記録 | firmware リポジトリの `docs/action-items.md` に、この PC ツールの構想を記録するか未定 |
| コミットメッセージ規約 | firmware と同じ `:: type(scope) 概要 ::` にするか未定。これまでは Conventional Commits 風（`feat(core) ...`）で行っている |
