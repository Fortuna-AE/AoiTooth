# アーキテクチャ

　`ble-diag-console` は、機械可読な GATT プロファイルを入力として動作する、デバイス非依存の BLE 診断・OTA クライアントである。プロファイルが唯一の特化要素であり、同梱する XIAO ESP32 系のプロファイルはその一例にすぎない。

　構成方針はクリーンアーキテクチャに従う。ソースコードの依存は常に内側（ドメイン）へ向き、内側のリングは外側のリング（フレームワーク・I/O）を一切知らない。

## リングとディレクトリの対応

| CA リング | ディレクトリ | 中身 | 依存してよい先 |
| --- | --- | --- | --- |
| Entities | `src/ble_diag_console/domain/` | GATT プロファイルのドメインモデル、値型の純粋な encode/decode、OTA 状態機械、ドメインエラー | 標準ライブラリのみ |
| Use Cases | `src/ble_diag_console/application/` | ユースケースとポート（抽象インターフェース） | `domain/` |
| Interface Adapters | `src/ble_diag_console/adapters/` | codec、YAML プロファイルリポジトリ、bleak トランスポート、presenter（Qt 非依存の ViewModel） | `application/`, `domain/` |
| Frameworks & Drivers | `src/ble_diag_console/ui/`, `src/ble_diag_console/infrastructure/` | PySide6 + qasync、CLI、`importlib.resources`、DI 配線、composition root | 全リング（内向き） |

## ディレクトリ構成

```
ble-diag-console/
├── docs/                              # 設計・仕様文書（本ディレクトリ）
│   └── 20-requirements/               # 要求仕様と、接続セッションの Quint モデル（formal/）
├── prototype/behavior/index.html      # 振る舞い検証用の試作（単一 HTML、偽デバイスで動く）
├── pyproject.toml                     # 依存 + Briefcase 設定
├── src/ble_diag_console/
│   ├── domain/
│   │   ├── profile.py                 # Profile / Service / Characteristic / AccessRequirement
│   │   ├── value_types.py             # 「signed 16bit・0.01℃ 単位」等の純粋な encode/decode
│   │   ├── uuids.py                   # UUID の正規化（128bit / 16bit）
│   │   ├── ota.py                     # OtaState・進捗・OTA コマンドのフレーミング（純粋）
│   │   ├── session.py                 # 1 台分の接続セッションの状態機械（純粋）
│   │   └── errors.py
│   ├── application/
│   │   ├── ports.py                   # BleScannerPort / BleTransportPort / ProfileRepositoryPort（Protocol）
│   │   ├── devices.py                 # スキャンと、デバイスごとのセッションの管理（複数台）
│   │   ├── connection.py              # 接続・自動再接続・断念・切断（セッション状態機械を駆動）
│   │   ├── diagnostics.py             # read / subscribe
│   │   ├── settings.py                # write（暗号化要求のハンドリング）
│   │   ├── ota.py                     # 進捗コールバック付き OTA オーケストレーション
│   │   └── security.py                # 接続直後の security probe の Read（暗号化の確立）
│   ├── adapters/
│   │   ├── codec.py                   # プロファイルを走査して value_types を適用する
│   │   ├── yaml_profile_repository.py # YAML → domain モデル
│   │   ├── bleak_transport.py         # BleTransportPort の実装
│   │   └── presenters/               # device / screen / diagnostics / settings / ota の ViewModel（Qt 非依存）
│   ├── infrastructure/
│   │   ├── container.py               # 依存の配線（DI）
│   │   └── resources.py               # importlib.resources で同梱プロファイルを読む
│   ├── ui/
│   │   ├── gui/                       # app.py（qasync 起動）/ main_window / device_list / *_view
│   │   └── cli/main.py               # 同じユースケースを呼び出す薄い CLI（未実装）
│   ├── resources/profiles/
│   │   └── xiao-esp32c3.yml           # パッケージデータとして同梱
│   └── __main__.py                    # composition root
└── tests/{domain,application,adapters,infrastructure}/   # src をミラーする。transport / ui は手動確認
```

