package com.oas.oasx

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.util.Log
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform

/**
 * 让自动化在「后台」常驻的前提下运行，用户前台可以正常用别的 App。
 *
 * 要点（Android 12~15 的约束）：
 *  - 前台服务（foregroundServiceType=dataSync）+ 常驻通知，进程才不会被系统随手杀；
 *  - 唤醒锁只在任务运行期间持有，避免长期耗电；
 *  - 游戏不在前台时**不注入手势**（无障碍手势只作用于当前焦点窗口），由 Python 侧看
 *    `/state` 的 foreground 决定暂停；用户切回游戏即自动继续；
 *  - 独立于 Flutter Activity：关掉界面，Python 服务与任务调度仍在跑。
 */
class OasForegroundService : Service() {

    private var wakeLock: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        instance = this
        startForeground(NOTIFICATION_ID, buildNotification("OASX Mobile 运行中（后台任务）"))
        acquireWakeLock()
        startPython()
        Log.i(TAG, "foreground service created")
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_PAUSE -> {
                paused = true
                updateNotification("OASX Mobile 已暂停（点按继续）")
                Log.i(TAG, "paused by user")
            }
            ACTION_RESUME -> {
                paused = false
                updateNotification("OASX Mobile 运行中（后台任务）")
                Log.i(TAG, "resumed by user")
            }
            ACTION_STOP -> {
                pausePython()
                stopSelf()
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        releaseWakeLock()
        instance = null
        super.onDestroy()
        Log.i(TAG, "foreground service destroyed")
    }

    // ---------------------------------------------------------------- python

    private fun startPython() {
        Thread {
            try {
                if (!Python.isStarted()) {
                    Python.start(AndroidPlatform(applicationContext))
                }
                val result = Python.getInstance()
                    .getModule("oas_mobile.server")
                    .callAttr("start", PORT)
                running = true
                pythonState = result.toString()
                Log.i(TAG, "python backend: $result")
            } catch (error: Throwable) {
                pythonState = "error: ${error.message}"
                Log.e(TAG, "python backend start failed", error)
            }
        }.start()
    }

    private fun pausePython() {
        try {
            if (Python.isStarted()) {
                Python.getInstance().getModule("oas_mobile.server").callAttr("stop")
            }
        } catch (error: Throwable) {
            Log.w(TAG, "python stop failed", error)
        }
        running = false
    }

    // ---------------------------------------------------------------- notification

    private fun buildNotification(text: String): Notification {
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                CHANNEL_ID, "OASX 后台运行", NotificationManager.IMPORTANCE_LOW
            ).apply { description = "自动化任务在后台运行时的状态提示（低打扰）" }
            manager.createNotificationChannel(channel)
        }
        val openApp = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val stopIntent = PendingIntent.getService(
            this, 1, Intent(this, OasForegroundService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        return builder
            .setContentTitle("OASX Mobile")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.stat_notify_sync_noanim)
            .setOngoing(true)
            .setContentIntent(openApp)
            .addAction(Notification.Action.Builder(null, "停止", stopIntent).build())
            .build()
    }

    private fun updateNotification(text: String) {
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.notify(NOTIFICATION_ID, buildNotification(text))
    }

    // ---------------------------------------------------------------- power

    private fun acquireWakeLock() {
        if (wakeLock != null) return
        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "OASX:automation").apply {
            setReferenceCounted(false)
            acquire(60 * 60 * 1000L)  // 最长 1 小时，避免忘记释放把电耗光
        }
    }

    private fun releaseWakeLock() {
        wakeLock?.let {
            if (it.isHeld) it.release()
        }
        wakeLock = null
    }

    companion object {
        private const val TAG = "OasForeground"
        private const val CHANNEL_ID = "oasx_background"
        private const val NOTIFICATION_ID = 1001
        const val PORT = 22267
        const val ACTION_PAUSE = "com.oas.oasx.PAUSE"
        const val ACTION_RESUME = "com.oas.oasx.RESUME"
        const val ACTION_STOP = "com.oas.oasx.STOP"

        @Volatile
        var instance: OasForegroundService? = null
            private set

        // 注意：companion 的 var 不加 @JvmStatic 时只有 Companion.getXxx()，
        // Python(Chaquopy) 调 OasForegroundService.getPaused() 会失败 → 必须加。
        @JvmStatic
        @Volatile
        var paused: Boolean = false

        @JvmStatic
        @Volatile
        var running: Boolean = false
            private set

        @JvmStatic
        @Volatile
        var pythonState: String = "not started"

        @JvmStatic
        fun isRunning(): Boolean = instance != null

        /** Flutter/通知栏按钮用：暂停或恢复后台任务。 */
        @JvmStatic
        fun updatePaused(value: Boolean) {
            val service = instance ?: return
            service.onStartCommand(
                Intent(service, OasForegroundService::class.java).apply {
                    action = if (value) ACTION_PAUSE else ACTION_RESUME
                }, 0, 0
            )
        }

        @JvmStatic
        fun start(context: Context) {
            val intent = Intent(context, OasForegroundService::class.java)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }
    }
}
