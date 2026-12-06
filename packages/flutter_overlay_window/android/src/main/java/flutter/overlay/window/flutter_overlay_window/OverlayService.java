package flutter.overlay.window.flutter_overlay_window;

import android.annotation.SuppressLint;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.res.Configuration;
import android.content.res.Resources;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Rect;
import android.graphics.RectF;
import android.graphics.drawable.Drawable;
import android.graphics.PixelFormat;
import android.app.PendingIntent;
import android.graphics.Point;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.IBinder;
import android.util.DisplayMetrics;
import android.util.Log;
import android.util.TypedValue;
import android.widget.ImageView;
import android.view.Display;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;

import androidx.annotation.Nullable;
import androidx.annotation.RequiresApi;
import androidx.core.app.NotificationCompat;

import java.util.HashMap;
import java.util.Map;
import java.util.Timer;
import java.util.TimerTask;

import io.flutter.embedding.android.FlutterTextureView;
import io.flutter.embedding.android.FlutterView;
import io.flutter.FlutterInjector;
import io.flutter.embedding.engine.FlutterEngine;
import io.flutter.embedding.engine.FlutterEngineCache;
import io.flutter.embedding.engine.FlutterEngineGroup;
import io.flutter.embedding.engine.dart.DartExecutor;
import io.flutter.plugin.common.BasicMessageChannel;
import io.flutter.plugin.common.JSONMessageCodec;
import io.flutter.plugin.common.MethodChannel;
import io.flutter.plugin.common.StandardMessageCodec;
import android.os.VibrationEffect;
import android.os.Vibrator;
import java.util.ArrayList;

public class OverlayService extends Service implements View.OnTouchListener {
    private final int DEFAULT_NAV_BAR_HEIGHT_DP = 48;
    private final int DEFAULT_STATUS_BAR_HEIGHT_DP = 25;
    private int mScreenHeight = -1;
    private float mDensity = -1;
    private Integer mStatusBarHeight = -1;
    private Integer mNavigationBarHeight = -1;
    private Resources mResources;
    public static final String INTENT_EXTRA_IS_CLOSE_WINDOW = "IsCloseWindow";
    private static OverlayService instance;
    public static boolean isRunning = false;
    private WindowManager windowManager = null;
    private FlutterView flutterView;
    private MethodChannel flutterChannel;
    private BasicMessageChannel<Object> overlayMessageChannel;
    private final WindowSetup windowSetup = WindowSetup.getInstance();
    private int clickableFlag = WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE | WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE |
            WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN;

    private Handler mAnimationHandler = new Handler(Looper.getMainLooper());
    private float lastX, lastY;
    private float dragRemainderX, dragRemainderY; // accumulate sub-pixel drag deltas
    private int lastYPosition;
    private boolean dragging;
    private boolean isOverlayWindowVisible = true;
    private boolean fullCoverHeight;
    private int lastVisibleWidthPx = 0;
    private int lastVisibleHeightPx = 0;
    private int dragSlopSquared = 576; // (24px)^2, overwritten by system touch slop in onCreate
    private static final float MAXIMUM_OPACITY_ALLOWED_FOR_S_AND_HIGHER = 0.8f;
    private Point szWindow = new Point();
    private Timer mTrayAnimationTimer;
    private TrayAnimationTimerTask mTrayTimerTask;

    private ImageView dismissView;
    private DismissDrawable dismissDrawable;
    private boolean dismissHovered;

    @Nullable
    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @RequiresApi(api = Build.VERSION_CODES.M)
    @Override
    public void onDestroy() {
        Log.d("OverLay", "Destroying the overlay window service");
        if (mTrayAnimationTimer != null) {
            mTrayAnimationTimer.cancel();
            mTrayAnimationTimer = null;
        }
        if (mTrayTimerTask != null) {
            mTrayTimerTask.cancel();
            mTrayTimerTask = null;
        }
        removeDismissView();
        if (windowManager != null) {
            windowManager.removeView(flutterView);
            windowManager = null;
            flutterView.detachFromFlutterEngine();
            flutterView = null;
        }
        isRunning = false;
        NotificationManager notificationManager = (NotificationManager) getApplicationContext().getSystemService(Context.NOTIFICATION_SERVICE);
        notificationManager.cancel(OverlayConstants.NOTIFICATION_ID);
        // [Pet Life 修改] 告訴懸浮引擎「暫停」：停止動畫幀、麥克風、相機（引擎本身留著，下次顯示更快）
        if (petWindow != null) petWindow.invokeMethod("hidden", null);
        FlutterEngine petEngine = FlutterEngineCache.getInstance().get(OverlayConstants.CACHED_TAG);
        if (petEngine != null) petEngine.getLifecycleChannel().appIsPaused();
        if (petVibrator != null) petVibrator.cancel();
        instance = null;
    }

    @RequiresApi(api = Build.VERSION_CODES.JELLY_BEAN_MR1)
    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        mResources = getApplicationContext().getResources();

        if (intent == null) {
            cleanupAndStopSelf();
            return START_NOT_STICKY;
        }

        boolean isCloseWindow = intent.getBooleanExtra(INTENT_EXTRA_IS_CLOSE_WINDOW, false);
        if (isCloseWindow) {
            cleanupAndStopSelf();
            return START_NOT_STICKY;
        }

        if (windowManager != null) {
            cleanupAndStopSelf();
        }

        int startX = intent.getIntExtra("startX", OverlayConstants.DEFAULT_XY);
        int startY = intent.getIntExtra("startY", OverlayConstants.DEFAULT_XY);

        isRunning = true;
        Log.d("onStartCommand", "Service started");
        FlutterEngine engine = FlutterEngineCache.getInstance().get(OverlayConstants.CACHED_TAG);
        assert engine != null;
        engine.getLifecycleChannel().appIsResumed();
        flutterView = new FlutterView(getApplicationContext(), new FlutterTextureView(getApplicationContext()));
        flutterView.attachToFlutterEngine(FlutterEngineCache.getInstance().get(OverlayConstants.CACHED_TAG));
        flutterView.setFitsSystemWindows(true);
        flutterView.setFocusable(true);
        flutterView.setFocusableInTouchMode(true);
        flutterView.setBackgroundColor(Color.TRANSPARENT);
        flutterChannel.setMethodCallHandler((call, result) -> {
            switch (call.method) {
                case "updateFlag":
                    String flag = call.argument("flag");
                    updateOverlayFlag(result, flag);
                    break;
                case "updateOverlayPosition":
                    int x = call.<Integer>argument("x");
                    int y = call.<Integer>argument("y");
                    moveOverlay(x, y, result);
                    break;
                case "resizeOverlay":
                    int width = call.argument("width");
                    int height = call.argument("height");
                    boolean enableDrag = call.argument("enableDrag");
                    resizeOverlay(width, height, enableDrag, result);
                    break;
            }
        });
        overlayMessageChannel.setMessageHandler((message, reply) -> {
            windowSetup.getMessenger().send(message);
        });
        windowManager = (WindowManager) getSystemService(WINDOW_SERVICE);