## 各層の責務

### domain/

　製品・デバイスに依存しない純粋な規則のみ。I/O もフレームワークも import しない。

- `profile.py`: GATT プロファイルのドメインモデル。サービス、characteristic、値の形式、アクセス要件（暗号化要否）を表す。
- `value_types.py`: 「signed 16bit・0.01℃ 単位」「unsigned 32bit・秒」「可変長文字列」といった値型ごとの `bytes ↔ 値` 変換。純粋関数。
- `uuids.py`: UUID の正規化。128bit（ハイフン有無）と 16bit（`0x` 有無）を受け付け、小文字・ハイフン区切りの正規形を返す。
- `ota.py`: OTA の状態（IDLE / IN_PROGRESS / SUCCESS / ERROR）と進捗、OTA Control の opcode（開始・中断）と OTA Status のフレーミング、チャンク分割。無線を使用せずにテストできる部分だけを持ち、転送ループ（書き込み・通知待ち）は `application/ota.py` が担う。
- `session.py`: 1 台分の接続セッションの状態機械。接続・自動再接続・断念・読み取りのみ・ユーザー切断と、OTA が自ら行う `ota_status` の購読を、遷移ごとのメソッドとして持つ。遷移は [docs/20-requirements/formal/session.qnt](20-requirements/formal/session.qnt) と 1 対 1 に対応し、Quint で検査した不変条件を `tests/domain/test_session.py` のランダムウォークでも検査する。
- `errors.py`: ドメインレベルの例外型。

### application/

　アプリケーション固有の手順。`domain/` と `ports.py` のみに依存する。ユースケースは機能単位で 6 モジュールにまとめる（1 ファイル 1 ユースケースには割らない）。

- `ports.py`: 外部 I/O の抽象。`BleScannerPort`（継続スキャンの start / stop。アドバタイズを 1 件ずつ通知先へ渡す。接続とは独立）、`BleTransportPort`（1 台分の connect / discover / read / write / subscribe。connect は切断の通知先を受け取る）、`ProfileRepositoryPort`（プロファイルの取得）を `typing.Protocol` で定義する。
- `devices.py` / `connection.py` / `diagnostics.py` / `settings.py` / `ota.py` / `security.py`: 各機能のユースケース。ポート越しに I/O を要求し、結果を presenter が扱える形で返す。
- `connection.py`: 1 台分のセッションを受け持つ。transport の切断通知を受けて自動再接続（最大 3 回、待機は 2・4・8 秒）を行い、結果を `domain/session.py` の状態機械に渡す。接続処理のうち初期値の Read と Notify の購読は、まだ行わない（2026-12-26 時点）。
- `devices.py`: `DeviceManager` がスキャン結果とデバイスごとのセッションを管理する。接続のたびに新しい transport と `ConnectionSession` を作るため、複数台を同時に接続できる。スキャナは最初の「スキャン」で起動したまま止めない。一覧に載せるデバイスは「スキャン」1 回分（3 秒）に届いたアドバタイズで決め、それ以外の時間に届いたアドバタイズは一覧にあるデバイスの RSSI と内容の更新にだけ用いる。RSSI はデバイスごとに直近 60 件を保持する。スキャンし直しても、セッションを持つデバイスは一覧に残す。
- `security.py`: 接続直後に、プロファイルの `security_probe`（暗号化必須の Read を持つ characteristic）を Read する。macOS の CoreBluetooth は暗号化必須の Read でしか auto-pair しないため、この Read で暗号化を確立してから Settings・OTA の暗号化必須 Write に進む。プロファイルに probe が無ければ何もしない（背景は [docs/design-decisions.md](design-decisions.md) の「既知の制約」）。

### adapters/

