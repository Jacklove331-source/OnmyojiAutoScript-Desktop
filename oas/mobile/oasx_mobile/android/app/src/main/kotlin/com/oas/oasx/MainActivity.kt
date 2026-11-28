package com.oas.oasx

import android.content.Intent
import android.os.Bundle
import android.provider.Settings
import android.util.Log
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import io.flutter.embedding.android.FlutterActivity

/**
 * OASX Mobile 入口。
 *
 * 启动顺序：
 * 1. 初始化 Chaquopy（嵌入 CPython）；
 * 2. 在本进程内起 Python 的本地 HTTP 服务（默认 127.0.0.1:22267），供 Flutter 界面连接；
 * 3. Flutter 端照旧通过 `ApiClient.address` 指向 127.0.0.1 即可复用 OASX 全部界面。
 */
class MainActivity : FlutterActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // 隐藏虚拟屏授权结果需要回到这个 Activity
        HiddenDisplay.currentActivity = this
        VdHostDisplay.application = applicationContext
        // 后台运行：Python 与任务循环跑在 ForegroundService 里，关掉界面也不停
        requestNotificationPermissionIfNeeded()
        OasForegroundService.start(this)
        HiddenCaptureService.start(this)
        autoRequestHiddenDisplay()
    }


    /** 启动后自动申请一次录屏授权：用户点一次「立即开始」后，虚拟屏一直在后台跑。 */
    private fun autoRequestHiddenDisplay() {
        window.decorView.postDelayed({
            try {
                if (HiddenDisplay.currentDisplayId() < 0) {
                    HiddenDisplay.ensure(this)
                }
            } catch (error: Throwable) {
                Log.w(TAG, "auto request hidden display failed", error)
            }
        }, 1500)
    }

    private fun requestNotificationPermissionIfNeeded() {
        if (android.os.Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) !=
            android.content.pm.PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), 1001)
        }
    }

    /** 兼容旧调用：Python 现在由 OasForegroundService 负责启动。 */
    @Suppress("unused")
    private fun startPythonBackend() {
        Thread {
            try {
                if (!Python.isStarted()) {
                    Python.start(AndroidPlatform(applicationContext))
                }
                val py = Python.getInstance()
                val result = py.getModule("oas_mobile.server").callAttr("start", PYTHON_SERVER_PORT)
                Log.i(TAG, "python backend: $result")
            } catch (error: Throwable) {
                Log.e(TAG, "python backend start failed", error)
            }
        }.start()
    }

    /** 供后续 UI 调用：跳系统设置打开无障碍服务。 */
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == HiddenDisplay.REQUEST_CODE) {
            val ok = HiddenDisplay.onActivityResult(resultCode, data)
            Log.i(TAG, "hidden display consent ok=$ok")
        }
    }

    fun openAccessibilitySettings() {
        startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
    }

    companion object {
        private const val TAG = "OasPython"
        const val PYTHON_SERVER_PORT = 22267
    }
}
