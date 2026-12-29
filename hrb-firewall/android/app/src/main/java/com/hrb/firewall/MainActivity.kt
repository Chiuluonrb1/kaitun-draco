package com.hrb.firewall

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.media.projection.MediaProjectionManager
import android.net.VpnService
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.Manifest
import android.view.Gravity
import android.view.ViewGroup
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import java.util.UUID
import java.time.Instant
import java.util.concurrent.Executors

class MainActivity : Activity() {
    private lateinit var status: TextView
    private lateinit var serverUrl: EditText
    private lateinit var inviteCode: EditText
    private lateinit var deviceName: EditText
    private lateinit var blockedDomains: EditText
    private lateinit var revokeDeviceButton: Button
    private lateinit var uploadScanResults: CheckBox
    private var pendingBlockedDomains: ArrayList<String> = arrayListOf()
    private val executor = Executors.newSingleThreadExecutor()
    private val tokenStore by lazy { SecureTokenStore(this) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQUEST_NOTIFICATIONS)
        }

        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(28, 40, 28, 28)
        }
        val title = TextView(this).apply { text = "HRB FIREWALL"; textSize = 26f }
        status = TextView(this).apply {
            text = "Deep Scan kiểm tra metadata, quyền và hash APK. Không gửi file gốc; gửi hash/kết quả chỉ khi bạn bật tùy chọn bên dưới."
            textSize = 14f
            setPadding(0, 20, 0, 20)
        }
        serverUrl = field("HRB Server URL (HTTPS)", "https://")
        deviceName = field("Tên thiết bị", Build.MODEL ?: "Android device")
        inviteCode = field("Mã đăng ký một lần", "")
        blockedDomains = field("Tên miền cần chặn, cách nhau bằng dấu phẩy", "")
        uploadScanResults = CheckBox(this).apply {
            text = "Cho phép gửi hash và kết quả Deep Scan về HRB Server"
            isChecked = false
        }
        val enroll = Button(this).apply {
            text = "Đăng ký thiết bị với HRB Server"
            setOnClickListener { enrollDevice() }
        }
        revokeDeviceButton = Button(this).apply {
            text = "Ngắt liên kết và thu hồi thiết bị"
            isEnabled = tokenStore.read() != null
            setOnClickListener { confirmDeviceRevocation() }
        }
        val scan = Button(this).apply {
            text = "Deep Scan ứng dụng đã cài và gửi kết quả"
            setOnClickListener { runDeepScan() }
        }
        val scanApk = Button(this).apply {
            text = "Deep Scan APK do bạn chọn"
            setOnClickListener {
                val picker = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "application/vnd.android.package-archive"
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
                startActivityForResult(picker, REQUEST_APK_PICKER)
            }
        }
        val startDns = Button(this).apply {
            text = "Bật DNS Firewall"
            setOnClickListener { requestDnsVpn() }
        }
        val stopDns = Button(this).apply {
            text = "Tắt DNS Firewall"
            setOnClickListener {
                startService(Intent(this@MainActivity, DnsVpnService::class.java).setAction(DnsVpnService.ACTION_STOP))
                status.text = "Đã gửi yêu cầu tắt DNS Firewall."
            }
        }
        val share = Button(this).apply {
            text = "Kiểm tra quyền MediaProjection (chưa truyền video)"
            setOnClickListener {
                val manager = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
                startActivityForResult(manager.createScreenCaptureIntent(), REQUEST_CAPTURE)
            }
        }
        val checkScreenRequests = Button(this).apply {
            text = "Kiểm tra yêu cầu xem màn hình"
            setOnClickListener { checkPendingScreenRequests() }
        }
        val stop = Button(this).apply {
            text = "Dừng chia sẻ màn hình"
            setOnClickListener {
                startService(Intent(this@MainActivity, ScreenCaptureService::class.java).setAction(ScreenCaptureService.ACTION_STOP))
                status.text = "Đã gửi yêu cầu dừng chia sẻ."
            }
        }
        listOf(title, status, serverUrl, deviceName, inviteCode, enroll, revokeDeviceButton, uploadScanResults, scan, scanApk, blockedDomains, startDns, stopDns, share, checkScreenRequests, stop).forEach { view ->
            layout.addView(view, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = 14
            })
        }
        setContentView(ScrollView(this).apply { addView(layout) })

        val savedCredential = tokenStore.read()
        if (savedCredential != null) {
            status.text = "Đã có thông tin đăng ký an toàn trên máy. Nhập URL HRB Server rồi ứng dụng sẽ kiểm tra kết nối."
        }
    }

    private fun field(hintText: String, initial: String): EditText =
        EditText(this).apply {
            hint = hintText
            setText(initial)
            textSize = 14f
            setSingleLine(true)
        }


    private fun requestDnsVpn() {
        pendingBlockedDomains = ArrayList(
            blockedDomains.text.toString().split(",")
                .map { it.trim().trimEnd('.').lowercase() }
                .filter { it.isNotBlank() }
        )
        if (pendingBlockedDomains.isEmpty() && tokenStore.read() == null) {
            status.text = "Nhập ít nhất một tên miền hoặc đăng ký thiết bị để tải luật từ HRB Server."
            return
        }
        val permissionIntent = VpnService.prepare(this)
        if (permissionIntent != null) {
            startActivityForResult(permissionIntent, REQUEST_VPN)
        } else {
            launchDnsVpn()
        }
    }

    private fun launchDnsVpn() {
        val credential = tokenStore.read()
        val intent = Intent(this, DnsVpnService::class.java).apply {
            action = DnsVpnService.ACTION_START
            putStringArrayListExtra(DnsVpnService.EXTRA_BLOCKED_DOMAINS, pendingBlockedDomains)
            putExtra(DnsVpnService.EXTRA_SERVER_URL, serverUrl.text.toString().trim())
            if (credential != null) putExtra(DnsVpnService.EXTRA_DEVICE_CREDENTIAL, credential)
        }
        startForegroundService(intent)
        status.text = if (credential != null) {
            "Đang bật DNS Firewall với luật cục bộ và luật từ HRB Server. Chỉ DNS được lọc; lưu lượng IP khác không đi qua VPN."
        } else {
            "Đang bật DNS Firewall với luật cục bộ. Chỉ DNS được lọc; lưu lượng IP khác không đi qua VPN."
        }
    }

    private fun enrollDevice() {
        val url = serverUrl.text.toString().trim()
        val invite = inviteCode.text.toString().trim()
        val name = deviceName.text.toString().trim()
        if (invite.isBlank() || name.isBlank()) {
            status.text = "Nhập URL máy chủ, tên thiết bị và mã đăng ký."
            return
        }
        status.text = "Đang đăng ký thiết bị..."
        executor.execute {
            val result = runCatching {
                val api = HRBApiClient(url)
                val credential = api.enroll(invite, name, APP_VERSION)
                tokenStore.save(credential)
                api.heartbeat(credential)
            }
            runOnUiThread {
                revokeDeviceButton.isEnabled = tokenStore.read() != null
                status.text = result.fold(
                    onSuccess = { "Đăng ký thành công. Khóa thiết bị đã lưu mã hóa bằng Android Keystore." },
                    onFailure = { "Đăng ký thất bại: ${it.message ?: it.javaClass.simpleName}" }
                )
            }
        }
    }



    private fun confirmDeviceRevocation() {
        val credential = tokenStore.read() ?: return
        AlertDialog.Builder(this)
            .setTitle("Ngắt liên kết HRB?")
            .setMessage("Máy chủ sẽ thu hồi thiết bị, hủy consent và kết thúc các phiên đang hoạt động.")
            .setNegativeButton("Hủy", null)
            .setPositiveButton("Ngắt liên kết") { _, _ ->
                val url = serverUrl.text.toString().trim()
                status.text = "Đang thu hồi thiết bị..."
                executor.execute {
                    val result = runCatching { HRBApiClient(url).revokeDevice(credential) }
                    if (result.isSuccess) tokenStore.clear()
                    runOnUiThread {
                        revokeDeviceButton.isEnabled = tokenStore.read() != null
                        status.text = result.fold(
                            onSuccess = { "Đã thu hồi thiết bị trên HRB Server và xóa khóa cục bộ." },
                            onFailure = { "Không thể thu hồi: ${it.message ?: it.javaClass.simpleName}" }
                        )
                    }
                }
            }
            .show()
    }

    private fun scanSelectedApk(uri: Uri) {
        val credential = tokenStore.read()
        val upload = uploadScanResults.isChecked
        val url = serverUrl.text.toString().trim()
        status.text = "Đang sao chép APK tạm thời để quét. File sẽ bị xóa khỏi cache sau khi hoàn tất."
        executor.execute {
            val result = runCatching {
                val finding = ApkScanEngine(this).scanApkUri(uri)
                val summary = ScanSummary(
                    scanned = 1,
                    readable = if (finding.apkSha256 != null) 1 else 0,
                    highRisk = if (finding.risk == "high") 1 else 0,
                    mediumRisk = if (finding.risk == "medium") 1 else 0,
                    findings = listOf(finding)
                )
                if (credential != null && upload) HRBApiClient(url).uploadDeepScan(credential, summary)
                finding
            }
            runOnUiThread {
                status.text = result.fold(
                    onSuccess = { finding ->
                        val sent = when {
                            credential == null -> "Chưa đăng ký HRB Server; kết quả chỉ ở máy."
                            !upload -> "Bạn chưa bật tùy chọn gửi; kết quả chỉ ở máy."
                            else -> "Đã gửi hash/kết quả về HRB Server."
                        }
                        "APK: ${finding.appLabel} · mức ${finding.risk}. ${finding.reasons.joinToString("; ")}. ${sent}"
                    },
                    onFailure = { "Không thể quét APK: ${it.message ?: it.javaClass.simpleName}" }
                )
            }
        }
    }


    private fun startLocalCapture(
        resultCode: Int,
        data: Intent,
        server: String?,
        credential: String?,
        sessionRef: String?
    ) {
        val service = Intent(this, ScreenCaptureService::class.java).apply {
            putExtra(ScreenCaptureService.EXTRA_RESULT_CODE, resultCode)
            putExtra(ScreenCaptureService.EXTRA_RESULT_DATA, data)
            putExtra(ScreenCaptureService.EXTRA_SERVER_URL, server)
            putExtra(ScreenCaptureService.EXTRA_DEVICE_CREDENTIAL, credential)
            putExtra(ScreenCaptureService.EXTRA_SESSION_REF, sessionRef)
        }
        startForegroundService(service)
    }

    private fun checkPendingScreenRequests() {
        val credential = tokenStore.read()
        if (credential == null) {
            status.text = "Thiết bị chưa đăng ký với HRB Server."
            return
        }
        val url = serverUrl.text.toString().trim()
        status.text = "Đang kiểm tra yêu cầu xem màn hình..."
        executor.execute {
            val result = runCatching { HRBApiClient(url).pendingScreenRequests(credential) }
            runOnUiThread {
                result.fold(
                    onSuccess = { requests ->
                        if (requests.isEmpty()) {
                            status.text = "Không có yêu cầu xem màn hình đang chờ."
                        } else {
                            val labels = requests.map { request -> "${request.requestedBy} • ${request.requestedAt}" }.toTypedArray()
                            AlertDialog.Builder(this)
                                .setTitle("Yêu cầu xem màn hình")
                                .setItems(labels) { _, index ->
                                    val selected = requests[index].sessionId
                                    AlertDialog.Builder(this)
                                        .setTitle("Chấp nhận phiên xem?")
                                        .setMessage("Chỉ chấp nhận nếu bạn biết và tin cậy quản trị viên đã yêu cầu. Bản hiện tại chưa truyền video.")
                                        .setNegativeButton("Từ chối") { _, _ ->
                                            executor.execute {
                                                val declined = runCatching { HRBApiClient(url).declineScreenRequest(credential, selected) }
                                                runOnUiThread {
                                                    status.text = declined.fold(
                                                        onSuccess = { "Đã từ chối và kết thúc yêu cầu xem màn hình." },
                                                        onFailure = { "Không thể từ chối yêu cầu: ${it.message}" }
                                                    )
                                                }
                                            }
                                        }
                                        .setPositiveButton("Chấp nhận") { _, _ ->
                                            executor.execute {
                                                val accepted = runCatching { HRBApiClient(url).acceptScreenRequest(credential, selected) }
                                                runOnUiThread {
                                                    status.text = accepted.fold(
                                                        onSuccess = { "Đã chấp nhận yêu cầu. Phiên mới chỉ bật control-plane; chưa có video trực tiếp." },
                                                        onFailure = { "Không thể chấp nhận: ${it.message}" }
                                                    )
                                                }
                                            }
                                        }
                                        .show()
                                }
                                .setNegativeButton("Đóng", null)
                                .show()
                        }
                    },
                    onFailure = { status.text = "Không kiểm tra được yêu cầu: ${it.message}" }
                )
            }
        }
    }

    private fun runDeepScan() {
        val credential = tokenStore.read()
        val upload = uploadScanResults.isChecked
        val url = serverUrl.text.toString().trim()
        status.text = "Đang kiểm kê và quét tĩnh APK. Có thể mất thời gian..."
        executor.execute {
            val result = runCatching {
                val summary = ApkScanEngine(this).deepScanInstalledApps()
                if (credential != null && upload) {
                    HRBApiClient(url).uploadDeepScan(credential, summary)
                }
                summary
            }
            runOnUiThread {
                status.text = result.fold(
                    onSuccess = { summary ->
                        val sent = when {
                            credential == null -> "Chưa đăng ký máy chủ; kết quả chỉ xử lý cục bộ."
                            !upload -> "Bạn chưa bật tùy chọn gửi; kết quả chỉ ở máy."
                            else -> "Kết quả đã gửi về HRB Server."
                        }
                        val flagged = summary.findings
                            .filter { it.risk == "high" || it.risk == "medium" }
                            .take(5)
                            .joinToString("\n") { finding ->
                                "• [${finding.risk.uppercase()}] ${finding.appLabel}: ${finding.reasons.take(3).joinToString("; ")}"
                            }
                        "Đã kiểm tra ${summary.scanned} ứng dụng; đọc được APK ${summary.readable}; " +
                            "heuristic mức cao ${summary.highRisk}, mức vừa ${summary.mediumRisk}.\n" +
                            (if (flagged.isBlank()) "Không có mục bị heuristic gắn cờ." else "Mục cần xem lại:\n" + flagged) +
                            "\n${sent} Đây không phải kết luận virus; chưa có cloud reputation/signature feed."
                    },
                    onFailure = { "Quét hoặc gửi kết quả không hoàn tất: ${it.message ?: it.javaClass.simpleName}" }
                )
            }
        }
    }

    @Deprecated("Uses Activity result API for compatibility with a no-dependency Android foundation")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQUEST_APK_PICKER) {
            if (resultCode == RESULT_OK) data?.data?.let(::scanSelectedApk)
            return
        }
        if (requestCode == REQUEST_VPN) {
            if (resultCode == RESULT_OK) launchDnsVpn()
            else status.text = "Bạn chưa cấp quyền VPN. DNS Firewall chưa được bật."
            return
        }
        if (requestCode == REQUEST_CAPTURE) {
            if (resultCode == RESULT_OK && data != null) {
                val credential = tokenStore.read()
                val url = serverUrl.text.toString().trim()
                if (credential == null) {
                    startLocalCapture(resultCode, data, null, null, null)
                    status.text = "OS đã cấp quyền. Capture chỉ chạy tại máy; chưa đăng ký consent máy chủ và không truyền video."
                } else {
                    val sessionRef = UUID.randomUUID().toString()
                    val expiry = Instant.now().plusSeconds(600)
                    status.text = "Đang đăng ký consent màn hình với HRB Server..."
                    executor.execute {
                        val registered = runCatching {
                            HRBApiClient(url).registerScreenConsent(credential, sessionRef, expiry)
                        }
                        runOnUiThread {
                            registered.fold(
                                onSuccess = {
                                    startLocalCapture(resultCode, data, url, credential, sessionRef)
                                    status.text = "Đã đăng ký consent 10 phút. Capture hiện chỉ kiểm tra tại máy; chưa truyền video."
                                },
                                onFailure = {
                                    status.text = "Không đăng ký được consent máy chủ; capture không khởi động: ${it.message}"
                                }
                            )
                        }
                    }
                }
            } else {
                status.text = "Không có quyền chia sẻ màn hình. Không có dữ liệu màn hình nào được thu."
            }
        }
    }

    override fun onDestroy() {
        executor.shutdownNow()
        super.onDestroy()
    }

    companion object {
        private const val REQUEST_CAPTURE = 7302
        private const val REQUEST_NOTIFICATIONS = 7303
        private const val REQUEST_VPN = 7305
        private const val REQUEST_APK_PICKER = 7306
        private const val APP_VERSION = "0.1.0"
    }
}
