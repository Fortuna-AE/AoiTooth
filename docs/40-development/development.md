# 開発の手引き

　この文書は、AoiTooth を開発する人に向けて、開発環境の作り方、検査とテストの実行方法、実装の状態、設計文書の所在をまとめる。アプリの使い方は [docs/70-operation/user-guide.md](../70-operation/user-guide.md) に、利用者向けの概要は [README.md](../../README.md) に記す。

## 開発環境

　Python 3.14 以上が必要である。開発用の依存（`pytest`、`ruff`）を含めてインストールする。

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

　Python パッケージは `src/aoitooth/` に置き、`python -m aoitooth` で GUI を起動する。GUI は実機の BLE デバイスに接続して使用する。

## 検査とテスト

　変更を統合する前に、次の 4 つを実行する。CI（`.github/workflows/ci.yml`）も、`main` と `develop` への push のたびに同じ検査を実行する。

```sh
ruff check .
ruff format --check .
python scripts/check_architecture.py   # アーキテクチャ境界の検査
pytest                                 # GUI テスト（tests/ui/、offscreen）を含む
```

　`pytest` は 286 件のテストを実行する（2026-12-28 時点）。このうち `tests/ui/` の 31 件は `gui` の印を持ち、offscreen の Qt でウィンドウを組み立てて操作する。CI は GUI を起動しないため、`pytest -m "not gui" --ignore=tests/ui` で残りの 255 件だけを実行する。テストの方針は [docs/architecture.md](../architecture.md) の「テスト戦略」に記す。

　配布物（`.dmg`・`.msi`）の作り方と公開の手順は [docs/packaging.md](../packaging.md) に記す。

　アプリのアイコンを変えるときは、原画 `src/aoitooth/resources/icon/aoitooth.svg` を直してから `python scripts/make_icons.py` を実行し、`icons/` の `.icns`・`.ico`・PNG を作り直す。`.icns` は `iconutil` を使用するため、macOS で実行する。

## 試作

　画面と操作手順は、HTML の試作で決めてから Qt に移している。試作はブラウザで開くだけで動き、実機は不要である。

| 試作 | 内容 |
| --- | --- |
| `prototype/behavior/index.html` | 振る舞いの検証。偽デバイスとシミュレータの上で画面と操作手順を確認できる |
| `prototype/layout/index.html` | 画面の構成（アイコン列、パンくずの欄、ページ） |
| `prototype/icon/index.html` | アプリのアイコンの 4 案 |

## 実装の状態

　着手順 (1)〜(5) を実装済みである。(6) のパッケージングは、署名の無い配布物を作るところまで実装し、署名は残っている（2026-12-28 時点）。着手順の定義は [docs/design-decisions.md](../design-decisions.md) の「開発の進め方」に記す。

　実装済みの範囲は、`domain/`（プロファイルモデル・値型・UUID 正規化・OTA 規則・セッション状態機械）、`application/`（devices・connection・characteristics・recording・ble_log・ota・security のユースケース）、`adapters/`（YAML プロファイルリポジトリ・codec・`bleak_transport.py`・`presenters/`）、`infrastructure/`、`ui/gui/`、境界検査、CI である。要求仕様との差分で残るのは、アドバタイズへの firmware 情報の掲載（`REQ-SCN-007`）だけである。

　実機での確認の範囲は限られる。`XIAO-BLE-7EE1EA` を相手に、scan・接続・discover・Read・Notify と、GUI での scan から切断までの流れを確認済みである（2026-09-14 時点）。暗号化が必要な Write と OTA の転送は、実機では未確認である。`adapters/bleak_transport.py` は自動テストを持たず、実機での手動確認だけで検証する。

　次に行うことと未決事項は [docs/action-item.md](../action-item.md) に、今後の方針と 1.0.0 までの道筋は [docs/10-planning/roadmap.md](../10-planning/roadmap.md) にまとめる。

## 設計文書

| 文書 | 内容 |
| --- | --- |
| [docs/architecture.md](../architecture.md) | クリーンアーキテクチャの層構成、依存規則、テスト戦略 |
| [docs/design-decisions.md](../design-decisions.md) | 確定した判断と根拠、却下した案、既知の制約、着手順 |
| [docs/gatt-profile-format.md](../gatt-profile-format.md) | 同梱プロファイルの YAML スキーマと検証規則 |
| [docs/packaging.md](../packaging.md) | 配布（Briefcase）の方針と未決事項 |
| [docs/20-requirements/requirements.md](../20-requirements/requirements.md) | 要求仕様（振る舞い検証用の試作で決めた画面・機能・操作手順） |
| [docs/20-requirements/formal/session.qnt](../20-requirements/formal/session.qnt) | 接続セッションの Quint モデル（検査方法は要求仕様の「形式検証」） |
| [docs/30-design/gui-layout.drawio.svg](../30-design/gui-layout.drawio.svg) | 画面の配置図 |
| [docs/60-release/release-notes.md](../60-release/release-notes.md) | 版ごとの変更（利用者向け） |
| [docs/10-planning/roadmap.md](../10-planning/roadmap.md) | 今後の方針と 1.0.0 までの道筋 |
| [docs/action-item.md](../action-item.md) | 次に行うことと未決事項 |