　ユースケースと外界の変換。`application/` と `domain/` に依存してよいが、`ui/` は知らない。

- `codec.py`: プロファイル定義を走査し、characteristic ごとに `domain/value_types.py` を適用してバイト列と値を相互変換する。scale・sentinel・enum ラベル・const もここで適用する。
- `yaml_profile_repository.py`: YAML ファイルを読み、検証して `domain` のプロファイルモデルを構築する。`ProfileRepositoryPort` の実装。
- `bleak_transport.py`: `BleScannerPort`（`BleakDeviceScanner`）と `BleTransportPort`（`BleakTransport`）の bleak 実装。ここだけが `bleak` を import する。
- `presenters/`: ユースケースの出力を GUI 向けに整形する ViewModel。Qt は import しない。GUI（と将来の CLI）はこれを介する。`device_presenter.py` は、デバイスごとの状態（接続中、再接続中（k/3）、再接続できませんでした）と暗号化の状態を表示の文字列に整形し、アドバタイズの内容を詳細表示用に整形する。`screen_presenter.py` は、右側に何を表示するか（何も無い、アドバタイズ、デバイスのタブ）と、デバイス一覧の表示・非表示を決める。

### infrastructure/ と ui/

　最も外側。フレームワークと配線。

- `infrastructure/container.py`: すべての依存を組み立てる。ポートに具体アダプタを結線し、ユースケースと presenter を生成する。Diagnostics・Settings・OTA の presenter は、デバイスのアドレスを受け取り、そのセッションの transport で作る。
- `infrastructure/resources.py`: `importlib.resources` 経由で同梱プロファイル（`resources/profiles/`）にアクセスする。パッケージデータとして配置しているため .dmg / .msi にそのまま含まれる。
- `ui/gui/`: PySide6 + `qasync`。ビューは presenter にバインドするだけで、ユースケースを直接呼ばない。`main_window.py` は左に `device_list.py` のデバイス一覧、右に表示中のデバイスの画面を置く。右側の画面は、未接続のデバイスでは `advertisement_view.py`、セッションを持つデバイスでは `device_view.py` である。`DeviceView` はデバイスごとに 1 つ作り、タブと入力内容を保持したまま切り替える。
- `ui/cli/main.py`: 同じユースケースを呼び出す薄い CLI。Qt を必要とせず、実機スモークを実行できる。**未実装**（2026-12-08 時点）。
- `__main__.py`: composition root。`container` を構築し、UI を起動するだけ。

## 強制する境界

　守るべき依存規則はただ 1 つ、**内側のリングは外側を import しない**である。とりわけ `domain/` と `application/` は `bleak` も `PySide6` も import してはならない。これにより純コアは実機もディスプレイも無しでテストできる。

　この規則は `scripts/check_architecture.py`（純 stdlib、`ast` で import を静的解析）が検査し、CI で実行する。XIAO firmware リポジトリの `check_architecture.sh` に相当する。違反はビルドを失敗させる。

　検査に自前のスクリプトを使用するのは、既製の `import-linter` を導入できなかったためである。`import-linter` が本来の第一候補だが、その解析コア `grimp` 3.x は Rust 実装で、Python 3.14 の wheel をまだ提供していない。そのためローカルにも CI にもインストールできなかった。3.14 の wheel が揃った時点で `import-linter` へ移行してよい。

## テスト戦略

| 層 | 方法 |
| --- | --- |
| `domain/` | ユニットテスト。純粋関数と状態機械の網羅。 |
| `application/` | フェイクのポート実装を注入してユースケースを検証する。 |
| `adapters/codec.py`, `yaml_profile_repository.py` | ユニットテスト。既知のバイト列 ↔ 値、既知の YAML ↔ モデル。 |
| `adapters/bleak_transport.py` | 実機・手動。 |
| `ui/` | 手動。 |

　`tests/` は `src/` の層構成をミラーする。
