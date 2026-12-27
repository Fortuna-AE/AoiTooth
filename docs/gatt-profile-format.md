# GATT プロファイルの形式

　`ble-diag-console` はデバイス固有の知識を YAML の GATT プロファイル 1 ファイルに閉じ込める。パーサと検証は `src/ble_diag_console/adapters/yaml_profile_repository.py` のみが担う。

## トップレベル

```yaml
name: xiao-esp32c3                    # 必須。プロファイル識別子（ファイル名の stem と一致させる）
description: ...                      # 任意
targets_firmware_contract: "0.8.0"    # 任意。転記元の firmware vX.Y.Z（情報用）
byte_order: little                    # 任意。既定 little。現状 little のみ対応
services: [ ... ]                     # 必須。非空リスト
```

## サービス

```yaml
- name: settings                     # 必須
  uuid: 6386F81E-...-8103B26F99EA     # 必須。128bit（ハイフン有無どちらも）/ 16bit（0x 有無どちらも）
  write_requirement: encryption       # 任意。配下の書き込み可能 characteristic の既定アクセス要件
  read_requirement: none              # 任意。既定 none
  characteristics: [ ... ]            # 必須。非空リスト
```

## Characteristic

```yaml
- name: temperature_threshold        # 必須。プロファイル内で一意
  uuid: 36F0A3BA-...-D469CE540553     # 必須。プロファイル内で一意（正規化後）
  properties: [read, write, notify]   # read / write / write_no_response / notify / indicate
  value: {type: int16}               # 必須。下記「値の型」
  scale: 0.01                        # 任意。整数型のみ。デコード時に乗算、エンコード時に除算＋丸め
  unit: degC                         # 任意。表示専用
  enum:                              # 任意。整数値 → ラベル。全域をラベル化する場合
    0: responsive
    1: low_power
  sentinels:                         # 任意。特殊値 → 意味。値域内の「無効」「未設定」等
    -32768: {meaning: unset}
  const: 0xDEAD                      # 任意。固定値のみ許可する characteristic（エンコード時に検証）
  write_requirement: encryption       # 任意。サービス既定を上書き
  read_requirement: none              # 任意。サービス既定を上書き
  chart: true                        # 任意。既定 false。整数型のみ。アプリ専用（下記）
```

　`write_requirement` / `read_requirement` は、その操作が `properties` に無ければ強制的に `none` に落とす。

　`chart` は、その characteristic を推移グラフに表示する項目として印を付ける。Notify は、この印の付いた項目だけを接続時に購読する（`REQ-DIA-032`）。アプリだけが使用する欄であり、firmware はこの欄を無視する。

## 値の型

| `type` | 意味 | 追加キー |
| --- | --- | --- |
| `uint8` / `uint16` / `uint32` | 符号なし整数（リトルエンディアン） | — |
| `int8` / `int16` / `int32` | 符号付き整数（リトルエンディアン） | — |
| `utf8` | 可変長 UTF-8 文字列 | `max_bytes`（任意） |
| `bytes` | 生バイト列 | `max_len`（任意） |
| `struct` | 名前付き整数フィールドの固定レイアウト | `fields: [{name, type}]`（`type` は整数型のみ） |

## 検証で弾かれるもの

- `services` / `characteristics` が空
- `name` / `uuid` の欠落、characteristic 名・UUID の重複
- 未知の `type`、`struct` フィールドが非整数型
- `scale` を整数型以外に指定
- `const` がその値型で表現できない
- `byte_order` が `little` 以外
- 未知の `property` / アクセス要件
- `chart` が真偽値でない、又は整数型以外に指定

## codec が使用する情報とそうでない情報

　`adapters/codec.py` は `type` / `scale` / `sentinels` / `enum` / `const` を使用してバイト列と値を相互変換する。`properties` / `write_requirement` / `read_requirement` / `unit` / `chart` はアプリ・UI 層が使用する（アクセス可否のゲート、表示、Notify の初期状態）。
