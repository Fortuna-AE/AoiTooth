# アーキテクチャ

　AoiTooth は、機械可読な GATT プロファイルを入力として動作する、デバイス非依存の BLE 診断・OTA クライアントである。プロファイルが唯一の特化要素であり、同梱する XIAO ESP32 系のプロファイルはその一例にすぎない。

　構成方針はクリーンアーキテクチャに従う。ソースコードの依存は常に内側（ドメイン）へ向き、内側のリングは外側のリング（フレームワーク・I/O）を一切知らない。

## リングとディレクトリの対応

| CA リング | ディレクトリ | 中身 | 依存してよい先 |
| --- | --- | --- | --- |
| Entities | `src/aoitooth/domain/` | GATT プロファイルのドメインモデル、値型の純粋な encode/decode、OTA 状態機械、ドメインエラー | 標準ライブラリのみ |
| Use Cases | `src/aoitooth/application/` | ユースケースとポート（抽象インターフェース） | `domain/` |
| Interface Adapters | `src/aoitooth/adapters/` | codec、YAML プロファイルリポジトリ、bleak トランスポート、presenter（Qt 非依存の ViewModel） | `application/`, `domain/` |
| Frameworks & Drivers | `src/aoitooth/ui/`, `src/aoitooth/infrastructure/` | PySide6 + qasync、CLI、`importlib.resources`、DI 配線、composition root | 全リング（内向き） |

## ディレクトリ構成

```
AoiTooth/
├── docs/                              # 設計・仕様文書（本ディレクトリ）
│   └── 20-requirements/               # 要求仕様と、接続セッションの Quint モデル（formal/）
├── icons/                             # 配布物のアイコン（.icns / .ico / PNG）。scripts/make_icons.py で作る
├── prototype/behavior/index.html      # 振る舞い検証用の試作（単一 HTML、偽デバイスで動く）
├── prototype/{layout,icon}/index.html # 画面の構成とアイコンの試作
├── pyproject.toml                     # 依存 + Briefcase 設定
├── src/aoitooth/
│   ├── domain/
│   │   ├── profile.py                 # Profile / Service / Characteristic / AccessRequirement
│   │   ├── value_types.py             # 「signed 16bit・0.01℃ 単位」等の純粋な encode/decode
│   │   ├── uuids.py                   # UUID の正規化（128bit / 16bit）
│   │   ├── ota.py                     # OtaState・進捗・OTA コマンドのフレーミング（純粋）
│   │   ├── session.py                 # 1 台分の接続セッションの状態機械（純粋）
│   │   └── errors.py
│   ├── application/
│   │   ├── ports.py                   # BleScannerPort / BleTransportPort / ProfileRepositoryPort / NotifyPreferencesPort（Protocol）
│   │   ├── devices.py                 # スキャンと、デバイスごとのセッションの管理（複数台）
│   │   ├── connection.py              # 接続・自動再接続・断念・切断（セッション状態機械を駆動）
│   │   ├── characteristics.py         # Characteristic 表の構成と、行ごとの Read / Write / Notify
│   │   ├── recording.py               # デバイスごとの記録（1 秒 1 行）
│   │   ├── ble_log.py                 # BLE ログ（デバイスごと・スキャン共通）と GATT 操作のログ出力
│   │   ├── ota.py                     # OTA の転送と、再起動後の版の確認までの手順
│   │   ├── notify_hub.py              # Notify の購読を characteristic ごとに 1 つに共有する
│   │   └── security.py                # 接続直後の security probe の Read（暗号化の確立）
│   ├── adapters/
│   │   ├── codec.py                   # プロファイルを走査して value_types を適用する
│   │   ├── yaml_profile_repository.py # YAML → domain モデル
│   │   ├── bleak_transport.py         # BleTransportPort の実装
│   │   ├── recording_csv.py           # 記録の CSV と自動記録のファイル
│   │   └── presenters/               # device / screen / characteristic / recording / log / report / ota の ViewModel（Qt 非依存）
│   ├── infrastructure/
│   │   ├── container.py               # 依存の配線（DI）
│   │   ├── notify_preferences.py      # Notify の ON/OFF の記憶（QSettings）
│   │   ├── display_preferences.py     # 時刻表示と BLE ログのレベルの記憶（QSettings）
│   │   ├── legacy_settings.py         # 改名前（ble-diag-console）の設定の引き継ぎ
│   │   ├── motion.py                  # OS の「動きを減らす」設定の読み取り
│   │   └── resources.py               # importlib.resources で同梱プロファイルを読む
│   ├── ui/
│   │   ├── gui/                       # app.py（qasync 起動）/ main_window / shell / device_list / characteristic_table / charts / log_pane / report_dialog / theme / icon / *_view
│   │   └── cli/main.py               # 同じユースケースを呼び出す薄い CLI（未実装）
│   ├── resources/profiles/
│   │   └── xiao-esp32c3.yml           # パッケージデータとして同梱
│   ├── resources/icon/aoitooth.svg    # アプリのアイコンの原画（パッケージデータ）
│   └── __main__.py                    # composition root
└── tests/{domain,application,adapters,infrastructure}/   # src をミラーする。transport / ui は手動確認
```

