package com.oas.oasx

import android.content.Context
import android.util.Log
import com.oas.oasx.shizuku.ShizukuShell
import java.io.BufferedReader
import java.io.InputStreamReader

/**
 * 无头虚拟屏宿主（shell uid，app_process 跑 [com.oas.oasx.host.VdHost]）。
 *
 * 优势：屏的 owner 是 shell 进程，**应用切后台也不会停帧**，且主屏完全看不到。
 * overlay 屏会在主屏渲染小窗，MediaProjection 屏后台会停帧，所以这条路才是「真·后台」。
 */
object VdHostDisplay {

    private const val TAG = "VdHostDisplay"
    private const val HOST_CLASS = "com.oas.oasx.host.VdHost"

    /** MainActivity 启动时写入，供 Python 侧调用 start() 时使用。 */
    @Volatile
    var application: Context? = null

    @Volatile
    private var process: Process? = null

    @Volatile
    private var displayId: Int = -1

    @Volatile
    private var lastError: String = ""

    /** 当前 APK 路径（app_process 的 CLASSPATH 指向它即可加载我们的 classes.dex）。 */
    private fun apkPath(context: Context): String {
        return try {
            context.applicationInfo.publicSourceDir ?: context.applicationInfo.sourceDir
        } catch (error: Throwable) {
            lastError = "apkPath failed: ${error.message}"
            ""
        }
    }

    @JvmStatic
    fun isRunning(): Boolean {
        val proc = process ?: return false
        return try {
            // Java 8 的 Process 没有 isAlive，用 exitValue 检测
            proc.exitValue()
            false
        } catch (_: IllegalThreadStateException) {
            true
        }
    }

    @JvmStatic
    fun displayId(): Int = displayId

    @JvmStatic
    fun status(): String = "running=${isRunning()} displayId=$displayId error=$lastError"

    /** 启动宿主并返回 displayId；失败 -1。 */
    @JvmStatic
    fun start(width: Int = 1280, height: Int = 720, dpi: Int = 240): Int {
        val context = application
        if (context == null) {
            lastError = "no application context"
            return -1
        }
        if (isRunning() && displayId >= 0) return displayId
        stop()

        val apk = apkPath(context)
        if (apk.isEmpty()) return -1

        if (!ShizukuShell.isBinderAvailable() || !ShizukuShell.hasPermission()) {
            lastError = "shizuku unavailable"
            return -1
        }

        return try {
            // 关键：MuMu 的 Shizuku 是 root 启动的，newProcess 出来是 uid=0，
            // 而 DisplayManagerService 校验「packageName 必须匹配调用 uid」(root 没有包名) →
            // 用 `su 2000` 把宿主降到 shell uid 再跑。
            val inner = "CLASSPATH=$apk exec app_process /system/bin $HOST_CLASS $width $height $dpi"
            val command = "su 2000 sh -c '$inner'"
            val created = ShizukuShell.startLongRunning(command)
            if (created == null) {
                lastError = "startLongRunning returned null"
                return -1
            }
            process = created

            // 等宿主打印 DISPLAY_ID=<n>
            val reader = BufferedReader(InputStreamReader(created.inputStream))
            val deadline = System.currentTimeMillis() + 15_000
            var parsed = -1
            while (System.currentTimeMillis() < deadline) {
                val line = reader.readLine() ?: break
                Log.i(TAG, "host: $line")
                if (line.startsWith("DISPLAY_ID=")) {
                    parsed = line.removePrefix("DISPLAY_ID=").trim().toIntOrNull() ?: -1
                    break
                }
                if (line.startsWith("HOST_ERROR=")) {
                    lastError = line
                    break
                }
            }
            displayId = parsed
            if (parsed < 0) lastError = lastError.ifEmpty { "no DISPLAY_ID from host" }
            Log.i(TAG, "host display=$parsed err=$lastError")
            parsed
        } catch (error: Throwable) {
            lastError = "start failed: ${error.javaClass.simpleName}: ${error.message}"
            Log.e(TAG, "start host failed", error)
            -1
        }
    }

    /** 从宿主进程的帧服务取一帧 PNG（本地 socket，后台也能取）。 */
    @JvmStatic
    fun capturePng(timeoutMs: Int = 3000): ByteArray? {
        var socket: android.net.LocalSocket? = null
        return try {
            val client = android.net.LocalSocket()
            socket = client
            client.connect(android.net.LocalSocketAddress("oas.vdhost.frame"))
            client.soTimeout = timeoutMs
            val output = client.outputStream
            output.write(byteArrayOf('F'.code.toByte(), 'R'.code.toByte(), 'A'.code.toByte(),
                'M'.code.toByte(), 'E'.code.toByte(), '\n'.code.toByte()))
            output.flush()
            val input = client.inputStream
            val header = ByteArray(4)
            var stage = 0
            while (stage < 4) {
                val count = input.read(header, stage, 4 - stage)
                if (count <= 0) return null
                stage += count
            }
            val length = ((header[0].toInt() and 0xFF) shl 24) or
                ((header[1].toInt() and 0xFF) shl 16) or
                ((header[2].toInt() and 0xFF) shl 8) or
                (header[3].toInt() and 0xFF)
            if (length <= 0 || length > 12 * 1024 * 1024) return null
            val payload = ByteArray(length)
            var filled = 0
            while (filled < length) {
                val count = input.read(payload, filled, length - filled)
                if (count <= 0) return null
                filled += count
            }
            payload
        } catch (error: Throwable) {
            Log.w(TAG, "capturePng failed: " + error.message)
            null
        } finally {
            try {
                socket?.close()
            } catch (_: Throwable) {
            }
        }
    }

    @JvmStatic
    fun stop(): Boolean {
        val proc = process
        process = null
        displayId = -1
        if (proc == null) return true
        return try {
            proc.destroy()
            true
        } catch (error: Throwable) {
            Log.w(TAG, "destroy host failed", error)
            false
        }
    }
}
