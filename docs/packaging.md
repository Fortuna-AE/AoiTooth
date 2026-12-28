# パッケージング

　配布物は Briefcase（BeeWare）で .msi（Windows）と .dmg（macOS）を生成する。対象は非ソフト系の開発者なので、ダブルクリックでインストールできる署名済みインストーラを前提とする。

　**この作業は着手順 (6) で行う。** 着手順 (1)〜(5) を終えた時点（2026-12-02）では、以下だけを用意している。

- `pyproject.toml`: 依存と `[project.scripts]` エントリポイント。Briefcase の `[tool.briefcase]` テーブルは (6) で追加する。
- 同梱プロファイル: `src/aoitooth/resources/profiles/*.yml` をパッケージデータとして配置し、`importlib.resources` で読む。パッケージディレクトリ配下にあるため wheel・アプリバンドルに自動で含まれる。
- アイコン: 原画は `src/aoitooth/resources/icon/aoitooth.svg`。配布物用の `icons/aoitooth.icns`（macOS、16〜1024 px）、`icons/aoitooth.ico`（Windows、16〜256 px）、`icons/aoitooth-<大きさ>.png` は `python scripts/make_icons.py` で作る（`.icns` は `iconutil` を使用するため macOS で実行する）。Briefcase には `icon = "icons/aoitooth"` として渡す見込みである。

## (6) で決める・行うこと

- `[tool.briefcase]` / `[tool.briefcase.app.aoitooth]`（bundle ID、sources、対象 OS、アイコン、`resources/` の同梱指定）
- Windows: Authenticode 証明書での署名（未署名だと SmartScreen 警告）
- macOS: Developer ID 署名 + notarize（未署名だと Gatekeeper がブロック）
- CI へのビルドマトリクス（windows-latest / macos-latest）追加と、タグ push での成果物添付
