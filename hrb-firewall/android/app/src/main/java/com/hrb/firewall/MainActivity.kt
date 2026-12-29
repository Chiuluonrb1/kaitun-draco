package com.hrb.firewall

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.media.projection.MediaProjectionManager
import android.os.Bundle
import android.os.Build
import android.Manifest
import android.view.Gravity
import android.view.ViewGroup
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import java.util.concurrent.Executors

class MainActivity : Activity() {
    private lateinit var status: TextView
    private val executor = Executors.newSingleThreadExecutor()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQUEST_NOTIFICATIONS)
        }
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(32, 48, 32, 32)
        }
        val title = TextView(this).apply { text = "HRB FIREWALL"; textSize = 26f }
        status = TextView(this).apply {
            text = "Bản thử nghiệm: Deep Scan cục bộ và kiểm tra quyền chia sẻ màn hình."
            textSize = 15f
            setPadding(0, 24, 0, 24)
        }
        val scan = Button(this).apply {
            text = "Quét ứng dụng đã cài"
            setOnClickListener { runDeepScan() }
        }
        val share = Button(this).apply {
            text = "Xin quyền chia sẻ màn hình"
            setOnClickListener {
                val manager = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
                startActivityForResult(manager.createScreenCaptureIntent(), REQUEST_CAPTURE)
            }
        }
        val stop = Button(this).apply {
            text = "Dừng chia sẻ màn hình"
            setOnClickListener {
                startService(Intent(this@MainActivity, ScreenCaptureService::class.java).setAction(ScreenCaptureService.ACTION_STOP))
                status.text = "Đã gửi yêu cầu dừng chia sẻ."
            }
        }
        listOf(title, status, scan, share, stop).forEach { view ->
            layout.addView(view, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = 18
            })
        }
        setContentView(layout)
    }

    private fun runDeepScan() {
        status.text = "Đang kiểm kê và quét tĩnh APK. Có thể mất thời gian..."
        executor.execute {
            val result = runCatching { ApkScanEngine(this).deepScanInstalledApps() }
            runOnUiThread {
                status.text = result.fold(
                    onSuccess = { summary ->
                        "Đã kiểm tra ${summary.scanned} ứng dụng; đọc được APK ${summary.readable}; " +
                            "heuristic mức cao ${summary.highRisk}, mức vừa ${summary.mediumRisk}. " +
                            "Đây không phải kết luận virus; chưa có cloud reputation/signature feed."
                    },
                    onFailure = { "Quét không hoàn tất: ${it.javaClass.simpleName}" }
                )
            }
        }
    }

    @Deprecated("Uses Activity result API for compatibility with a no-dependency Android foundation")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQUEST_CAPTURE) {
            if (resultCode == RESULT_OK && data != null) {
                val service = Intent(this, ScreenCaptureService::class.java).apply {
                    putExtra(ScreenCaptureService.EXTRA_RESULT_CODE, resultCode)
                    putExtra(ScreenCaptureService.EXTRA_RESULT_DATA, data)
                }
                startForegroundService(service)
                status.text = "Quyền hệ thống đã cấp. Phiên thử nghiệm chỉ kiểm tra capture tại máy; chưa truyền hình ảnh tới máy chủ."
            } else {
                status.text = "Không có quyền chia sẻ màn hình. Không có dữ liệu màn hình nào được thu."
            }
        }
    }

    override fun onDestroy() {
        executor.shutdownNow()
        super.onDestroy()
    }

    companion object { private const val REQUEST_CAPTURE = 7302; private const val REQUEST_NOTIFICATIONS = 7303 }
}
