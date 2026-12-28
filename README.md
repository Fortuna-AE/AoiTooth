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
pytest                                 # GUI テスト（tests/ui/、offscreen）を含む
python -m ble_diag_console             # GUI 起動（実機に接続して使用する）
```

　Python 3.14 以上が必要。

　振る舞い検証用の試作 `prototype/behavior/index.html` は、ブラウザで開くだけで動く。実機は不要で、
偽デバイスとシミュレータの上で画面と操作手順を確認できる。

## 状態

　着手順 (1)〜(5) を実装済みで、残りは (6) Briefcase パッケージングである（2026-12-28 時点）。
実装済みの範囲は、`domain/`（プロファイルモデル・値型・UUID 正規化・OTA 規則）、`adapters/`
（YAML プロファイルリポジトリ・codec・`bleak_transport.py`・`presenters/`）、`application/`
（devices・connection・characteristics・recording・ble_log・ota・security のユースケース）、`ui/gui/`、境界検査、CI である。

　GUI は PySide6 + `qasync` による 1 ウィンドウ構成で、左端のアイコン列、上端のパンくずと
絞り込み、中央のページから成る。ページはデバイス一覧と、1 台のデバイスのページの 2 種類である。
デバイス一覧はスキャンで見つかったデバイスを「接続中」と「見つかったデバイス」に分けて並べ、行を
選ぶとそのデバイスのページへ移る。未接続のデバイスのページはアドバタイズの内容と RSSI の推移を
表示する。接続したデバイスはそれぞれタブ（Diagnostics / OTA）を持ち、一覧から選び直しても入力内容を
保持する。Diagnostics タブは Characteristic 表で、読み取りと書き込みを 1 つの表にまとめ、
service ごとに折りたためるように区切る。各行は値・生の値・最終更新を表示し、
Read と Notify の切り替え、値又は hex による書き込みを行える。表の上には直近 60 秒の推移グラフを
置き、押すと接続開始からの記録を辿れる。記録は CSV で保存でき、1 秒ごとにファイルへ書き足す
自動記録も備える。OTA タブは、ファイルとデバイスの版を並べて示し、転送から再起動後の
再接続と版の確認までを 5 工程の一覧で示す。

　ウィンドウの下部には BLE ログを置き、アプリが行った BLE の操作とデバイスの応答を、デバイスごとに
時系列で表示する。表示するレベルと時刻の表示（時刻、接続からの経過）を切り替えられ、コピーと保存も
行える。直前の操作の結果は、ページの右下のバッジに表示する。アイコン列の「不具合報告…」は、
メモ・BLE ログ全件・記録を 1 つの zip にまとめて保存する。

　接続はデバイスごとのセッションで管理し、意図しない切断では自動で再接続する（最大 3 回）。
複数台を同時に接続し、一覧で切り替えて表示できる。この GUI は要求仕様より前の部分を含み、
要求仕様とは差分がある。差分は [docs/action-item.md](docs/action-item.md) の
「要求仕様への追従」の順で埋める。

　macOS では、暗号化必須の Write（設定の characteristic・OTA）が `ATT 0x0F Insufficient Encryption` で失敗する
制約がある。対応として、接続直後に暗号化必須の `security_probe` を Read する処理をアプリ側に
実装した。firmware 側の対応状況は未確認である。詳細は
[docs/design-decisions.md](docs/design-decisions.md) の「既知の制約」を参照。

　`adapters/bleak_transport.py` は実機・手動確認のみである。`ui/` は `tests/ui/` で offscreen の
ウィンドウを操作して検証するが、CI では実行しない（[docs/architecture.md](docs/architecture.md) の
テスト戦略を参照）。実機では
`scan → connect → discover → read → notify` と、GUI の `MainWindow` による一連の流れ（scan → 接続 →
Diagnostics 反映 → 切断）を確認済みである。同梱プロファイルの検証は `pytest`
（`tests/infrastructure/test_resources.py`）に含まれる。次に行うことは
[docs/action-item.md](docs/action-item.md) にまとめている。
