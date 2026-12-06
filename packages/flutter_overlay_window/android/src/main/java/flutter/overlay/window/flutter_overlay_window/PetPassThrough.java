package flutter.overlay.window.flutter_overlay_window;

import android.content.ComponentName;
import android.content.Context;
import android.os.Build;
import android.service.quicksettings.TileService;
import android.util.Log;

/**
 * [Pet Life 新增] 透明模式：懸浮視窗不接收觸控，點擊會穿過貓、落到底下的 App。
 * 開關記在 SharedPreferences，三個地方都能切：快速設定的方塊（PetPassThroughTile）、
 * 前景服務通知上的按鈕（PetPassThroughReceiver）、App 的設定頁（pet_overlay/window 的 passthrough_set）。
 */
public final class PetPassThrough {
    private PetPassThrough() {}

    static final String PREFS = "pet_overlay";
    static final String KEY = "passthrough";
    public static final String ACTION_TOGGLE = "flutter.overlay.window.flutter_overlay_window.PET_TOGGLE_PASSTHROUGH";

    public static boolean isOn(Context c) {
        return c.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(KEY, false);
    }

    public static void set(Context c, boolean on) {
        c.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean(KEY, on).apply();
        Log.i("PetOverlay", "passthrough set " + on);
        OverlayService.petApplyPassThrough();
        requestTileUpdate(c);
    }

    public static void toggle(Context c) {
        set(c, !isOn(c));
    }

    static void requestTileUpdate(Context c) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return;
        try {
            TileService.requestListeningState(c, new ComponentName(c, PetPassThroughTile.class));
        } catch (Exception e) {
            Log.w("PetOverlay", "tile update failed: " + e);
        }
    }
}
