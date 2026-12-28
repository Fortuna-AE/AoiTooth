# 設計判断の記録

　XIAO ESP32 系 firmware と並行して開発する PC 用 BLE 診断ツールの、初期設計で確定した判断とその根拠をまとめる。

## 位置づけ

- firmware のリポジトリとは**別リポジトリ**とする。別ビルド系・別 CI・別リリース周期であり、同一リポジトリに置くと firmware リポジトリの identity を濁す。共有コードが無ければ別リポジトリ、という firmware 側の方針とも整合する。
- アプリ名は AoiTooth とする（2026-12-28）。「Bluetooth」を「青い歯」と訳した洒落である。当初の名前 `ble-diag-console` は機能をそのまま表していたが、配布物とデスクトップのアイコンを用意するにあたり、覚えやすい名前に改めた。この名前は日本語を読まない人には意味が伝わりにくく、歯科の連想も残る。それでも、使用する人が主に日本語の分かる開発者であるため、覚えやすさを優先した。候補には ToothBench（Bluetooth を作業台で診る道具）と AoiBench もあった。公開して不特定の人に配る場合は、何をする道具かが伝わる ToothBench のほうが適する。
- 表記は、表示名・配布物・設定の保存先が `AoiTooth`、Python パッケージ・配布名・コマンドが `aoitooth` である。`xiao-` などの機器プレフィックスは付けない。本体はデバイス非依存のプロファイル駆動クライアントであり、機器ファミリを名前に含めると誤解を招く。
- 改名前の設定（保存先 `ble-diag-console`）は、新しい保存先が空のときに限り、起動時に新しい保存先へ写す。古い設定は消さない。改名前の自動記録は `~/Documents/ble-diag-console/` に残り、移さない。
- スコープ: スキャン / 接続 → ペアリング → 診断ダッシュボード → 書き込み → BLE-OTA。画面・機能の範囲と操作手順の詳細は [docs/20-requirements/requirements.md](20-requirements/requirements.md) に定める。

## スタック

| 要素 | 採用 |
| --- | --- |
| 言語 | Python 3.14 |
| GUI | PySide6（Qt）+ `qasync`（グラフは `QPainter` で描く） |
| BLE | `bleak` |
| パッケージング | Briefcase（BeeWare）— .msi / .dmg 生成、署名・notarize を前提とした作り |

### 根拠

- 配布先は開発者だがソフトウェア専門ではない（ハードウェア系）。対象環境は Windows と macOS（Linux は対象外）。
- firmware 側に `bleak` ベースの OTA クライアント（`scripts/ble_ota.py`）が既に動いており、これを参照実装として流用できる。
- 実行時性能はこの用途では問題にならない。Notify は 1〜5 秒周期・数バイト、OTA は BLE 律速。Python のオーバーヘッドは誤差。
- 「重く感じる」のは作り方の誤り（asyncio と Qt のイベントループ衝突、ライブチャートに matplotlib、UI スレッドで BLE を回す）に由来する。`qasync` で単一ループに統合し、I/O は全て async タスクにする。

### 却下した案

- **Tauri（Rust + btleplug + Web UI）**: 配布物が小さく署名フローが内蔵で魅力的だが、動く `bleak` 資産を捨てて Rust + TypeScript の 2 言語を持ち込むコストがソロ開発には重い。`btleplug` はペアリング API を持たない。判断の分岐点は「BLE 層を Rust で書くことを許容できるか」であり、No を選択した。配布先が非開発者、または Win/Linux が mac と対等、という条件なら結論は逆になりうる。
- **firmware リポジトリ内 `tools/`**: 契約同期は楽になるが、上記「位置づけ」の理由で不採用。
- **`pyqtgraph`**（2026-12-28）: 当初はグラフの描画に使用する予定だった。ズームや目盛りを備えるが、`numpy` に依存し、配布物が大きくなる。要求のグラフは、1 秒 1 本の棒、しきい値の線、横スクロールの拡大表示だけであり、`QPainter` で描けば足りる。依存を増やさないことを優先し、採用しなかった。グラフに拡大縮小や複数系列の重ね描きが要るようになれば、結論は逆になりうる。
- **PyInstaller 直書き**: 非ソフト系への配布で署名・notarize 周りの事故が起きやすい。Briefcase を採用。

