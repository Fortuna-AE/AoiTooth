# 設計判断の記録

XIAO ESP32 系ファームウェアと並行して開発する PC 用 BLE 診断ツールの、初期設計で確定した判断とその根拠をまとめる。

## 位置づけ

- ファームウェアのリポジトリとは**別リポジトリ**とする。別ビルド系・別 CI・別リリース周期であり、同一リポジトリに置くとファームウェアリポジトリの identity を濁す。共有コードが無ければ別リポジトリ、というファームウェア側の方針とも整合する。
- リポジトリ名は `ble-diag-console`。`xiao-` などの機器プレフィックスは付けない。本体はデバイス非依存のプロファイル駆動クライアントであり、機器ファミリを名前に含めると誤解を招く。
- スコープ: スキャン / 接続 → ペアリング → 診断ダッシュボード → Settings 書き込み → BLE-OTA。

## スタック

| 要素 | 採用 |
| --- | --- |
| 言語 | Python 3.14 |
| GUI | PySide6 (Qt) + `qasync` + `pyqtgraph` |
| BLE | `bleak` |
| パッケージング | Briefcase (BeeWare) — .msi / .dmg 生成、署名・notarize を前提とした作り |

### 根拠

- 配布先は開発者だがソフトウェア専門ではない（ハードウェア系）。対象環境は Windows と macOS（Linux は対象外）。
- ファームウェア側に `bleak` ベースの OTA クライアント（`scripts/ble_ota.py`）が既に動いており、これを参照実装として流用できる。
- 実行時性能はこの用途では問題にならない。Notify は 1〜5 秒周期・数バイト、OTA は BLE 律速。Python のオーバーヘッドは誤差。
- 「重く感じる」のは作り方の誤り（asyncio と Qt のイベントループ衝突、ライブチャートに matplotlib、UI スレッドで BLE を回す）に由来する。`qasync` で単一ループに統合し、チャートは `pyqtgraph`、I/O は全て async タスクにする。

### 却下した案

- **Tauri (Rust + btleplug + Web UI)**: 配布物が小さく署名フローが内蔵で魅力的だが、動く `bleak` 資産を捨てて Rust + TypeScript の 2 言語を持ち込むコストがソロ開発には重い。`btleplug` はペアリング API を持たない。判断の分岐点は「BLE 層を Rust で書くことを許容できるか」であり、No を選択した。配布先が非開発者、または Win/Linux が mac と対等、という条件なら結論は逆になりうる。
- **ファームウェアリポジトリ内 `tools/`**: 契約同期は楽になるが、上記「位置づけ」の理由で不採用。
- **PyInstaller 直書き**: 非ソフト系への配布で署名・notarize 周りの事故が起きやすい。Briefcase を採用。

## プロファイル駆動と契約同期

- ツールの特化要素は機械可読な GATT プロファイル（UUID + 値エンコード + アクセス要件）ただ 1 つ。characteristic の宣言はコードではなくデータとして持つ。
- 同梱プロファイルは `src/ble_diag_console/resources/profiles/` にパッケージデータとして置き、`importlib.resources` で読む。.dmg / .msi にそのまま含まれる。
- ファームウェア側は、この機械可読プロファイルを C 公開 API と並ぶ契約の一部として管理し、`vX.Y.Z` タグごとにリリース成果物へ添付する予定。ツールは対象ファームウェア契約バージョンを明示してこのファイルを vendor する。
- それができるまでの暫定として、`xiao-esp32c3.yml` はファームウェアの `docs/bsw/90-reference/ble-gatt-uuids.md` から手書きする。

## 既知の制約

- **ペアリング / ボンド管理**: macOS を含む多くの環境で、ボンドの列挙・削除はどの言語からもできない。アプリ内に操作から独立した「ペアリング解除」は用意できない。
  - 当初「暗号化必須の characteristic に触る → OS が Just Works プロンプトを出す」設計を想定していたが、**macOS では成り立たないことを実機で確認した**（2026-09-14）。bleak の CoreBluetooth バックエンドの `pair()` docstring 曰く、macOS は明示的なペアリング API を持たず「暗号化必須の **Read** を試みたときに auto-pair する」仕様。現行プロファイルは Write にしか `_ENC` を付けていない（Read は全て平文、REQ-APP-008）ため、macOS からはペアリングを開始するきっかけが無く、暗号化必須 characteristic への Write は常に ATT `0x0F Insufficient Encryption` で失敗する。ボンド情報を消しても症状は変わらず、失敗後のリトライでも回避できないことを確認済み。
  - **恒久対応（未着手・firmware 側）**: 専用の「セキュリティ probe」characteristic を `BLE_GATT_CHR_F_READ_ENC` 付きで新設し（加算的変更）、接続直後にそれを Read してから他の暗号化必須操作を行う設計にする。既存 characteristic の Read フラグを厳格化するのは破壊的変更になるため避ける。Windows 側でも同じ制約があるかは未確認。
- **OTA スループット**: 現行プロファイルの OTA Data は response 付き Write（約 200 B / 回、毎回往復）であり BLE 律速。転送に数十秒以上かかる。GUI には進捗バー、キャンセル、所要時間の目安を用意する。高速化（MTU 拡大、write-without-response + フロー制御）はファームウェア契約の変更を伴うため別途。

## 開発の進め方

各ステップは小さく区切り、コミットは都度確認する。

1. **純コア**: `pyproject.toml` + プロファイルスキーマ + `xiao-esp32c3.yml` + `domain/` + `adapters/codec.py` + テスト + 境界チェック（`scripts/check_architecture.py`）+ CI。BLE も GUI も無し、CI 緑まで。
2. **BLE 層**: `adapters/bleak_transport.py` + `application/ota.py`（`ble_ota.py` 移植）。実機確認。
3. **GUI**: scan + diagnostics（read + notify）。
4. **GUI**: settings（write + ペアリング処理）。
5. **GUI**: OTA。
6. **Briefcase**: パッケージング + 署名、最初の .dmg / .msi。
