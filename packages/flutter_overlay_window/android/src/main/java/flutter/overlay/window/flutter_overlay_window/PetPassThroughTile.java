package flutter.overlay.window.flutter_overlay_window;

import android.os.Build;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

import androidx.annotation.RequiresApi;

/** [Pet Life 新增] 快速設定（下拉選單）裡的「寵物透明模式」方塊 */
@RequiresApi(api = Build.VERSION_CODES.N)
public class PetPassThroughTile extends TileService {
    @Override
    public void onStartListening() {
        refresh();
    }

    @Override
    public void onClick() {
        PetPassThrough.toggle(this);
        refresh();
    }

    private void refresh() {
        Tile t = getQsTile();
        if (t == null) return;
        boolean on = PetPassThrough.isOn(this);
        t.setState(on ? Tile.STATE_ACTIVE : Tile.STATE_INACTIVE);
        t.setLabel("寵物透明模式");
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            t.setSubtitle(!OverlayService.isRunning ? "貓沒有出現" : (on ? "點擊穿過貓" : "可以摸貓"));
        }
        t.updateTile();
    }
}