        // Get real screen dimensions (including system bars)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            android.graphics.Rect bounds = windowManager.getCurrentWindowMetrics().getBounds();
            szWindow.set(bounds.width(), bounds.height());
        } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.JELLY_BEAN_MR1) {
            Display display = windowManager.getDefaultDisplay();
            DisplayMetrics dm = new DisplayMetrics();
            display.getRealMetrics(dm);
            szWindow.set(dm.widthPixels, dm.heightPixels);
        } else {
            Display display = windowManager.getDefaultDisplay();
            DisplayMetrics dm = new DisplayMetrics();
            display.getMetrics(dm);
            szWindow.set(dm.widthPixels, dm.heightPixels);
        }
        fullCoverHeight = windowSetup.getHeight() == -1999;
        int dx = startX == OverlayConstants.DEFAULT_XY ? 0 : startX;
        int dy = startY == OverlayConstants.DEFAULT_XY ? -statusBarHeightPx() : startY;
        WindowManager.LayoutParams params = new WindowManager.LayoutParams(
                windowSetup.getWidth() == -1999 ? -1 : windowSetup.getWidth(),
                windowSetup.getHeight() != -1999 ? windowSetup.getHeight() : screenHeight(),
                0,
                -statusBarHeightPx(),
                Build.VERSION.SDK_INT >= Build.VERSION_CODES.O ? WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY : WindowManager.LayoutParams.TYPE_PHONE,
                windowSetup.getFlag() | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS
                        | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN
                        | WindowManager.LayoutParams.FLAG_LAYOUT_INSET_DECOR
                        | WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED,
                PixelFormat.TRANSLUCENT
        );
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && windowSetup.getFlag() == clickableFlag) {
            params.alpha = MAXIMUM_OPACITY_ALLOWED_FOR_S_AND_HIGHER;
        }
        params.gravity = windowSetup.getGravity();
        clampParamsToScreen(params);
        flutterView.setOnTouchListener(this);
        windowManager.addView(flutterView, params);
        lastVisibleWidthPx = params.width;
        lastVisibleHeightPx = params.height;
        isOverlayWindowVisible = true;
        moveOverlay(dx, dy, null);
        // [Pet Life 新增] 視窗已經加到畫面上：通知 Dart 端開始（量螢幕、擺視窗、開感測）
        if (petWindow != null) petWindow.invokeMethod("shown", null);
        // [Pet Life 新增] 上次開著透明模式：接著維持
        petApplyPassThrough();
        return START_NOT_STICKY;
    }


    private void cleanupAndStopSelf() {
        if (windowManager != null) {
            windowManager.removeView(flutterView);
            flutterView.detachFromFlutterEngine();
            windowManager = null;
            flutterView = null;
        }
        isRunning = false;
        stopSelf();
    }


    private int screenHeight() {
        if (mScreenHeight == -1) {
            int rawHeight;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                rawHeight = windowManager.getCurrentWindowMetrics().getBounds().height();
            } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.JELLY_BEAN_MR1) {
                Display display = windowManager.getDefaultDisplay();
                DisplayMetrics dm = new DisplayMetrics();
                display.getRealMetrics(dm);
                rawHeight = dm.heightPixels;
            } else {
                Display display = windowManager.getDefaultDisplay();
                DisplayMetrics dm = new DisplayMetrics();
                display.getMetrics(dm);
                rawHeight = dm.heightPixels;
            }
            mScreenHeight = inPortrait() ?
                    rawHeight + statusBarHeightPx() + navigationBarHeightPx()
                    :
                    rawHeight + statusBarHeightPx();
        }
        return mScreenHeight;
    }

    private int statusBarHeightPx() {
        if (mStatusBarHeight == -1) {
            int statusBarHeightId = mResources.getIdentifier("status_bar_height", "dimen", "android");

            if (statusBarHeightId > 0) {
                mStatusBarHeight = mResources.getDimensionPixelSize(statusBarHeightId);
            } else {
                mStatusBarHeight = dpToPx(DEFAULT_STATUS_BAR_HEIGHT_DP);
            }
        }

        return mStatusBarHeight;
    }

    int navigationBarHeightPx() {
        if (mNavigationBarHeight == -1) {
            int navBarHeightId = mResources.getIdentifier("navigation_bar_height", "dimen", "android");

            if (navBarHeightId > 0) {
                mNavigationBarHeight = mResources.getDimensionPixelSize(navBarHeightId);
            } else {
                mNavigationBarHeight = dpToPx(DEFAULT_NAV_BAR_HEIGHT_DP);
            }
        }

        return mNavigationBarHeight;
    }

    /**
     * Get safe boundaries for overlay positioning that respect system bars
     */
    private int[] getSafeBoundaries() {
        int screenWidth = szWindow.x;
        int screenHeight = szWindow.y;
        int statusBarHeight = statusBarHeightPx();
        int navigationBarHeight = inPortrait() ? navigationBarHeightPx() : 0;

        // Calculate usable area boundaries
        int leftBound = 0;
        int rightBound = screenWidth;
        int topBound = statusBarHeight; // Account for status bar
        int bottomBound = screenHeight - navigationBarHeight; // Account for navigation bar


        return new int[]{leftBound, topBound, rightBound, bottomBound};
    }

    /**
     * Apply soft boundary constraints during dragging - allows more freedom while keeping overlay visible
     */
    private void applySoftBoundaryConstraints(WindowManager.LayoutParams params, int overlayWidth, int overlayHeight) {
        int[] bounds = getSafeBoundaries();
        int leftBound = bounds[0];
        int topBound = bounds[1];
        int rightBound = bounds[2];
        int bottomBound = bounds[3];

        // During dragging, allow the overlay to go partially off-screen but keep at least 20% visible
        // Keep 50% of the icon on-screen (only 50% can go past the edge)
        int minVisibleWidth = (int) (overlayWidth * 0.50f);
        int minVisibleHeight = (int) (overlayHeight * 0.50f);
        int allowedOffscreenX = overlayWidth - minVisibleWidth;
        int allowedOffscreenY = overlayHeight - minVisibleHeight;

        if ((windowSetup.getGravity() & Gravity.RIGHT) == Gravity.RIGHT) {
            // Right-based coordinate system - allow going off edges symmetrically
            int originalX = params.x;
            int minX = -allowedOffscreenX;
            int maxX = rightBound - minVisibleWidth;
            params.x = Math.max(minX, Math.min(params.x, maxX));
            if (originalX != params.x) {
                Log.d("OverlayService", "SOFT RIGHT gravity: X constrained from " + originalX + " to " + params.x);
            }
        } else if ((windowSetup.getGravity() & Gravity.LEFT) == Gravity.LEFT) {
            // Left-based coordinate system - allow going off edges symmetrically
            int originalX = params.x;
            int minX = leftBound - allowedOffscreenX;
            int maxX = rightBound - minVisibleWidth;
            params.x = Math.max(minX, Math.min(params.x, maxX));
            if (originalX != params.x) {
                Log.d("OverlayService", "SOFT LEFT gravity: X constrained from " + originalX + " to " + params.x);
            }
        } else {
            // Center-based coordinate system - allow going off edges symmetrically
            int originalX = params.x;
            int minX = leftBound - (szWindow.x / 2) + (overlayWidth / 2) - allowedOffscreenX;
            int maxX = rightBound - (szWindow.x / 2) - (overlayWidth / 2) + allowedOffscreenX;
            params.x = Math.max(minX, Math.min(params.x, maxX));
            if (originalX != params.x) {
                Log.d("OverlayService", "SOFT CENTER gravity: X constrained from " + originalX + " to " + params.x);
            }
        }

        if ((windowSetup.getGravity() & Gravity.BOTTOM) == Gravity.BOTTOM) {
            // Bottom-based coordinate system - allow going off edges symmetrically
            int originalY = params.y;
            int minY = -allowedOffscreenY;
            int maxY = bottomBound - minVisibleHeight;
            params.y = Math.max(minY, Math.min(params.y, maxY));
            if (originalY != params.y) {
                Log.d("OverlayService", "SOFT BOTTOM gravity: Y constrained from " + originalY + " to " + params.y);
            }
        } else if ((windowSetup.getGravity() & Gravity.TOP) == Gravity.TOP) {
            // Top-based coordinate system - allow going off edges symmetrically
            int originalY = params.y;
            int minY = topBound - allowedOffscreenY;
            int maxY = bottomBound - minVisibleHeight;
            params.y = Math.max(minY, Math.min(params.y, maxY));
            if (originalY != params.y) {
                Log.d("OverlayService", "SOFT TOP gravity: Y constrained from " + originalY + " to " + params.y);
            }
        } else {
            // Center-based coordinate system - allow going off edges symmetrically
            int originalY = params.y;
            int minY = topBound - (szWindow.y / 2) + (overlayHeight / 2) - allowedOffscreenY;
            int maxY = bottomBound - (szWindow.y / 2) - (overlayHeight / 2) + allowedOffscreenY;
            params.y = Math.max(minY, Math.min(params.y, maxY));
            if (originalY != params.y) {
                Log.d("OverlayService", "SOFT CENTER gravity: Y constrained from " + originalY + " to " + params.y);
            }
        }
    }

    /**
     * Apply safe boundary constraints to position based on gravity
     */
    private void constrainToSafeBoundaries(WindowManager.LayoutParams params, int overlayWidth, int overlayHeight) {
        int[] bounds = getSafeBoundaries();
        int leftBound = bounds[0];
        int topBound = bounds[1];
        int rightBound = bounds[2];
        int bottomBound = bounds[3];

        if ((windowSetup.getGravity() & Gravity.RIGHT) == Gravity.RIGHT) {
            // Right-based coordinate system
            // params.x is offset from right edge, 0 = right edge, positive = left of right edge
            int originalX = params.x;
            params.x = Math.max(0, Math.min(params.x, rightBound - overlayWidth));
            if (originalX != params.x) {
                Log.d("OverlayService", "RIGHT gravity: X constrained from " + originalX + " to " + params.x);
            }
        } else if ((windowSetup.getGravity() & Gravity.LEFT) == Gravity.LEFT) {
            // Left-based coordinate system
            // params.x is offset from left edge, 0 = left edge, positive = right of left edge
            int originalX = params.x;
            params.x = Math.max(leftBound, Math.min(params.x, rightBound - overlayWidth));
            if (originalX != params.x) {
                Log.d("OverlayService", "LEFT gravity: X constrained from " + originalX + " to " + params.x);
            }
        } else {
            // Center-based coordinate system
            // params.x is offset of window's center from screen's center
            // Ensure window's left edge >= leftBound and right edge <= rightBound
            int originalX = params.x;
            int minX_center_offset = leftBound - (szWindow.x / 2) + (overlayWidth / 2);
            int maxX_center_offset = rightBound - (szWindow.x / 2) - (overlayWidth / 2);
            params.x = Math.max(minX_center_offset, Math.min(params.x, maxX_center_offset));
            if (originalX != params.x) {
                Log.d("OverlayService", "CENTER gravity: X constrained from " + originalX + " to " + params.x +
                      " (min: " + minX_center_offset + ", max: " + maxX_center_offset + ")");
            }
        }

        if ((windowSetup.getGravity() & Gravity.BOTTOM) == Gravity.BOTTOM) {
            // Bottom-based coordinate system
            // params.y is offset from bottom edge, 0 = bottom edge, positive = above bottom edge
            int originalY = params.y;
            params.y = Math.max(0, Math.min(params.y, bottomBound - overlayHeight));
            if (originalY != params.y) {
                Log.d("OverlayService", "BOTTOM gravity: Y constrained from " + originalY + " to " + params.y);
            }
        } else if ((windowSetup.getGravity() & Gravity.TOP) == Gravity.TOP) {
            // Top-based coordinate system
            // params.y is offset from top edge, 0 = top edge, positive = below top edge
            int originalY = params.y;
            params.y = Math.max(topBound, Math.min(params.y, bottomBound - overlayHeight));
            if (originalY != params.y) {
                Log.d("OverlayService", "TOP gravity: Y constrained from " + originalY + " to " + params.y);
            }
        } else {
            // Center-based coordinate system
            // params.y is offset of window's center from screen's center
            // Ensure window's top edge >= topBound and bottom edge <= bottomBound
            int originalY = params.y;
            int minY_center_offset = topBound - (szWindow.y / 2) + (overlayHeight / 2);
            int maxY_center_offset = bottomBound - (szWindow.y / 2) - (overlayHeight / 2);
            params.y = Math.max(minY_center_offset, Math.min(params.y, maxY_center_offset));
            if (originalY != params.y) {
                Log.d("OverlayService", "CENTER gravity: Y constrained from " + originalY + " to " + params.y +
                      " (min: " + minY_center_offset + ", max: " + maxY_center_offset + ")");
            }
        }
    }


    private void clampParamsToScreen(WindowManager.LayoutParams params) {
        int[] bounds = getSafeBoundaries();
        if (fullCoverHeight) {
            // fullCover explicitly includes the status and navigation bars.
            bounds[1] = 0;
            bounds[3] = szWindow.y;
        }
        int width = OverlayBounds.resolveSize(params.width, flutterView.getWidth(), bounds[2] - bounds[0]);
        int height = OverlayBounds.resolveSize(params.height, flutterView.getHeight(), bounds[3] - bounds[1]);
        if (params.width != WindowManager.LayoutParams.WRAP_CONTENT) params.width = width;
        if (params.height != WindowManager.LayoutParams.WRAP_CONTENT) params.height = height;
        int gravity = windowSetup.getGravity();
        int horizontal = (gravity & Gravity.HORIZONTAL_GRAVITY_MASK) == Gravity.RIGHT ? 1
                : (gravity & Gravity.HORIZONTAL_GRAVITY_MASK) == Gravity.LEFT ? -1 : 0;
        int vertical = (gravity & Gravity.VERTICAL_GRAVITY_MASK) == Gravity.BOTTOM ? 1
                : (gravity & Gravity.VERTICAL_GRAVITY_MASK) == Gravity.TOP ? -1 : 0;
        params.x = OverlayBounds.constrainPosition(params.x, width, szWindow.x, bounds[0], bounds[2], horizontal);
        params.y = OverlayBounds.constrainPosition(params.y, height, szWindow.y, bounds[1], bounds[3], vertical);
    }

    private void updateOverlayFlag(MethodChannel.Result result, String flag) {
        if (windowManager != null) {
            windowSetup.setFlag(flag);
            WindowManager.LayoutParams params = (WindowManager.LayoutParams) flutterView.getLayoutParams();
            params.flags = windowSetup.getFlag() | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS |
                    WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN |
                    WindowManager.LayoutParams.FLAG_LAYOUT_INSET_DECOR | WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && windowSetup.getFlag() == clickableFlag) {
                params.alpha = MAXIMUM_OPACITY_ALLOWED_FOR_S_AND_HIGHER;
            } else {
                params.alpha = 1;
            }
            if (!isOverlayWindowVisible) {
                params.alpha = 0f;
                params.flags |= WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                        | WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE;
            }
            petPassParams(params, PetPassThrough.isOn(this)); // [Pet Life 新增]
            windowManager.updateViewLayout(flutterView, params);
            result.success(true);
        } else {
            result.success(false);
        }
    }

    private void resizeOverlay(int width, int height, boolean enableDrag, MethodChannel.Result result) {
        if (windowManager != null) {
            WindowManager.LayoutParams params = (WindowManager.LayoutParams) flutterView.getLayoutParams();
            params.width = (width == -1999 || width == -1) ? -1 : dpToPx(width);
            fullCoverHeight = height == -1999;
            params.height = (height == -1999 || height == -1) ? -1 : dpToPx(height);
            windowSetup.setEnableDrag(enableDrag);
            rememberVisibleDimensions(params);
            if (!isOverlayWindowVisible) {
                params.width = 0;
                params.height = 0;
            } else {
                clampParamsToScreen(params);
            }
            windowManager.updateViewLayout(flutterView, params);
            result.success(true);
        } else {
            result.success(false);
        }
    }

    private void moveOverlay(int x, int y, MethodChannel.Result result) {
        if (windowManager != null) {
            WindowManager.LayoutParams params = (WindowManager.LayoutParams) flutterView.getLayoutParams();
            params.x = (x == -1999 || x == -1) ? -1 : dpToPx(x);
            params.y = dpToPx(y);
            if (isOverlayWindowVisible) clampParamsToScreen(params);
            windowManager.updateViewLayout(flutterView, params);
            if (result != null)
                result.success(true);
        } else {
            if (result != null)
                result.success(false);
        }
    }


    public static Map<String, Double> getCurrentPosition() {
        if (instance != null && instance.flutterView != null) {
            WindowManager.LayoutParams params = (WindowManager.LayoutParams) instance.flutterView.getLayoutParams();
            Map<String, Double> position = new HashMap<>();
            position.put("x", instance.pxToDp(params.x));
            position.put("y", instance.pxToDp(params.y));
            return position;
        }
        return null;
    }

    public static boolean updateOverlay(int x, int y, int width, int height, boolean enableDrag) {
        if (instance != null && instance.flutterView != null && instance.windowManager != null) {
            if (instance.mTrayAnimationTimer != null) {
                instance.mTrayAnimationTimer.cancel();
                instance.mTrayAnimationTimer = null;
            }
            if (instance.mTrayTimerTask != null) {
                instance.mTrayTimerTask.cancel();
                instance.mTrayTimerTask = null;
            }
            WindowManager.LayoutParams params = (WindowManager.LayoutParams) instance.flutterView.getLayoutParams();
            params.x = instance.dpToPx(x);
            params.y = instance.dpToPx(y);
            params.width = (width == -1999 || width == -1) ? -1 : instance.dpToPx(width);
            instance.fullCoverHeight = height == -1999;
            params.height = (height == -1999 || height == -1) ? -1 : instance.dpToPx(height);
            instance.windowSetup.setEnableDrag(enableDrag);
            instance.rememberVisibleDimensions(params);
            if (instance.isOverlayWindowVisible) {
                instance.clampParamsToScreen(params);
            } else {
                params.width = 0;
                params.height = 0;
            }
            instance.windowManager.updateViewLayout(instance.flutterView, params);
            return true;
        }
        return false;
    }

    public static Map<String, Double> getScreenSize() {
        if (instance != null && instance.szWindow.x > 0 && instance.szWindow.y > 0) {
            Map<String, Double> size = new HashMap<>();
            size.put("width", instance.pxToDp(instance.szWindow.x));
            size.put("height", instance.pxToDp(instance.szWindow.y));
            return size;
        }
        return null;
    }

    public static boolean moveOverlay(int x, int y) {
        if (instance != null && instance.flutterView != null) {
            if (instance.windowManager != null) {
                WindowManager.LayoutParams params = (WindowManager.LayoutParams) instance.flutterView.getLayoutParams();
                params.x = (x == -1999 || x == -1) ? -1 : instance.dpToPx(x);
                params.y = instance.dpToPx(y);
                if (instance.isOverlayWindowVisible) instance.clampParamsToScreen(params);
                instance.windowManager.updateViewLayout(instance.flutterView, params);
                return true;
            } else {
                return false;
            }
        } else {
            return false;
        }
    }


    public static boolean setOverlayVisible(boolean visible) {
        if (instance == null || instance.flutterView == null || instance.windowManager == null) {
            return false;
        }
        return instance.applyOverlayVisible(visible);
    }

    private boolean applyOverlayVisible(boolean visible) {
        WindowManager.LayoutParams params = (WindowManager.LayoutParams) flutterView.getLayoutParams();
        if (visible == isOverlayWindowVisible) {
            return true;
        }

        if (!visible) {
            if (mTrayAnimationTimer != null) {
                mTrayAnimationTimer.cancel();
                mTrayAnimationTimer = null;
            }
            if (mTrayTimerTask != null) {
                mTrayTimerTask.cancel();
                mTrayTimerTask = null;
            }
            removeDismissView();
            if (params.width > 0) {
                lastVisibleWidthPx = params.width;
            }
            if (params.height > 0) {
                lastVisibleHeightPx = params.height;
            }
            params.width = 0;
            params.height = 0;
            params.alpha = 0f;
            params.flags = params.flags
                    | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                    | WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE;
            flutterView.setVisibility(View.GONE);
            isOverlayWindowVisible = false;
        } else {
            flutterView.setVisibility(View.VISIBLE);
            params.width = lastVisibleWidthPx != 0
                    ? lastVisibleWidthPx
                    : (windowSetup.getWidth() == -1999 || windowSetup.getWidth() == -1
                    ? windowSetup.getWidth()
                    : dpToPx(windowSetup.getWidth()));
            params.height = lastVisibleHeightPx != 0
                    ? lastVisibleHeightPx
                    : (windowSetup.getHeight() == -1999 || windowSetup.getHeight() == -1
                    ? windowSetup.getHeight()
                    : dpToPx(windowSetup.getHeight()));
            params.flags = windowSetup.getFlag()
                    | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS
                    | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN
                    | WindowManager.LayoutParams.FLAG_LAYOUT_INSET_DECOR
                    | WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && windowSetup.getFlag() == clickableFlag) {
                params.alpha = MAXIMUM_OPACITY_ALLOWED_FOR_S_AND_HIGHER;
            } else {
                params.alpha = 1;
            }
            clampParamsToScreen(params);
            isOverlayWindowVisible = true;
        }

        windowManager.updateViewLayout(flutterView, params);
        return true;
    }

    private void rememberVisibleDimensions(WindowManager.LayoutParams params) {
        if (params.width != 0) {
            lastVisibleWidthPx = params.width;
        }
        if (params.height != 0) {
            lastVisibleHeightPx = params.height;
        }
    }


    @Override
    public void onCreate() {
        int slop = android.view.ViewConfiguration.get(this).getScaledTouchSlop();
        dragSlopSquared = slop * slop;

        // Get the cached FlutterEngine
        FlutterEngine flutterEngine = FlutterEngineCache.getInstance().get(OverlayConstants.CACHED_TAG);

        if (flutterEngine == null) {
            // Handle the error if engine is not found
            Log.e("OverlayService", "Flutter engine not found, hence creating new flutter engine");
            FlutterEngineGroup engineGroup = new FlutterEngineGroup(this);
            DartExecutor.DartEntrypoint entryPoint = new DartExecutor.DartEntrypoint(
                FlutterInjector.instance().flutterLoader().findAppBundlePath(),
                "overlayMain"
            );  // "overlayMain" is custom entry point

            flutterEngine = engineGroup.createAndRunEngine(this, entryPoint);

            // Cache the created FlutterEngine for future use
            FlutterEngineCache.getInstance().put(OverlayConstants.CACHED_TAG, flutterEngine);
        }


        // Create the MethodChannel with the properly initialized FlutterEngine
        if (flutterEngine != null) {
            flutterChannel = new MethodChannel(flutterEngine.getDartExecutor(), OverlayConstants.OVERLAY_TAG);
            overlayMessageChannel = new BasicMessageChannel(flutterEngine.getDartExecutor(), OverlayConstants.MESSENGER_TAG, JSONMessageCodec.INSTANCE);
            setupPetChannels(flutterEngine);
        }

        createNotificationChannel();
        startForegroundWithTypes();
        instance = this;
    }

    /**
     * [Pet Life 修改] 依「目前有授權的權限」決定前景服務類型：
     * 一律 specialUse（懸浮寵物）；有麥克風權限才加 microphone、有相機權限才加 camera。
     * 原版直接 startForeground(id, n)：Android 14 會套用 manifest 宣告的全部類型，
     * 只要有一個權限沒給就丟 SecurityException、整個懸浮視窗起不來。
     */
    private void startForegroundWithTypes() {
        Notification n = buildNotification();
        int id = OverlayConstants.NOTIFICATION_ID;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            int type = 0;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) type |= android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE;
            boolean mic = checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) == android.content.pm.PackageManager.PERMISSION_GRANTED;
            boolean cam = checkSelfPermission(android.Manifest.permission.CAMERA) == android.content.pm.PackageManager.PERMISSION_GRANTED;
            if (mic) type |= android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE;
            if (cam) type |= android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA;
            try {
                if (type != 0) {
                    startForeground(id, n, type);
                } else {
                    startForeground(id, n);
                }
                Log.i("OverlayService", "foreground types=" + type + " mic=" + mic + " cam=" + cam);
                return;
            } catch (Exception e) {
                // 例如從背景啟動時不能要求麥克風／相機類型：退回只用 specialUse
                Log.w("OverlayService", "startForeground with mic/cam failed, fallback: " + e);
            }
            int fallback = Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE ? android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE : 0;
            if (fallback != 0) startForeground(id, n, fallback); else startForeground(id, n);
        } else {
            startForeground(id, n);
        }
    }

    // ===================== [Pet Life 新增] =====================
    // pet_overlay/touch ：每個觸控事件的「螢幕座標」(dp)。Flutter 只拿得到視窗內座標，
    //                     視窗一直在跟著貓移動，用螢幕座標才不會互相干擾。
    // pet_overlay/window：metrics（螢幕／系統列大小）、place（設定視窗位置與大小，dp，不做邊界修正）、
    //                     haptic（觸覺回饋；overlay 沒有 Activity，Flutter 內建的 HapticFeedback 用不了）
    private BasicMessageChannel<Object> petTouch;
    private MethodChannel petWindow;
    private Vibrator petVibrator;

    private void setupPetChannels(FlutterEngine engine) {
        petTouch = new BasicMessageChannel<>(engine.getDartExecutor(), "pet_overlay/touch", StandardMessageCodec.INSTANCE);
        petWindow = new MethodChannel(engine.getDartExecutor(), "pet_overlay/window");
        petWindow.setMethodCallHandler((call, result) -> {
            try {
                switch (call.method) {
                    case "metrics":
                        result.success(petMetrics());
                        break;
                    case "place": {
                        double x = ((Number) call.argument("x")).doubleValue();
                        double y = ((Number) call.argument("y")).doubleValue();
                        double w = ((Number) call.argument("w")).doubleValue();
                        double h = ((Number) call.argument("h")).doubleValue();
                        result.success(petPlace(x, y, w, h));
                        break;
                    }
                    case "haptic":
                        petHaptic((String) call.argument("kind"));
                        result.success(true);
                        break;
                    case "power":
                        result.success(petPower());
                        break;
                    case "passthrough_set":
                        PetPassThrough.set(this, Boolean.TRUE.equals(call.argument("on")));
                        result.success(true);
                        break;
                    default:
                        result.notImplemented();
                }
            } catch (Exception e) {
                Log.w("PetOverlay", "pet_overlay/window " + call.method + " failed: " + e);
                result.error("PET", String.valueOf(e), null);
            }
        });
    }

    // 透明模式：FLAG_NOT_TOUCHABLE 讓觸控穿過視窗。Android 12 起，觸控要穿過「別的 App 的視窗」，
    // 該視窗的不透明度不能超過 0.8（InputManager 的 maximum obscuring opacity），所以同時把 alpha 降到 0.8；
    // 貓看起來稍微淡一點，也剛好提醒「現在摸不到牠」。
    static void petApplyPassThrough() {
        OverlayService s = instance;
        if (s == null || s.flutterView == null || s.windowManager == null) return;
        boolean on = PetPassThrough.isOn(s);
        WindowManager.LayoutParams params = (WindowManager.LayoutParams) s.flutterView.getLayoutParams();
        s.petPassParams(params, on);
        s.windowManager.updateViewLayout(s.flutterView, params);
        if (s.petWindow != null) s.petWindow.invokeMethod("passthrough", on);
        updateNotification();
        Log.i("PetOverlay", "passthrough applied " + on + " flags=0x" + Integer.toHexString(params.flags) + " alpha=" + params.alpha);
    }

    private void petPassParams(WindowManager.LayoutParams params, boolean on) {
        if (!isOverlayWindowVisible) return;
        if (on) {
            params.flags |= WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE;
            params.alpha = Math.min(params.alpha, MAXIMUM_OPACITY_ALLOWED_FOR_S_AND_HIGHER);
        } else {
            boolean base = (windowSetup.getFlag() & WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE) != 0;
            if (!base) params.flags &= ~WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE;
            params.alpha = (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && windowSetup.getFlag() == clickableFlag)
                    ? MAXIMUM_OPACITY_ALLOWED_FOR_S_AND_HIGHER : 1f;
        }
    }

    // 耗電量測：BatteryManager 的瞬間電流（µA）。正負號依廠商而異、充電中沒有意義，
    // 只拿來比較 2D／3D 的相對差異。
    private Map<String, Object> petPower() {
        Map<String, Object> m = new HashMap<>();
        android.os.BatteryManager bm = (android.os.BatteryManager) getSystemService(BATTERY_SERVICE);
        if (bm != null) {
            m.put("currentUa", bm.getIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_CURRENT_NOW));
            m.put("level", bm.getIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_CAPACITY));
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) m.put("charging", bm.isCharging());
        }
        return m;
    }

    private float petDensity() {
        return getResources().getDisplayMetrics().density;
    }

    private Map<String, Object> petMetrics() {
        float d = petDensity();
        int w, h;
        WindowManager wm = (WindowManager) getSystemService(WINDOW_SERVICE);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            android.graphics.Rect b = wm.getCurrentWindowMetrics().getBounds();
            w = b.width();
            h = b.height();
        } else {
            DisplayMetrics dm = new DisplayMetrics();
            wm.getDefaultDisplay().getRealMetrics(dm);
            w = dm.widthPixels;
            h = dm.heightPixels;
        }
        Map<String, Object> m = new HashMap<>();
        m.put("density", (double) d);
        m.put("screenW", w / (double) d);
        m.put("screenH", h / (double) d);
        m.put("statusBar", statusBarHeightPx() / (double) d);
        m.put("navBar", (inPortrait() ? navigationBarHeightPx() : 0) / (double) d);
        m.put("sdk", Build.VERSION.SDK_INT);
        return m;
    }

    private boolean petPlace(double x, double y, double w, double h) {
        if (flutterView == null || windowManager == null) return false;
        float d = petDensity();
        WindowManager.LayoutParams params = (WindowManager.LayoutParams) flutterView.getLayoutParams();
        params.gravity = Gravity.TOP | Gravity.LEFT;
        params.x = (int) Math.round(x * d);
        params.y = (int) Math.round(y * d);
        params.width = Math.max(1, (int) Math.round(w * d));
        params.height = Math.max(1, (int) Math.round(h * d));
        fullCoverHeight = false;
        windowManager.updateViewLayout(flutterView, params);
        return true;
    }

    private void forwardPetTouch(MotionEvent event) {
        if (petTouch == null) return;
        float d = petDensity();
        ArrayList<Object> m = new ArrayList<>();
        m.add(event.getActionMasked());
        m.add((double) (event.getRawX() / d));
        m.add((double) (event.getRawY() / d));
        m.add(event.getEventTime());
        m.add(event.getPointerCount());
        petTouch.send(m);
    }

    /** kind: purr_on（約 25 Hz 的脈動，手指摸著時感覺得到呼嚕）、purr_off、swat、tick */
    private void petHaptic(String kind) {
        if (petVibrator == null) petVibrator = (Vibrator) getSystemService(Context.VIBRATOR_SERVICE);
        Vibrator v = petVibrator;
        if (v == null || !v.hasVibrator() || kind == null) return;
        if (kind.equals("purr_off")) {
            v.cancel();
            return;
        }
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) {
            v.vibrate(kind.equals("swat") ? 40 : 12);
            return;
        }
        switch (kind) {
            case "purr_on": {
                // 20 ms 震、20 ms 停 → 25 Hz；有振幅控制的手機用較弱的振幅
                long[] t = {0, 20, 20};
                int a = v.hasAmplitudeControl() ? 70 : VibrationEffect.DEFAULT_AMPLITUDE;
                int[] amp = {0, a, 0};
                v.vibrate(VibrationEffect.createWaveform(t, amp, 1));
                break;
            }
            case "swat":
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    v.vibrate(VibrationEffect.createPredefined(VibrationEffect.EFFECT_HEAVY_CLICK));
                } else {
                    v.vibrate(VibrationEffect.createOneShot(40, VibrationEffect.DEFAULT_AMPLITUDE));
                }
                break;
            default:
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    v.vibrate(VibrationEffect.createPredefined(VibrationEffect.EFFECT_TICK));
                } else {
                    v.vibrate(VibrationEffect.createOneShot(12, VibrationEffect.DEFAULT_AMPLITUDE));
                }
        }
    }
    // ===================== [Pet Life 新增 結束] =====================

    public static boolean updateNotification() {
        if (instance == null) {
            return false;
        }
        NotificationManager manager = (NotificationManager) instance.getSystemService(Context.NOTIFICATION_SERVICE);
        manager.notify(OverlayConstants.NOTIFICATION_ID, instance.buildNotification());
        return true;
    }

    private Notification buildNotification() {
        Intent notificationIntent = new Intent(this, FlutterOverlayWindowPlugin.class);
        int pendingFlags = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S ?
                PendingIntent.FLAG_IMMUTABLE : PendingIntent.FLAG_UPDATE_CURRENT;
        PendingIntent pendingIntent = PendingIntent.getActivity(this, 0, notificationIntent, pendingFlags);

        // [Pet Life 新增] 通知上的「透明模式」按鈕
        Intent passIntent = new Intent(this, PetPassThroughReceiver.class).setAction(PetPassThrough.ACTION_TOGGLE);
        PendingIntent passPending = PendingIntent.getBroadcast(this, 7, passIntent, pendingFlags | PendingIntent.FLAG_UPDATE_CURRENT);
        String passLabel = PetPassThrough.isOn(this) ? "關閉透明模式" : "透明模式（點擊穿過貓）";

        return new NotificationCompat.Builder(this, OverlayConstants.CHANNEL_ID)
                .addAction(R.drawable.notification_icon, passLabel, passPending)
                .setContentTitle(windowSetup.getOverlayTitle())
                .setContentText(windowSetup.getOverlayContent())
                .setSmallIcon(resolveNotificationIcon())
                .setContentIntent(pendingIntent)
                .setVisibility(windowSetup.getNotificationVisibility())
                .setSilent(true)
                .setOnlyAlertOnce(true)
                .setOngoing(true)
                .setPriority(NotificationCompat.PRIORITY_MIN)
                .setCategory(NotificationCompat.CATEGORY_SERVICE)
                .setShowWhen(false)
                .setSound(null)
                .setVibrate(new long[]{0L})
                .build();
    }

    private int resolveNotificationIcon() {
        String custom = windowSetup.getNotificationIcon();
        if (custom != null && !custom.isEmpty()) {
            int id = getDrawableResourceId("drawable", custom);
            if (id == 0) {
                id = getDrawableResourceId("mipmap", custom);
            }
            if (id != 0) {
                return id;
            }
            Log.w("OverlayService", "Notification icon '" + custom + "' not found in drawable or mipmap, using default");
        }
        int id = getDrawableResourceId("mipmap", "ic_launcher");
        return id != 0 ? id : R.drawable.notification_icon;
    }

    private void createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel serviceChannel = new NotificationChannel(
                    OverlayConstants.CHANNEL_ID,
                    "Foreground Service Channel",
                    NotificationManager.IMPORTANCE_MIN
            );
            serviceChannel.setSound(null, null);
            serviceChannel.enableVibration(false);
            serviceChannel.setVibrationPattern(new long[]{0L});
            serviceChannel.setLockscreenVisibility(Notification.VISIBILITY_SECRET);
            serviceChannel.setShowBadge(false);
            NotificationManager manager = getSystemService(NotificationManager.class);
            assert manager != null;
            manager.createNotificationChannel(serviceChannel);
        }
    }

    private int getDrawableResourceId(String resType, String name) {
        return getApplicationContext().getResources().getIdentifier(name, resType, getApplicationContext().getPackageName());
    }

    private int dpToPx(float dp) {
        if (mDensity == -1) {
            mDensity = mResources.getDisplayMetrics().density;
        }
        return Math.round(dp * mDensity);
    }

    private double pxToDp(int px) {
        if (mDensity == -1) {
            mDensity = mResources.getDisplayMetrics().density;
        }
        return (double) px / mDensity;
    }

    private boolean inPortrait() {
        return mResources.getConfiguration().orientation == Configuration.ORIENTATION_PORTRAIT;
    }

    private void createDismissView() {
        DismissConfig config = windowSetup.getDismissConfig();
        if (config == null || dismissView != null || windowManager == null) return;
        int sizePx = dpToPx(config.size);
        // The window is enlarged to fit the target at activeScale; padding keeps it drawn at sizePx.
        int windowSizePx = Math.round(sizePx * config.activeScale);
        int padding = (windowSizePx - sizePx) / 2;
        dismissView = new ImageView(this);
        dismissView.setScaleType(ImageView.ScaleType.FIT_CENTER);
        dismissView.setPadding(padding, padding, padding, padding);
        Drawable resolved = null;
        if (config.icon != null && !config.icon.isEmpty()) {
            int id = getDrawableResourceId("drawable", config.icon);
            if (id == 0) id = getDrawableResourceId("mipmap", config.icon);
            if (id != 0) resolved = getResources().getDrawable(id, getTheme());
        }
        if (resolved != null) {
            dismissDrawable = null;
            dismissView.setImageDrawable(resolved);
        } else {
            dismissDrawable = new DismissDrawable(config, mResources.getDisplayMetrics().density);
            dismissView.setImageDrawable(dismissDrawable);
        }

        WindowManager.LayoutParams dismissParams = new WindowManager.LayoutParams(
                windowSizePx, windowSizePx,
                Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                        ? WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
                        : WindowManager.LayoutParams.TYPE_PHONE,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                        | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                        | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS
                        | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
                PixelFormat.TRANSLUCENT);
        dismissParams.gravity = Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL;
        dismissParams.y = dpToPx(config.bottomMargin) - padding;
        dismissHovered = false;
        dismissView.setAlpha(0f);
        windowManager.addView(dismissView, dismissParams);
        dismissView.animate().alpha(1f).setDuration(150).start();
    }

    private void removeDismissView() {
        if (dismissView != null && windowManager != null) {
            windowManager.removeView(dismissView);
        }
        dismissView = null;
        dismissDrawable = null;
        dismissHovered = false;
    }

    private void updateDismissHover(MotionEvent event) {
        if (dismissView == null) return;
        boolean hovered = isOverDismissZone(event);
        if (hovered == dismissHovered) return;
        dismissHovered = hovered;
        DismissConfig config = windowSetup.getDismissConfig();
        if (dismissDrawable != null) dismissDrawable.setActive(hovered);
        float scale = hovered ? config.activeScale : 1f;
        dismissView.animate().scaleX(scale).scaleY(scale).setDuration(120).start();
        if (hovered && config.hapticFeedback && flutterView != null) {
            flutterView.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY);
        }
    }

    private boolean isOverDismissZone(MotionEvent event) {
        DismissConfig config = windowSetup.getDismissConfig();
        if (dismissView == null || config == null) return false;
        int sizePx = dpToPx(config.size);
        int centerX = szWindow.x / 2;
        int centerY = szWindow.y - dpToPx(config.bottomMargin) - sizePx / 2;
        return Math.abs(event.getRawX() - centerX) < sizePx
                && Math.abs(event.getRawY() - centerY) < sizePx;
    }

    @SuppressLint("ClickableViewAccessibility")
    @Override
    public boolean onTouch(View view, MotionEvent event) {
        forwardPetTouch(event);
        if (windowManager == null || !isOverlayWindowVisible || !windowSetup.isEnableDrag()) {
            return false;
        }
        WindowManager.LayoutParams params = (WindowManager.LayoutParams) flutterView.getLayoutParams();
        switch (event.getAction()) {
            case MotionEvent.ACTION_DOWN:
                // Cancel any ongoing tray animation to prevent interference
                if (mTrayAnimationTimer != null) {
                    mTrayAnimationTimer.cancel();
                    mTrayAnimationTimer = null;
                }
                if (mTrayTimerTask != null) {
                    mTrayTimerTask.cancel();
                    mTrayTimerTask = null;
                }

                dragging = false;
                lastX = event.getRawX();
                lastY = event.getRawY();
                dragRemainderX = 0f;
                dragRemainderY = 0f;
                return false;
            case MotionEvent.ACTION_MOVE:
                if (!dragging) {
                    float totalDx = event.getRawX() - lastX;
                    float totalDy = event.getRawY() - lastY;
                    if (totalDx * totalDx + totalDy * totalDy < dragSlopSquared) {
                        return false;
                    }
                    // Threshold crossed: begin drag smoothly from current position without a sudden jump
                    dragging = true;
                    lastX = event.getRawX();
                    lastY = event.getRawY();
                    // Cancel the pointer sequence Flutter already started tracking
                    MotionEvent cancel = MotionEvent.obtain(event);
                    cancel.setAction(MotionEvent.ACTION_CANCEL);
                    flutterView.onTouchEvent(cancel);
                    cancel.recycle();
                    return true;
                }
                float dx = event.getRawX() - lastX;
                float dy = event.getRawY() - lastY;
                lastX = event.getRawX();
                lastY = event.getRawY();
                updateOverlayPosition(params, dx, dy);
                dragging = true;
                createDismissView();
                updateDismissHover(event);
                return true;
            // case MotionEvent.ACTION_MOVE:
            //     float dx = event.getRawX() - lastX;
            //     float dy = event.getRawY() - lastY;
            //     if (!dragging && dx * dx + dy * dy < dragSlopSquared) {
            //         return false;
            //     }
            //     updateOverlayPosition(params, dx, dy);
            //     lastX = event.getRawX();
            //     lastY = event.getRawY();
            //     dragging = true;
            //     return true;
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                if (dragging && isOverDismissZone(event)) {
                    removeDismissView();
                    cleanupAndStopSelf();
                    return true;
                }
                removeDismissView();
                lastYPosition = params.y;
                boolean wasDragging = dragging;
                dragging = false;  // Reset dragging state for next touch sequence

                if (wasDragging && !windowSetup.getPositionGravity().equals("none")) {
                    if (windowManager != null) {
                        startTrayAnimation(params);
                    }
                }
                return wasDragging;
        }
        return false;
    }

    private void updateOverlayPosition(WindowManager.LayoutParams params, float dx, float dy) {
        // During dragging, allow free movement but constrain to safe boundaries
        boolean invertX = windowSetup.getGravity() == (Gravity.TOP | Gravity.RIGHT)
                || windowSetup.getGravity() == (Gravity.CENTER | Gravity.RIGHT)
                || windowSetup.getGravity() == (Gravity.BOTTOM | Gravity.RIGHT);
        boolean invertY = windowSetup.getGravity() == (Gravity.BOTTOM | Gravity.LEFT)
                || windowSetup.getGravity() == Gravity.BOTTOM
                || windowSetup.getGravity() == (Gravity.BOTTOM | Gravity.RIGHT);

        // Accumulate float deltas (including leftover fractions from previous frame)
        // to prevent sub-pixel loss when dragging slowly
        float effectiveDx = dx * (invertX ? -1 : 1) + dragRemainderX;
        float effectiveDy = dy * (invertY ? -1 : 1) + dragRemainderY;
        int moveX = (int) effectiveDx;
        int moveY = (int) effectiveDy;
        dragRemainderX = effectiveDx - moveX;
        dragRemainderY = effectiveDy - moveY;

        // Apply movement
        int oldX = params.x;
        int oldY = params.y;
        params.x += moveX;
        params.y += moveY;

        Log.d("OverlayService", "Position after movement - X: " + oldX + " -> " + params.x +
              ", Y: " + oldY + " -> " + params.y);

        // Keep the complete overlay on screen while preserving upstream drag precision.
        clampParamsToScreen(params);

        Log.d("OverlayService", "Position after constraints - X: " + params.x + ", Y: " + params.y);



        if (windowManager != null) {
            windowManager.updateViewLayout(flutterView, params);
        }
    }

    private void startTrayAnimation(WindowManager.LayoutParams params) {
        windowManager.updateViewLayout(flutterView, params);

        if (mTrayAnimationTimer != null) {
            mTrayAnimationTimer.cancel();
            mTrayAnimationTimer = null;
        }

        mTrayTimerTask = new TrayAnimationTimerTask();
        mTrayAnimationTimer = new Timer();
        mTrayAnimationTimer.schedule(mTrayTimerTask, 0, 25);
    }

    private class TrayAnimationTimerTask extends TimerTask {
        int mDestX;
        int mDestY;
        float mAnimationSpeed = 3.0f; // Configurable animation speed
        float mStopThreshold = 2.0f;  // When to stop the animation
        WindowManager.LayoutParams params;

        public TrayAnimationTimerTask() {
            super();
            params = (WindowManager.LayoutParams) flutterView.getLayoutParams();
            mDestY = lastYPosition;

            calculateDestinationX();
        }

        private void calculateDestinationX() {
            // Calculate destination X based on position gravity using safe boundaries
            int leftEdgeX, rightEdgeX;
            int[] bounds = getSafeBoundaries();
            int leftBound = bounds[0];
            int rightBound = bounds[2];
            int overlayWidth = flutterView.getWidth();

            // Calculate safe edge positions based on window gravity coordinate system
            if ((windowSetup.getGravity() & Gravity.RIGHT) == Gravity.RIGHT) {
                // Right-based coordinate system: x=0 is right edge of screen
                rightEdgeX = 0;                          // Right edge
                leftEdgeX = rightBound - overlayWidth;   // Left edge (within safe bounds)
            } else if ((windowSetup.getGravity() & Gravity.LEFT) == Gravity.LEFT) {
                // Left-based coordinate system: x=0 is left edge of screen
                leftEdgeX = leftBound;                   // Left edge (respecting safe area)
                rightEdgeX = rightBound - overlayWidth;  // Right edge (within safe bounds)
            } else {
                // Center-based coordinate system: x=0 is center of screen
                // Calculate positions within safe boundaries
                int screenCenterX = szWindow.x / 2;
                // For left edge: overlay's center should be at leftBound + overlayWidth/2
                leftEdgeX = (leftBound + overlayWidth / 2) - screenCenterX;
                // For right edge: overlay's center should be at rightBound - overlayWidth/2
                rightEdgeX = (rightBound - overlayWidth / 2) - screenCenterX;
            }

            switch (windowSetup.getPositionGravity()) {
                case "auto":
                    // For auto, choose left or right based on current position
                    int currentAbsoluteX;
                    if ((windowSetup.getGravity() & Gravity.RIGHT) == Gravity.RIGHT) {
                        // In right-based system, convert to absolute position
                        currentAbsoluteX = rightBound - params.x - (overlayWidth / 2);
                    } else if ((windowSetup.getGravity() & Gravity.LEFT) == Gravity.LEFT) {
                        // In left-based system, convert to absolute position
                        currentAbsoluteX = params.x + (overlayWidth / 2);
                    } else {
                        // In center-based system, convert params.x (offset from screen center) to absolute position
                        int screenCenterX = szWindow.x / 2;
                        currentAbsoluteX = screenCenterX + params.x;
                    }

                    // Choose left if overlay center is on left half of safe area, right otherwise
                    int safeAreaCenterX = (leftBound + rightBound) / 2;
                    boolean isOnLeftSide = currentAbsoluteX <= safeAreaCenterX;
                    mDestX = isOnLeftSide ? leftEdgeX : rightEdgeX;

                    Log.d("OverlayService", "Auto positioning - currentAbsoluteX: " + currentAbsoluteX +
                          ", safeAreaCenterX: " + safeAreaCenterX + ", isOnLeftSide: " + isOnLeftSide +
                          ", leftEdgeX: " + leftEdgeX + ", rightEdgeX: " + rightEdgeX + ", destX: " + mDestX);
                    break;
                case "left":
                    mDestX = leftEdgeX;
                    break;
                case "right":
                    mDestX = rightEdgeX;
                    break;
                default:
                    mDestX = params.x;
                    mDestY = params.y;
                    break;
            }
        }

        @Override
        public void run() {
            mAnimationHandler.post(() -> {
                if (mTrayTimerTask != this || !isOverlayWindowVisible || windowManager == null || flutterView == null) {
                    cancel();
                    return;
                }
                // Use improved easing function
                params.x = (int)((params.x - mDestX) / mAnimationSpeed) + mDestX;
                params.y = (int)((params.y - mDestY) / mAnimationSpeed) + mDestY;

                // Apply safe boundary constraints during animation to ensure final position is within bounds
                clampParamsToScreen(params);

                if (windowManager != null) {
                    windowManager.updateViewLayout(flutterView, params);
                }

                // Stop when close enough
                if (Math.abs(params.x - mDestX) < mStopThreshold &&
                        Math.abs(params.y - mDestY) < mStopThreshold) {
                    params.x = mDestX;
                    params.y = mDestY;

                    // Final safe boundary check before setting final position
                    clampParamsToScreen(params);

                    if (windowManager != null) {
                        windowManager.updateViewLayout(flutterView, params);
                    }
                    cancel();
                    if (mTrayAnimationTimer != null) {
                        mTrayAnimationTimer.cancel();
                        mTrayAnimationTimer = null;
                    }
                }
            });
        }
    }

    private static class DismissDrawable extends Drawable {
        private final Paint fillPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint borderPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint xPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF rect = new RectF();
        private final DismissConfig config;
        private final float density;
        private final int size;
        private boolean active;

        DismissDrawable(DismissConfig config, float density) {
            this.config = config;
            this.density = density;
            this.size = Math.round(config.size * density);
            fillPaint.setStyle(Paint.Style.FILL);
            borderPaint.setStyle(Paint.Style.STROKE);
            borderPaint.setStrokeWidth(config.borderWidth * density);
            xPaint.setStyle(Paint.Style.STROKE);
            xPaint.setStrokeWidth(config.iconStrokeWidth * density);
            xPaint.setStrokeCap(Paint.Cap.ROUND);
            applyColors();
        }

        void setActive(boolean active) {
            if (this.active == active) return;
            this.active = active;
            applyColors();
            invalidateSelf();
        }

        private void applyColors() {
            fillPaint.setColor(active ? config.activeBackgroundColor : config.backgroundColor);
            borderPaint.setColor(active ? config.activeBorderColor : config.borderColor);
            xPaint.setColor(active ? config.activeIconColor : config.iconColor);
        }

        @Override
        public void draw(Canvas canvas) {
            Rect bounds = getBounds();
            float cx = bounds.exactCenterX();
            float cy = bounds.exactCenterY();
            float half = Math.min(bounds.width(), bounds.height()) / 2f;
            float borderWidth = config.borderWidth * density;
            boolean hasBorder = borderWidth > 0;

            if (DismissConfig.SHAPE_RECTANGLE.equals(config.shape)) {
                float radius = config.borderRadius * density;
                rect.set(cx - half, cy - half, cx + half, cy + half);
                canvas.drawRoundRect(rect, radius, radius, fillPaint);
                if (hasBorder) {
                    float inset = borderWidth / 2f;
                    rect.inset(inset, inset);
                    float innerRadius = Math.max(0f, radius - inset);
                    canvas.drawRoundRect(rect, innerRadius, innerRadius, borderPaint);
                }
            } else {
                canvas.drawCircle(cx, cy, half, fillPaint);
                if (hasBorder) canvas.drawCircle(cx, cy, half - borderWidth / 2f, borderPaint);
            }

            float arm = config.iconSize * density / 2f;
            if (arm > 0) {
                canvas.drawLine(cx - arm, cy - arm, cx + arm, cy + arm, xPaint);
                canvas.drawLine(cx + arm, cy - arm, cx - arm, cy + arm, xPaint);
            }
        }

        @Override
        public void setAlpha(int alpha) {
            fillPaint.setAlpha(alpha);
            borderPaint.setAlpha(alpha);
            xPaint.setAlpha(alpha);
        }

        @Override public void setColorFilter(android.graphics.ColorFilter cf) {}
        @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
        @Override public int getIntrinsicWidth() { return size; }
        @Override public int getIntrinsicHeight() { return size; }
    }

}
