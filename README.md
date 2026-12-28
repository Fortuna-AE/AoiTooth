# AoiTooth

<img src="icons/aoitooth-128.png" width="96" align="right" alt="AoiTooth のアイコン">

　AoiTooth は、BLE デバイスを PC から診断し、設定の書き込みと firmware の更新（BLE-OTA）を行う
デスクトップアプリである。デバイスの characteristic の意味は GATT プロファイルの 1 ファイルに
まとめてあり、アプリはそれに従って値を読み書きする。XIAO ESP32C3 向けの firmware に合わせた
プロファイルを同梱する。

## できること

- **スキャンと接続**: 周囲の BLE デバイスを探し、複数台に同時に接続する。意図しない切断のあとは、
  自動で 3 回まで再接続を試みる。
- **値の確認**: characteristic の値を、プロファイルに従ってデコードした値と生の値で並べる。
  温度・RSSI・空きメモリは、直近 60 秒の推移をグラフで示す。
- **設定の書き込み**: 行ごとに、値又は hex で書き込む。書き込みの後は値を読み直して表示する。
- **記録**: 接続してからの値を CSV に保存する。1 秒ごとにファイルへ書き足す自動記録もできる。
- **firmware の更新**: `.bin` ファイルを BLE で転送し、再起動後の版が期待どおりかまで確認する。
- **不具合の報告**: BLE ログ・記録・メモを 1 つの zip にまとめ、firmware の担当者に渡せるようにする。

　画面ごとの操作は [docs/70-operation/user-guide.md](docs/70-operation/user-guide.md) に記す。

## 動作環境

| 項目 | 条件 |
| --- | --- |
| OS | macOS 13 以降（Intel、Apple シリコン）、64 bit の Windows |
| Bluetooth | BLE に対応したアダプタ（PC 内蔵で可） |
| デバイス | 同梱プロファイル `xiao-esp32c3` の GATT を持つ firmware |

　Linux は対象外とする。動作するかは確認していない。

## 入手と起動

### 配布物から

　[GitHub Releases](https://github.com/Fortuna-AE/AoiTooth/releases) から、macOS 用の
`AoiTooth-<版>.dmg` と Windows 用の `AoiTooth-<版>.msi` を入手する。配布物は 0.10.1 から置いている。
リポジトリは非公開であり、入手できるのはリポジトリに招かれた人に限られる（2026-12-28 時点）。

　配布物には署名を付けないため、初回に開くとき OS が警告を出す。macOS では `.dmg` と
`AoiTooth.app` のそれぞれで、「“…” は開いていません」と表示されることを確認した。Windows では、
スマート アプリ コントロールがオンの PC で、インストールした後の起動が止められることを確認した。
macOS で警告を越えて開けることは未確認である（2026-12-28 時点）。

- **macOS**:
  1. `.dmg` を開く。「開いていません」と表示されたら「完了」を押す（「ゴミ箱に入れる」は押さない）。
  2. 「システム設定」→「プライバシーとセキュリティ」を開き、下の方に出る「このまま開く」を押す。
  3. 開いた `.dmg` の中の `AoiTooth.app` を「アプリケーション」に移す。
  4. `AoiTooth.app` を開く。再び「開いていません」と表示されたら、手順 2 と同じ操作を行う。

  「このまま開く」が出ない場合は、ターミナルで `xattr -d com.apple.quarantine <.dmg のパス>` を
  実行してから `.dmg` を開く。`.app` を移した後なら
  `xattr -dr com.apple.quarantine /Applications/AoiTooth.app` を実行する。
- **Windows**: `.msi` を実行する。「Windows によって PC が保護されました」と表示された場合は、
  「詳細情報」→「実行」を押す。

  Windows 11 の「スマート アプリ コントロール」がオンの PC では、インストールは済んでも、
  `AoiTooth` の起動のたびに署名が無いことを理由に止められる。この機能は「設定」→
  「プライバシーとセキュリティ」→「Windows セキュリティ」→「アプリとブラウザー コントロール」→
  「スマート アプリ コントロールの設定」でオフにできる。オフにした PC で起動できることを確認した。
  ただし、オフにすると PC 全体の保護が弱まり、オンに戻すには Windows の再インストールが必要になる
  場合がある。オフにしたくない場合は、次の「ソースから」の手順で起動する。

### ソースから

　Python 3.14 以上が必要である。

```sh
git clone https://github.com/Fortuna-AE/AoiTooth.git
cd AoiTooth
python3 -m venv .venv
. .venv/bin/activate          # Windows では .venv\Scripts\activate
pip install -e .
python -m aoitooth
```

　macOS では、初回のスキャンで Bluetooth の使用の許可を求められる。ソースから起動した場合、許可の
対象はアプリを起動したターミナル又はエディタになる。

## 初めて接続するとき

1. デバイスの電源を入れ、PC の近くに置く。
2. AoiTooth を起動し、一覧のページの「スキャン」を押す。
3. 「見つかったデバイス」に並んだ行の「接続」を押す。デバイスのページが開き、Diagnostics タブに
   推移グラフと characteristic の表が表示される。
4. 終えるときは、ページの見出しの横にある「切断」を押す。

　デバイスが見つからない場合は、電源とデバイスまでの距離を確認してから、もう一度スキャンする。

## 既知の制約

- **macOS での書き込み**: macOS では、暗号化が必要な書き込み（設定の characteristic と OTA）が
  `ATT 0x0F Insufficient Encryption` で失敗することがある。アプリは接続直後に暗号化を確立する
  処理を備えるが、firmware 側の対応も必要であり、macOS の実機で書き込みが成功するかは未確認である
  （2026-12-28 時点）。暗号化を確立できなかったときは、読み取りのみの状態で接続を続ける。
- **プロファイル**: 使用できるのは同梱の `xiao-esp32c3` だけで、画面から別のプロファイルを選ぶ
  手段は無い。
- **自動記録の保存先**: `~/Documents/AoiTooth/` に固定している。
- **OTA の所要時間**: 転送に数十秒以上かかる。

　制約の背景は [docs/design-decisions.md](docs/design-decisions.md) の「既知の制約」に記す。

## 文書

| 文書 | 内容 |
| --- | --- |
| [docs/70-operation/user-guide.md](docs/70-operation/user-guide.md) | 画面ごとの使い方 |
| [docs/60-release/release-notes.md](docs/60-release/release-notes.md) | 版ごとの変更 |
| [docs/40-development/development.md](docs/40-development/development.md) | 開発環境、検査とテスト、実装の状態、設計文書の索引 |