## 各層の責務

### domain/

　製品・デバイスに依存しない純粋な規則のみ。I/O もフレームワークも import しない。

- `profile.py`: GATT プロファイルのドメインモデル。サービス、characteristic、値の形式、アクセス要件（暗号化要否）を表す。
- `value_types.py`: 「signed 16bit・0.01℃ 単位」「unsigned 32bit・秒」「可変長文字列」といった値型ごとの `bytes ↔ 値` 変換。純粋関数。
- `uuids.py`: UUID の正規化。128bit（ハイフン有無）と 16bit（`0x` 有無）を受け付け、小文字・ハイフン区切りの正規形を返す。
- `ota.py`: OTA の状態（IDLE / IN_PROGRESS / SUCCESS / ERROR）と進捗、OTA Control の opcode（開始・中断）と OTA Status のフレーミング、チャンク分割、イメージの `esp_app_desc_t` からの版の読み取り、再起動後の版の判定。無線を使用せずにテストできる部分だけを持ち、転送ループ（書き込み・通知待ち）は `application/ota.py` が担う。
- `session.py`: 1 台分の接続セッションの状態機械。接続・自動再接続・断念・読み取りのみ・ユーザー切断と、OTA が自ら行う `ota_status` の購読を、遷移ごとのメソッドとして持つ。遷移は [docs/20-requirements/formal/session.qnt](20-requirements/formal/session.qnt) と 1 対 1 に対応し、Quint で検査した不変条件を `tests/domain/test_session.py` のランダムウォークでも検査する。
- `errors.py`: ドメインレベルの例外型。

### application/

　アプリケーション固有の手順。`domain/` と `ports.py` のみに依存する。ユースケースは機能単位で 9 モジュールにまとめる（1 ファイル 1 ユースケースには割らない）。

- `ports.py`: 外部 I/O の抽象。`BleScannerPort`（継続スキャンの start / stop。アドバタイズを 1 件ずつ通知先へ渡す。接続とは独立）、`BleTransportPort`（1 台分の connect / discover / read / write / subscribe。connect は切断の通知先を受け取る）、`ProfileRepositoryPort`（プロファイルの取得）、`NotifyPreferencesPort`（行ごとの Notify の ON/OFF の記憶）を `typing.Protocol` で定義する。
- `devices.py` / `connection.py` / `characteristics.py` / `recording.py` / `ble_log.py` / `ota.py` / `notify_hub.py` / `security.py`: 各機能のユースケース。ポート越しに I/O を要求し、結果を presenter が扱える形で返す。
- `connection.py`: 1 台分のセッションを受け持つ。transport の切断通知を受けて自動再接続（最大 3 回、待機は 2・4・8 秒）を行い、結果を `domain/session.py` の状態機械に渡す。接続処理のうち初期値の Read と Notify の購読は、まだ行わない（2026-12-26 時点）。
- `devices.py`: `DeviceManager` がスキャン結果とデバイスごとのセッションを管理する。接続のたびに新しい transport と `ConnectionSession` を作るため、複数台を同時に接続できる。スキャナは最初の「スキャン」で起動したまま止めない。一覧に載せるデバイスは「スキャン」1 回分（3 秒）に届いたアドバタイズで決め、それ以外の時間に届いたアドバタイズは一覧にあるデバイスの RSSI と内容の更新にだけ用いる。RSSI はデバイスごとに直近 60 件を保持する。スキャンし直しても、セッションを持つデバイスは一覧に残す。
- `characteristics.py`: discover の結果をプロファイルと照合し、Characteristic 表の構成（service ごとの区切りと並び）を決める。discover で得られるのは UUID と Properties だけであり、名前と型はプロファイルとの照合で決まる。プロファイルに無い characteristic も UUID で表に載せ、Read・Write・Notify を行える。Notify の初期状態は、ユーザーが行で切り替えた記憶があればそれに従い、無ければプロファイルの `chart` に従う。
- `recording.py`: `Recorder` が、デバイスごとに接続開始から 1 秒 1 行の記録を持つ。値は transport を包んで受け取るため、Characteristic 表の Notify も OTA が自ら行う `ota_status` の購読も記録に入る。その秒に Notify で届かなかった値と、切断していた秒は欠測とする。記録はセッションが終わっても残し、同じデバイスへ次に接続したときに破棄する。不具合報告のため、値ごとの最終更新の時刻と、直近の discover の結果も持つ。
- `ble_log.py`: `BleLog` が、デバイスごとと「スキャン・共通」の BLE ログを、それぞれ最新の 3,000 行まで持つ。各行は時刻、レベル（ERROR / WARN / INFO / DEBUG）、内容と、接続開始の時刻を持つ。`LoggingTransport` が transport を包み、Read・Write・Notify・CCCD の書き込みと discover を、呼び出しは INFO、バイト列は DEBUG、失敗は ERROR で出す。プロファイルに無い characteristic は discover の時点で WARN を出す。接続・自動再接続・断念とスキャン・アドバタイズの行は `devices.py` が出す。
- `ota.py`: `OtaSession` が転送（`ota_control` の START、`ota_data` の Write、`ota_status` の通知待ち）を行う。`OtaFlow` は、転送、デバイス側の検証、再起動、再接続、バージョン確認の 5 工程を進め、工程ごとの結果を `OtaRecord` に残す。再起動の後は、`DeviceManager` の継続スキャンでアドバタイズを最大 30 秒待ってから接続し、`firmware_version` をイメージの版（`domain/ota.py` が `esp_app_desc_t` から読む）と比べる。各工程は `ConnectionSession` の OTA の遷移として状態機械に伝える。
- `notify_hub.py`: `NotifyHub` がデバイスの transport を包み、Notify の購読を characteristic ごとに 1 つにして、届いた値を購読者全員に渡す。Characteristic 表と OTA は、それぞれ `view()` で得た自分用の transport で購読するため、OTA が `ota_status` の購読を止めても表の購読は残る。
- `security.py`: 接続直後に、プロファイルの `security_probe`（暗号化必須の Read を持つ characteristic）を Read する。macOS の CoreBluetooth は暗号化必須の Read でしか auto-pair しないため、この Read で暗号化を確立してから、設定の characteristic と OTA の暗号化必須 Write に進む。プロファイルに probe が無ければ何もしない（背景は [docs/design-decisions.md](design-decisions.md) の「既知の制約」）。