## プロファイル駆動と契約同期

- ツールの特化要素は機械可読な GATT プロファイル（UUID + 値エンコード + アクセス要件）ただ 1 つ。characteristic の宣言はコードではなくデータとして持つ。
- 同梱プロファイルは `src/aoitooth/resources/profiles/` にパッケージデータとして置き、`importlib.resources` で読む。.dmg / .msi にそのまま含まれる。
- firmware 側は、この機械可読プロファイルを C 公開 API と並ぶ契約の一部として管理し、`vX.Y.Z` タグごとにリリース成果物へ添付する予定。ツールは対象 firmware 契約バージョンを明示してこのファイルを vendor する。
- それができるまでの暫定として、`xiao-esp32c3.yml` は firmware の `docs/bsw/90-reference/ble-gatt-uuids.md` から手書きする。
- 推移グラフに表示する項目は、プロファイルの characteristic に任意の `chart` を書いて示す（2026-12-27）。この印は Notify の初期状態にも用いる（`REQ-DIA-032`）。型が数値で Notify を持つ characteristic を自動でグラフにする案もあったが、その場合 `uptime` や `boot_count` も対象になり、要求の初期状態の表と合わない。firmware はこの欄を無視するため、firmware 契約は変わらない。
- グラフの縦軸の範囲としきい値の対応（temperature と temperature_threshold）、記録の CSV の列も、プロファイルに書く（2026-12-28）。試作はこれらをアプリに固定していたが、それでは別のプロファイルでグラフと記録を使用できない。そこで `chart` に `low` / `high` / `threshold` を書けるようにし、CSV の列にする項目に `record: true` を付ける。列名は `<name>_<unit>` で機械的に作るため、`REQ-REC-001` の `ota_state` 列は `ota_status_state` と `ota_status_bytes_written` に改めた。書き方は [docs/gatt-profile-format.md](gatt-profile-format.md) にある。
- 自動記録のファイルは `~/Documents/AoiTooth/` に `<デバイス名>_<開始時刻>_auto.csv` として作る（2026-12-28）。保存先をユーザーが選べるようにするかは未決である。

## BLE ログと不具合報告

- BLE ログの行は `application/` で作る（2026-12-28）。ログには、どの画面から行った操作かに関係なく、Read・Write・Notify・CCCD の書き込みを残す必要がある。presenter ごとに書くと、OTA が自ら行う `ota_status` の購読のように presenter を通らない操作が漏れる。そこで、記録の `RecordingTransport` と同じく transport を包む `LoggingTransport` が GATT の操作を、`DeviceManager` が接続・自動再接続・断念とスキャンを、それぞれログに出す。値のデコードは `adapters/` の `Codec` が受け持つため、関数として注入する。
- 保持する最新の 3,000 行（`REQ-LOG-008`）は、各デバイスと「スキャン・共通」のそれぞれに適用する（2026-12-28）。全体で 3,000 行とすると、Notify やアドバタイズの DEBUG が多いデバイスが、他のデバイスの行を押し出す。
- 不具合報告の「直近の OTA」は、OTA の実行ごとに、ファイル名・サイズ・期待するバージョンと、5 工程（転送、デバイス側の検証、再起動、再接続、バージョン確認）ごとの結果を記録して書き出す（2026-12-28）。OTA タブの工程の一覧（`REQ-OTA-005`）と同じ記録である。
- 自動記録の停止は、バッジではなく BLE ログに出す（`REQ-REC-013`）。バッジには直前の操作の結果だけを出す。

## OTA の手順

