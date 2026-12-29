package com.hrb.firewall

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.app.Activity
import android.content.pm.ServiceInfo
import android.content.Context
import android.content.Intent
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.IBinder
import android.util.DisplayMetrics
import android.view.WindowManager
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/** Consent/foreground-service foundation only. Frames are discarded locally; no media is uploaded or persisted. */
class ScreenCaptureService : Service() {
    private var projection: MediaProjection? = null
    private var display: VirtualDisplay? = null
    private var reader: ImageReader? = null
    private val revokeExecutor = Executors.newSingleThreadExecutor()
    private val consentRevoked = AtomicBoolean(false)
    private var serverUrl: String? = null
    private var deviceCredential: String? = null
    private var sessionRef: String? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopCapture()
            return START_NOT_STICKY
        }
        serverUrl = intent?.getStringExtra(EXTRA_SERVER_URL)
        deviceCredential = intent?.getStringExtra(EXTRA_DEVICE_CREDENTIAL)
        sessionRef = intent?.getStringExtra(EXTRA_SESSION_REF)
        val resultCode = intent?.getIntExtra(EXTRA_RESULT_CODE, 0) ?: 0
        val data = if (Build.VERSION.SDK_INT >= 33) {
            intent?.getParcelableExtra(EXTRA_RESULT_DATA, Intent::class.java)
        } else {
            @Suppress("DEPRECATION")
            intent?.getParcelableExtra(EXTRA_RESULT_DATA)
        }
        if (resultCode != Activity.RESULT_OK || data == null) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(NOTIFICATION_ID, buildNotification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
        } else {
            startForeground(NOTIFICATION_ID, buildNotification())
        }
        val manager = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        projection = manager.getMediaProjection(resultCode, data)
        projection?.registerCallback(object : MediaProjection.Callback() {
            override fun onStop() { releaseResources(stopProjection = false) }
        }, null)
        val metrics = DisplayMetrics()
        @Suppress("DEPRECATION")
        (getSystemService(Context.WINDOW_SERVICE) as WindowManager).defaultDisplay.getRealMetrics(metrics)
        reader = ImageReader.newInstance(metrics.widthPixels, metrics.heightPixels, android.graphics.PixelFormat.RGBA_8888, 2)
        reader?.setOnImageAvailableListener({ source -> source.acquireLatestImage()?.close() }, null)
        display = projection?.createVirtualDisplay(
            "HRB-User-Consented-Capture", metrics.widthPixels, metrics.heightPixels,
            metrics.densityDpi, DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
            reader?.surface, null, null
        )
        if (display == null) stopCapture()
        return START_NOT_STICKY
    }

    private fun buildNotification(): Notification {
        val channelId = "hrb_screen_capture"
        val manager = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= 26) {
            manager.createNotificationChannel(NotificationChannel(channelId, "HRB screen sharing", NotificationManager.IMPORTANCE_LOW))
            return Notification.Builder(this, channelId)
                .setContentTitle("HRB Firewall")
                .setContentText("Screen capture active by your permission. No stream is sent in this build.")
                .setSmallIcon(android.R.drawable.ic_menu_view).setOngoing(true).build()
        }
        @Suppress("DEPRECATION")
        return Notification.Builder(this).setContentTitle("HRB Firewall")
            .setContentText("Screen capture is active").setSmallIcon(android.R.drawable.ic_menu_view)
            .setOngoing(true).build()
    }

    private fun stopCapture() = releaseResources(stopProjection = true)

    private fun releaseResources(stopProjection: Boolean) {
        val activeProjection = projection
        projection = null
        display?.release()
        display = null
        reader?.close()
        reader = null
        if (stopProjection) activeProjection?.stop()
        revokeServerConsent()
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun revokeServerConsent() {
        val url = serverUrl
        val credential = deviceCredential
        val reference = sessionRef
        if (url.isNullOrBlank() || credential.isNullOrBlank() || reference.isNullOrBlank()) return
        if (!consentRevoked.compareAndSet(false, true)) return
        revokeExecutor.execute {
            runCatching { HRBApiClient(url).revokeScreenConsent(credential, reference) }
        }
    }

    override fun onDestroy() {
        revokeServerConsent()
        display?.release()
        reader?.close()
        projection?.stop()
        projection = null
        revokeExecutor.shutdown()
        super.onDestroy()
    }

    companion object {
        const val ACTION_STOP = "com.hrb.firewall.STOP_CAPTURE"
        const val EXTRA_RESULT_CODE = "result_code"
        const val EXTRA_RESULT_DATA = "result_data"
        const val EXTRA_SERVER_URL = "server_url"
        const val EXTRA_DEVICE_CREDENTIAL = "device_credential"
        const val EXTRA_SESSION_REF = "session_ref"
        private const val NOTIFICATION_ID = 7301
    }
}