### adapters/

　ユースケースと外界の変換。`application/` と `domain/` に依存してよいが、`ui/` は知らない。

- `codec.py`: プロファイル定義を走査し、characteristic ごとに `domain/value_types.py` を適用してバイト列と値を相互変換する。scale・sentinel・enum ラベル・const もここで適用する。
- `yaml_profile_repository.py`: YAML ファイルを読み、検証して `domain` のプロファイルモデルを構築する。`ProfileRepositoryPort` の実装。
- `bleak_transport.py`: `BleScannerPort`（`BleakDeviceScanner`）と `BleTransportPort`（`BleakTransport`）の bleak 実装。ここだけが `bleak` を import する。firmware が ATT エラーで応答した Read・Write・Notify の開始は、コードと名前を持つ `AttError`（`domain/errors.py`）に変換する。
- `recording_csv.py`: プロファイルの `record` から CSV の列を決め、記録を CSV の文字列にする。自動記録では、記録に行が増えるたびにファイルへ書き足す。
- `presenters/`: ユースケースの出力を GUI 向けに整形する ViewModel。Qt は import しない。GUI（と将来の CLI）はこれを介する。`device_presenter.py` は、デバイスごとの状態（接続中、再接続中（k/3）、再接続できませんでした）と暗号化の状態を表示の文字列に整形し、アドバタイズの内容を詳細表示用に整形する。`screen_presenter.py` は、右側に何を表示するか（何も無い、アドバタイズ、デバイスのタブ）と、デバイス一覧の表示・非表示を決める。`recording_presenter.py` は、記録から推移グラフの棒・しきい値・統計を作り、CSV の保存と自動記録を受け持つ。`characteristic_presenter.py` は、Characteristic 表の行ごとに、デコードした値・生の値・最終更新・書き込み欄の種類を整形し、書き込む値と hex の入力を検証する。`log_presenter.py` は、BLE ログの行を表示するデバイスとレベルで絞り込み、時刻（ミリ秒まで）又は接続からの経過で整形して、コピーと保存の文字列を作る。`report_presenter.py` は、不具合報告の `report.md`・`ble-log.txt`・`diagnostics.csv` を作り、1 つの zip にまとめる。

### infrastructure/ と ui/

　最も外側。フレームワークと配線。

