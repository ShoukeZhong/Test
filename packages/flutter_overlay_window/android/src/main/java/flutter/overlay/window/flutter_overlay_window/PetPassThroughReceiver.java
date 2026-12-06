package flutter.overlay.window.flutter_overlay_window;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** [Pet Life 新增] 前景服務通知上的「透明模式」按鈕 */
public class PetPassThroughReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        if (intent != null && PetPassThrough.ACTION_TOGGLE.equals(intent.getAction())) {
            PetPassThrough.toggle(context);
        }
    }
}
