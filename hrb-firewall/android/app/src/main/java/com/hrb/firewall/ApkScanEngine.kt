package com.hrb.firewall

import android.content.Context
import android.content.pm.ApplicationInfo
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.IOException
import java.security.MessageDigest

/** Local inventory/static heuristic scanner; it does not claim malware certainty. */
class ApkScanEngine(private val context: Context) {
    private val suspiciousPermissions = setOf(
        "android.permission.READ_SMS", "android.permission.RECEIVE_SMS",
        "android.permission.SEND_SMS", "android.permission.READ_CALL_LOG",
        "android.permission.WRITE_CALL_LOG", "android.permission.RECORD_AUDIO",
        "android.permission.CAMERA", "android.permission.READ_CONTACTS",
        "android.permission.REQUEST_INSTALL_PACKAGES", "android.permission.SYSTEM_ALERT_WINDOW",
        "android.permission.BIND_ACCESSIBILITY_SERVICE"
    )

    @Suppress("DEPRECATION")
    fun deepScanInstalledApps(): ScanSummary {
        val flags = PackageManager.GET_PERMISSIONS or
            if (Build.VERSION.SDK_INT >= 28) PackageManager.GET_SIGNING_CERTIFICATES else 0
        val packages = context.packageManager.getInstalledPackages(flags)
        val findings = packages.map { inspect(it) }
        return ScanSummary(
            scanned = findings.size,
            readable = findings.count { it.scanStatus == "scanned" },
            highRisk = findings.count { it.risk == "high" },
            mediumRisk = findings.count { it.risk == "medium" },
            findings = findings
        )
    }


    @Suppress("DEPRECATION")
    fun scanApkUri(uri: Uri): ScanFinding {
        val temporaryApk = File.createTempFile("hrb-selected-", ".apk", context.cacheDir)
        try {
            val input = context.contentResolver.openInputStream(uri)
                ?: throw IOException("Không mở được file do người dùng chọn")
            input.use { source ->
                FileOutputStream(temporaryApk).use { output ->
                    val buffer = ByteArray(64 * 1024)
                    var total = 0L
                    while (true) {
                        val count = source.read(buffer)
                        if (count < 0) break
                        total += count
                        if (total > MAX_SELECTED_APK_BYTES) {
                            throw IOException("APK vượt giới hạn quét 200 MB")
                        }
                        output.write(buffer, 0, count)
                    }
                }
            }
            val hash = sha256(temporaryApk)
            val flags = PackageManager.GET_PERMISSIONS or
                if (Build.VERSION.SDK_INT >= 28) PackageManager.GET_SIGNING_CERTIFICATES else 0
            val info = context.packageManager.getPackageArchiveInfo(temporaryApk.absolutePath, flags)
                ?: return ScanFinding(
                    packageName = "user-selected-apk",
                    appLabel = "User-selected APK",
                    apkSha256 = hash,
                    signerSha256 = null,
                    risk = "unknown",
                    reasons = listOf("APK manifest could not be parsed; hash only, no malware verdict"),
                    scanStatus = "partial"
                )
            info.applicationInfo?.let {
                it.sourceDir = temporaryApk.absolutePath
                it.publicSourceDir = temporaryApk.absolutePath
            }
            val finding = inspect(info)
            return if (finding.apkSha256 == null) finding.copy(apkSha256 = hash) else finding
        } finally {
            temporaryApk.delete()
        }
    }

    private fun inspect(info: PackageInfo): ScanFinding {
        val appInfo = info.applicationInfo
        if (appInfo == null) {
            return ScanFinding(
                packageName = info.packageName,
                appLabel = info.packageName,
                apkSha256 = null,
                signerSha256 = null,
                risk = "unknown",
                reasons = listOf("Package metadata does not include application details"),
                scanStatus = "partial"
            )
        }
        val label = runCatching { context.packageManager.getApplicationLabel(appInfo).toString() }
            .getOrDefault(info.packageName)
        val reasons = mutableListOf<String>()
        val isSystem = appInfo.flags and ApplicationInfo.FLAG_SYSTEM != 0
        val requested = info.requestedPermissions?.toSet().orEmpty()
        val sensitive = requested.intersect(suspiciousPermissions)
        if (sensitive.size >= 5) reasons += "Requests many sensitive permissions (${sensitive.size})"
        if ("android.permission.REQUEST_INSTALL_PACKAGES" in sensitive) reasons += "Can request installation of other packages"
        if ("android.permission.SYSTEM_ALERT_WINDOW" in sensitive) reasons += "Requests display-over-other-apps capability"
        if ("android.permission.RECORD_AUDIO" in sensitive && "android.permission.CAMERA" in sensitive) {
            reasons += "Requests both microphone and camera"
        }
        val apk = appInfo.sourceDir?.let(::File)
        val apkHash = apk?.takeIf { it.isFile && it.canRead() }?.let { sha256(it) }
        val signerHash = if (Build.VERSION.SDK_INT >= 28) {
            info.signingInfo?.apkContentsSigners?.firstOrNull()?.toByteArray()?.let(::sha256)
        } else null
        if (apkHash == null) reasons += "APK file is not readable by HRB under Android sandbox rules"
        val risk = when {
            reasons.size >= 3 -> "high"
            reasons.isNotEmpty() -> "medium"
            else -> "low"
        }
        return ScanFinding(
            packageName = info.packageName,
            appLabel = label,
            apkSha256 = apkHash,
            signerSha256 = signerHash,
            risk = if (isSystem && risk == "high") "medium" else risk,
            reasons = reasons,
            scanStatus = if (apkHash != null) "scanned" else "partial"
        )
    }

    private fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        FileInputStream(file).use { input ->
            val buffer = ByteArray(64 * 1024)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                digest.update(buffer, 0, count)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    companion object { private const val MAX_SELECTED_APK_BYTES = 200L * 1024 * 1024 }\n\n    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
}