- OTA は、転送から再起動後の `firmware_version` の確認までを `application/ota.py` の `OtaFlow` が 1 つの手順として進める（2026-12-28）。転送が成功しても、新しいイメージの起動に失敗してロールバックすることがあるため、再接続して版を比べるまでを OTA とする。各工程の結果は、接続セッションの状態機械（`domain/session.py`）の遷移として `ConnectionSession` に伝える。
- 再起動の後は、起動済みの継続スキャンで、そのデバイスのアドバタイズを最大 30 秒待ち、届いたら接続する（2026-12-28）。一定間隔で connect を試す案もあったが、その場合は「再検出」と「再接続」を別の工程として示せない。30 秒は仮の値であり、firmware の実測値で見直す。
- `ota_status` が SUCCESS を通知した時点で、セッションを再起動待ちに移す。再起動による切断の通知はその後に届くため、転送中の切断（`REQ-OTA-009`）と取り違えない。
- 接続したまま OTA を終える遷移（「Cancel」、デバイスが Write を拒んだとき）を、状態機械と Quint モデルの両方に `ota_aborted` / `otaAborted` として加えた（2026-12-28）。この遷移は pytest のランダムウォークで不変条件を確認した。**Quint での検査は未実施**である（この環境に `quint` が無いため）。
- Notify の購読は、characteristic ごとに 1 つを `application/notify_hub.py` の `NotifyHub` で共有する（2026-12-28）。Characteristic 表と OTA が同じ `ota_status` をそれぞれ購読すると、デバイス側の CCCD は 1 つしかないため、先に購読を止めた側が他方の通知も止めてしまう。共有にすると、OTA は購読に加わって抜けるだけで済み、表で選んだ状態が残る（`REQ-DIA-034`）。
- 要求の手順図にある `ota_control FINISH` は、実装していない。firmware の参照クライアント（`scripts/ble_ota.py`）は START と ABORT だけを持ち、firmware は全バイトを受け取ったところで検証に進む。手順図を firmware に合わせるかは要確認である。

## 配色

- 配色は OS の外観（ライト / ダーク）に従う（2026-12-28、`REQ-UI-006`）。それまでの GUI は明るい背景を前提とした色を約 40 か所に直接書いていたため、macOS のダークモードでは、表示中のデバイスの行が淡い青の上に白い文字で表示されるなど、読みにくかった。ライトに固定する案もあったが、ダークモードの利用者には画面が明るすぎる。試作は `light-dark()` でライトとダークの配色を持っているため、その組を `ui/gui/theme.py` に移し、OS の外観で切り替える。

## 画面の構成

