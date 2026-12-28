# パッケージング

　配布物は Briefcase（BeeWare）で作り、macOS 用の `.dmg` と Windows 用の `.msi` を GitHub Releases で公開する。当面は署名を付けずに配る（2026-12-28 決定）。署名を付けない理由と、利用者が初回の起動で行う操作は「署名」の節に記す。

## 構成

| 項目 | 内容 |
| --- | --- |
| Briefcase の設定 | `pyproject.toml` の `[tool.briefcase]` と `[tool.briefcase.app.aoitooth]`。名前・版・説明・依存・ライセンスは `[project]` から読む |
| bundle ID | `io.github.fortuna-ae.aoitooth` |
| 同梱するコード | `src/aoitooth`。同梱プロファイル（`resources/profiles/*.yml`）とアイコンの原画（`resources/icon/aoitooth.svg`）はパッケージデータとして含まれる |
| アイコン | `icons/aoitooth.icns`（macOS）と `icons/aoitooth.ico`（Windows）。原画から `python scripts/make_icons.py` で作る |
| macOS の対象 | macOS 13.0 以降、Intel と Apple シリコンの両方（universal） |
| Windows の対象 | 64 bit の Windows |
| ライセンス | MIT（`LICENSE`）。Briefcase は配布物にライセンスの定義を必須とする |
| 公開の手順 | `.github/workflows/release.yml` |

　macOS の下限は PySide6 で決まる。PySide6 6.11 の macOS 用 wheel は macOS 13.0 以降向けだけを提供しており、Briefcase の既定の 11.0 では依存を解決できない。

　Qt は `PySide6-Essentials` だけを依存に含める。アプリが使用する Qt のモジュールは QtCore、QtGui、QtWidgets、QtSvg であり、いずれも Essentials に含まれる。`PySide6` を依存にすると、使用しない QtWebEngine などを含む `PySide6-Addons` も入り、macOS の `.app` が 1.3 GB になった。Essentials に絞ると 450 MB になった。

　Essentials にも、アプリが読み込まない部品（QML と Qt Quick、Designer などの道具、翻訳、ビルド用のファイル）が含まれる。これらは `[tool.briefcase.app.aoitooth]` の `cleanup_paths` で配布物から除く。除いてよい部品は、`otool -L` で QtCore・QtGui・QtWidgets・QtSvg と、読み込むプラグイン（platforms、styles、imageformats、iconengines）の依存をたどって決めた。必要な Qt のフレームワークは、それらと QtDBus だけである。除いた後の macOS の `.app` は 263 MB、`.dmg` は 81 MB である（2026-12-28、0.10.1 で計測）。除いた後の `.app` の中のライブラリだけで、画面を組み立てアイコンを描けることを確認した。Windows の配布物に同じ設定が効くかと、その大きさは、未確認である。

　macOS では、Bluetooth を使用するアプリは使用目的の説明を `Info.plist` の `NSBluetoothAlwaysUsageDescription` に持つ必要がある。この説明は `[tool.briefcase.app.aoitooth.macOS]` の `info` に書き、初回のスキャンで OS が利用者に許可を求めるときに表示される。

## 署名

　配布物には署名を付けない。macOS で Gatekeeper の警告を出さずに開けるようにするには Apple Developer Program（年額）による Developer ID 署名と notarize が、Windows で SmartScreen の警告を抑えるには Authenticode の証明書が必要である。利用者は開発者に近い少人数であり、初回に 1 度だけ警告を越える操作を求めても支障が小さい。そこで、費用と証明書の管理を伴う署名は後に回し、先に配布の経路を作ることを優先した。

　署名の無い配布物は、初回の起動で次のように扱われる。手順は [README.md](../README.md) の「配布物から」に記す。

| OS | 配布物の状態 | 初回の起動 |
| --- | --- | --- |
| macOS | Briefcase の ad-hoc 署名だけを持つ | Gatekeeper が拒否する。「プライバシーとセキュリティ」の「このまま開く」で開く |
| Windows | 署名なし | SmartScreen が警告する。「詳細情報」→「実行」で開く。スマート アプリ コントロールがオンの PC では、インストール後の起動のたびに止められ、オフにするまで起動できない |

　macOS で Gatekeeper が拒否することは、`spctl --assess` と、ダウンロードした `.dmg` を開いたときの表示で確認した（2026-12-28）。Windows では、スマート アプリ コントロールがオンの PC で `.msi` のインストールは済み、起動が止められた。スマート アプリ コントロールをオフにすると起動した（2026-12-28）。macOS で「このまま開く」から開けるかは、未確認である。

　スマート アプリ コントロールは、署名の無いアプリを例外なく止める。利用者に PC の保護を弱めてもらうことになるため、Windows の利用者が増える場合は、署名（Azure Trusted Signing など）を優先して検討する。

## 手元でのビルド

　Briefcase は `release` の追加の依存に含める。macOS では次の手順で `dist/AoiTooth-<版>.dmg` ができる。`build/`、`dist/`、`logs/` は Git の管理外である。

```sh
pip install -e ".[release]"
briefcase package macOS app --adhoc-sign --no-input
```

　Windows では `macOS` を `windows` に替えると `dist/AoiTooth-<版>.msi` ができる。依存や設定を変えたときは、`briefcase create` からやり直すため、先に `build/` を消す。

## 公開の手順

　公開は、`vX.Y.Z` のタグの push を契機に GitHub Actions が行う。リリースの手順のうち、版を上げて `main` に統合しタグを付けるまでは、[docs/design-decisions.md](design-decisions.md) の「バージョニング」に従う。

1. リリースノート [docs/60-release/release-notes.md](60-release/release-notes.md) に、その版の節（`## X.Y.Z（YYYY-MM-DD）`）を書く。
2. `pyproject.toml` の版を上げ、`develop` から `main` に統合し、`vX.Y.Z` の annotated tag を付ける。
3. タグを push する。`.github/workflows/release.yml` が macOS と Windows で配布物を作り、GitHub Release を作ってその節を本文に、`.dmg` と `.msi` を添付する。

　タグの版が `pyproject.toml` の版と一致しないとき、又はリリースノートにその版の節が無いときは、`scripts/release_notes.py` が失敗し、配布物を作らずに止まる。公開の前にビルドだけを試すときは、GitHub の Actions の画面から Release のワークフローを手動で実行する。配布物はワークフローの成果物として残り、Release は作られない。

　GitHub の macOS のランナーが不足すると、ジョブが割り当てを待ち続けることがある（2026-12-28 に発生）。待ちが長引いても実行が開いたままにならないよう、ビルドのジョブは 30 分で打ち切る。打ち切られたら、Actions の画面から失敗したジョブだけを再実行する。

　GitHub Actions では、手動の実行で macOS と Windows のビルドが通った（2026-12-28）。`v0.10.0` のタグの push では、Windows の `scripts/release_notes.py` が失敗した。Windows の Python は標準出力の文字コードが cp1252 であり、日本語のリリースノートを書き出せなかったためである。手動の実行ではタグが無いためこの確認を飛ばしており、失敗に気づかなかった。そこで、スクリプトが UTF-8 で書き出すようにした。`v0.10.1` で macOS と Windows の配布物を添付した Release を公開した（2026-12-28）。

　手動の実行でもタグの確認を試すには、手元で `PYTHONIOENCODING=cp1252 python scripts/release_notes.py vX.Y.Z` を実行する。この条件は `tests/test_release_notes.py` でも検査する。
