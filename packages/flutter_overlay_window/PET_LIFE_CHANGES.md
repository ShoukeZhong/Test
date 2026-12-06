# 修改說明

來源：https://github.com/X-SLAYER/flutter_overlay_window （MIT，版本 1.0.2，commit d272e2c）

唯一的修改：`OverlayService.startForegroundWithTypes()`
- 原版 `startForeground(id, notification)` 在 Android 14+ 會套用 manifest 宣告的所有前景服務類型；
  我們宣告了 specialUse|microphone|camera，若使用者沒給麥克風或相機權限就會 SecurityException。
- 改成依目前已授權的權限組合類型；失敗時退回 specialUse。

其他新增（全部標了 `[Pet Life 新增]` / `[Pet Life 修改]`）：
- `OverlayService`：
  - `pet_overlay/touch`（BasicMessageChannel）：把每個觸控事件的螢幕座標（dp）送給 Dart。視窗一直跟著貓移動，只用視窗內座標會互相干擾。
  - `pet_overlay/window`（MethodChannel）：`metrics`（螢幕與系統列大小）、`place`（直接設定視窗位置／大小，dp，不做原版的邊界修正）、`haptic`（呼嚕震動 25 Hz、拍打、輕點）、`power`（BatteryManager 瞬間電流與電量，用來比較 2D／3D 耗電）。
  - `onDestroy` 時通知懸浮引擎 `appIsPaused`，停止動畫與感測。
- `FlutterOverlayWindowPlugin`：`petCheckRuntime` / `petRequestRuntime`（麥克風、相機、通知權限）、`petOpenAppSettings`、`petSdkInt`。
- 透明模式（點擊穿過貓）：
  - `PetPassThrough`：開關記在 SharedPreferences `pet_overlay/passthrough`；`set`／`toggle` 之後套用到視窗、更新通知與快速設定方塊。
  - `OverlayService.petApplyPassThrough()`：開啟時加 `FLAG_NOT_TOUCHABLE`，並把 alpha 壓到 0.8（Android 12 起，觸控要穿過別的 App 的視窗，該視窗不透明度不能超過 0.8）；關閉時還原。視窗出現時、`updateFlag` 之後都會重新套用。
  - `pet_overlay/window` 新增 `passthrough_set {on}`；原生端改變時呼叫 Dart 的 `passthrough(bool)`。
  - `PetPassThroughTile`（快速設定方塊「寵物透明模式」，API 24+）、`PetPassThroughReceiver`（通知上的按鈕）；兩者都在本套件的 AndroidManifest 宣告。
  - 不能用 `startService` 切換：`onStartCommand` 在視窗已存在時會把視窗關掉，所以走靜態方法。