- 画面は、デバイス一覧のページと、1 台のデバイスのページを行き来する構成にした（2026-12-28、`REQ-UI-001`〜`REQ-UI-005`）。それまでの画面は、左にデバイス一覧、右に表示中のデバイスを並べていた。この構成では、一覧の幅が名前とボタンに足りず長い名前が切れ、Characteristic 表は一覧の分だけ狭かった。そこで、文書の索引から各文書のページへ移る文書サイト（StrictDoc）の構成を参考にした。一覧はページ全体の幅でデバイスをグループに分けて並べ、デバイスのページは一覧の幅を取らない。構成は HTML の試作（`prototype/layout/index.html`）で決めてから Qt に移した。
- BLE ログは、ページを移っても常に下に置く（2026-12-28）。試作の初版ではログを下から引き出す形にしたが、Notify の値とログを同時に見る場面が多いため、常に表示する形に改めた。ログの表示・非表示のボタンは残す。
- ステータスバーは廃し、直前の操作の結果は右下に重ねたバッジに出す（2026-12-28、`REQ-UI-005`）。バッジは行の上に重なることがあり、デバイス一覧のページでは下端に余白を設けて最後の行が隠れないようにした。デバイスのページの Characteristic 表では、表を下までスクロールしても最後の行にバッジが重なりうる。重なりが操作の妨げになるかは、実機での利用で確認する。
- アイコン列は、移動先と操作を段で分ける（2026-12-28、`REQ-UI-005`）。初版はデバイス一覧とスキャンを並べていたが、どちらを押しても一覧のページへ移るため、実機で起動したところ 2 つの役割の違いが分からなかった。そこで上の段を移動先（一覧、表示中のデバイスのページ）に限り、スキャンは一覧のページのボタンだけに残した。下の段の BLE ログと不具合報告は、ページを移らずにその場で働く。アイコンだけでは役割が伝わりにくいため、下に短い名前を添えた。
- 台数の多い場面で接続中のデバイスを切り替えるには、一覧へ戻る必要がある。左右に並べる構成と比べて 1 操作多いため、`⌘\` で一覧と表示中のデバイスのページを行き来できるようにした。
- アプリのアイコンは、白い板に青い歯を置き、歯を心電図のような波形が横切る図柄とする（2026-12-28、`REQ-UI-007`）。アプリ名を AoiTooth に改めたのに合わせて、`python` のアイコンのまま起動していた状態を改めた。HTML の試作（`prototype/icon/index.html`）に 4 案（青い歯に Bluetooth の記号、記号と電波、歯と波形、電波でできた歯）を並べ、16〜192 px と明暗の背景で見比べた。この図柄は、白い板のためどちらの背景でも埋もれず、波形が「診る道具」であることを示す。原画は `src/aoitooth/resources/icon/aoitooth.svg` の 1 枚とし、配布物用の `.icns`・`.ico`・PNG は `scripts/make_icons.py` で原画から作る。

## 既知の制約

- **ペアリング / ボンド管理**: macOS を含む多くの環境で、ボンドの列挙・削除はどの言語からもできない。アプリ内に操作から独立した「ペアリング解除」は用意できない。
  - 当初「暗号化必須の characteristic に触る → OS が Just Works プロンプトを出す」設計を想定していたが、**macOS では成り立たないことを実機で確認した**（2026-09-14）。bleak の CoreBluetooth バックエンドの `pair()` の docstring によると、macOS は明示的なペアリング API を持たず「暗号化必須の **Read** を試みたときに auto-pair する」仕様。security probe 追加前のプロファイルは Write にしか `_ENC` を付けていなかった（Read は全て平文とする firmware 側の要求 `REQ-APP-008` による）ため、macOS からはペアリングを開始するきっかけが無く、暗号化必須 characteristic への Write は常に `ATT 0x0F Insufficient Encryption` で失敗する。ボンド情報を消しても症状は変わらず、失敗後のリトライでも回避できないことを確認済み。
  - **対応方針**: 暗号化必須の Read を持つ専用の「セキュリティ probe」characteristic を新設し（加算的変更）、アプリは接続直後にそれを Read してから他の暗号化必須操作を行う。既存 characteristic の Read フラグを厳格化すると破壊的変更になるため、新設を選んだ。
  - **アプリ側（実装済み、2026-12-02 時点）**: 同梱プロファイルに `security` service と `security_probe` characteristic（`read_requirement: encryption`）を追加し、`SecuritySession.warm_up()` が接続直後、Characteristic 表と OTA より先にこれを Read する。probe を持たないプロファイル・firmware に対しては何もせず、Read が失敗しても接続処理は継続する（読み取りのみの状態になり、書き込みを操作できなくする）。
  - **firmware 側（未確認）**: プロファイルと同じ UUID で `BLE_GATT_CHR_F_READ_ENC` 付きの characteristic を実装する必要がある。実装済みかどうかは、このリポジトリからは確認できない。macOS 実機で Write が通るかも未確認であり、Windows 側に同じ制約があるかも未確認。
- **動きを減らす設定**: 値が変わったときに背景を光らせる表示（`REQ-DIA-014`）は、OS が動きを減らす設定のときは静的な印に替える必要がある。しかし Qt にはこの設定を読む API が無い。そこで、macOS は `defaults read com.apple.universalaccess reduceMotion`、Windows は `SystemParametersInfo` で起動時に 1 回読む（`infrastructure/motion.py`）。読めない環境では通常の表示にする。起動後に OS の設定を変えても、アプリを再起動するまで反映されない。実機の macOS・Windows で設定を切り替えての確認は未実施（2026-12-27 時点）。
- **OTA スループット**: 現行プロファイルの OTA Data は response 付き Write（約 200 B / 回、毎回往復）であり BLE 律速。転送に数十秒以上かかる。GUI には進捗バー、キャンセル、所要時間の目安を用意する。高速化（MTU 拡大、write-without-response + フロー制御）は firmware 契約の変更を伴うため別途。

## 要求の決め方と検証

- 画面・機能の範囲・操作手順は、文章で議論するより実際に触って決める方が早く、食い違いも少ない。一方、現行の Python 実装で試すと、実機と firmware の対応状況に左右され、複数台接続や切断のような状況を自在に作れない。そこで、偽デバイスとシミュレータを内蔵した単一 HTML の試作（`prototype/behavior/index.html`）を作り、開発者とハードウェア担当が操作して要求を決めた。決めた内容は [docs/20-requirements/requirements.md](20-requirements/requirements.md) に ID 付きで記す。
- 試作は振る舞いを決めるためのもので、製品のコードには流用しない。見た目の参照には使用する。
- 接続・自動再接続・OTA の組み合わせは、試作の操作だけでは確認しきれない。そこで、接続セッションを Quint でモデル化し、不変条件を検査することにした（2026-12-07）。最初の検査で試作の 2 つの不具合が見つかり、要求に反映した。網羅検査の `quint verify` は JDK を必要とするため、現状はランダムシミュレーションの `quint run` のみで検査している。

## バージョニング

- アプリのバージョンは SemVer（`MAJOR.MINOR.PATCH`）とする。1.0.0 までは 0.x とし、互換性を保証しない。
- バージョンは `pyproject.toml` の `version` だけに書く。`aoitooth.__version__` はインストール済みのメタデータから読み、二重に管理しない。Briefcase も同じ値を使用する。
- ブランチは [.claude/skills/git-workflow/SKILL.md](../.claude/skills/git-workflow/SKILL.md) の規約に従って運用する。開発の変更は作業ブランチから `develop` に統合し、`main` にはリリースだけを統合する。
- リリースの単位は、[docs/action-item.md](action-item.md) の「要求仕様への追従」の項目 1 つとする。項目を `develop` に統合したら MINOR を上げてリリースし、不具合修正だけのリリースでは PATCH を上げる。
- リリースでは、`pyproject.toml` のバージョンを上げる変更を作業ブランチから `develop` に統合し、その `develop` を `main` に統合する。統合したコミットに `vX.Y.Z` の annotated tag を付ける。タグの形式は firmware 側に合わせた。
- 1.0.0 までのリリースはタグだけとし、配布物は公開しない。配布物を作る Briefcase のパッケージング（着手順 (6)）が未着手のためである。
- 1.0.0 は、要求仕様への追従を終え、暗号化必須の Write と OTA を実機で確認し、Briefcase で署名済みの配布物を作れた時点とする。
- `v0.1.0`〜`v0.3.0` は、`develop` を設けた 2026-12-26 より前に、作業ブランチを `main` へ直接統合して付けたタグである。それぞれ、要求仕様より前の GUI（着手順 (1)〜(5)）、セッション状態機械、複数台対応の到達点を示す。タグは移動しないため、このまま残す。`v0.1.0` と `v0.2.0` は push 済みで、`v0.3.0` は未 push である（2026-12-26 時点）。
- `v0.4.0`〜`v0.8.1` は、`develop` に統合した後、`main` へのリリースを行わないまま次の項目へ進んだ版である。`main` へは 2026-12-28 に `v0.9.0` として 1 回で統合した。途中の版も取り出せるよう、各版のバージョンを上げた変更を `develop` に統合したマージのコミットに、後から annotated tag を付けた。これらのタグは `main` へ統合したコミットではないが、いずれも `v0.9.0` の祖先にある。以後は項目ごとに `main` へ統合してタグを付ける。
- アプリのバージョンと firmware のバージョンは独立に進める。アプリが対応する firmware の契約バージョンは、プロファイルの `targets_firmware_contract` に書く。

## 開発の進め方

　各ステップは小さく区切り、コミットは都度確認する。

1. **純コア**: `pyproject.toml` + プロファイルスキーマ + `xiao-esp32c3.yml` + `domain/` + `adapters/codec.py` + テスト + 境界チェック（`scripts/check_architecture.py`）+ CI。BLE も GUI も無し、CI 緑まで。
2. **BLE 層**: `adapters/bleak_transport.py` + `application/ota.py`（`ble_ota.py` 移植）。実機確認。
3. **GUI**: scan + diagnostics（read + notify）。
4. **GUI**: settings（write + ペアリング処理）。
5. **GUI**: OTA。
6. **Briefcase**: パッケージング + 署名、最初の .dmg / .msi。

　着手順 (5) までの GUI は、要求仕様より前に作ったものである。要求仕様との差分は、(6) と並行して [docs/action-item.md](action-item.md) の「要求仕様への追従」の順で埋める。