- `infrastructure/container.py`: すべての依存を組み立てる。ポートに具体アダプタを結線し、ユースケースと presenter を生成する。Characteristic 表と OTA の presenter は、デバイスのアドレスを受け取り、そのセッションの `NotifyHub` から得た transport で作る。OTA の presenter はセッションごとに 1 つで、再起動と再接続を挟んでも結果を保つ。OTA の手順には、そのデバイスの BLE ログへの出力先と、直近の OTA の記録の保存先を渡す。
- `infrastructure/notify_preferences.py`: `NotifyPreferencesPort` を `QSettings` で実装する。記憶はプロファイル単位で、キーは characteristic 名（プロファイルに無いものは UUID）である。
- `infrastructure/display_preferences.py`: 時刻表示の設定（時刻、接続からの経過）と、BLE ログの表示レベルを `QSettings` で記憶する。時刻表示の設定は BLE ログとグラフの拡大表示の目盛りで共通であり、一方で変えると他方も追従する。
- `infrastructure/legacy_settings.py`: 改名前の名前 `ble-diag-console` で保存した設定を、起動時に新しい保存先 `AoiTooth` へ写す。新しい保存先が空のときだけ写すため、改名後に変えた設定を古い値で上書きしない。古い設定は消さない。
- `infrastructure/motion.py`: OS の「動きを減らす」設定を読む。Qt にはこの設定を読む API が無いため、macOS は `defaults` コマンド、Windows は `SystemParametersInfo` で読む。読めなければ「減らさない」として扱う。
- `infrastructure/resources.py`: `importlib.resources` 経由で同梱プロファイル（`resources/profiles/`）にアクセスする。パッケージデータとして配置しているため .dmg / .msi にそのまま含まれる。
- `ui/gui/`: PySide6 + `qasync`。ビューは presenter にバインドするだけで、ユースケースを直接呼ばない。`main_window.py` は左端に `shell.py` のアイコン列、その右の上端にパンくずの欄、中央にページ、下に `log_pane.py` の BLE ログを置く。ページは `device_list.py` のデバイス一覧と、表示中のデバイスのページの 2 種類で、どちらを出すかは `screen_presenter.py` が決める。`shell.py` には、アイコン列、パンくずの欄、折りたたみ式のグループ、ページの見出し、直前の操作の結果を示すバッジをまとめる。アイコン列の「不具合報告…」は `report_dialog.py` を開く。配色は `theme.py` に集め、試作の配色をライトとダークの組で持つ。各ビューは色を直接書かず、`theme.style` でスタイルシートを組み立て方ごと登録する。OS の外観が切り替わると、登録したスタイルシートを組み立て直す（`REQ-UI-006`）。アプリのアイコンは `icon.py` が原画の SVG から大きさごとに描き、`app.py` が `QApplication` に設定する（`REQ-UI-007`）。macOS では板の周りに余白を残し、それ以外では板を四角いっぱいに広げる。Windows では `python` から起動するとタスクバーで Python と同じ項目にまとめられるため、アプリ独自の ID を設定する。デバイスのページの見出しの下は、未接続のデバイスでは `advertisement_view.py`、セッションを持つデバイスでは `device_view.py` である。`DeviceView` はデバイスごとに 1 つ作り、タブと入力内容を保持したまま切り替える。タブは Diagnostics と OTA の 2 つで、Diagnostics タブには、上から記録の操作、`charts.py` の推移グラフ、`characteristic_table.py` の Characteristic 表を置く。グラフは `QPainter` で描き、押すと接続開始からの拡大表示に切り替える。表の行は、再接続しても構成が同じであれば作り直さず、入力中の値を保持する。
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
| `adapters/presenters/` | フェイクの transport を注入し、表示の文字列と、入力の検証・書き込みの結果を検証する。 |
| `adapters/bleak_transport.py` | 実機・手動。ATT エラーの変換のみ、bleak の例外を送出する代役のクライアントでユニットテストする。 |
| `ui/` | `tests/ui/` で、offscreen の Qt に `MainWindow` を実際に組み立て、フェイクのスキャナと transport を接続して操作する。テストごとに新しいウィンドウとイベントループを作り、設定と記録の保存先はテストの一時ディレクトリに向ける。Qt の slot や asyncio のタスクの中で起きた例外も失敗として扱う。見た目（色の付き方、配置）は手動で確認する。 |

　`tests/` は `src/` の層構成をミラーする。`tests/ui/` のテストには `gui` の印を付ける。CI は GUI を起動しないため、`pytest -m "not gui" --ignore=tests/ui` で `tests/ui/` を除いて実行する。印だけでは足りない。`-m` はテストを集めた後に除くため、集める段階で `tests/ui/` が QtWidgets を読み込み、Ubuntu のランナーに無い `libEGL.so.1` を探して失敗する。手元の `pytest` は全てを実行する。
