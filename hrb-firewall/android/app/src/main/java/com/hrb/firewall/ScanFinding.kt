package com.hrb.firewall

data class ScanFinding(
    val packageName: String,
    val appLabel: String,
    val apkSha256: String?,
    val signerSha256: String?,
    val risk: String,
    val reasons: List<String>,
    val scanStatus: String
)

data class ScanSummary(
    val scanned: Int,
    val readable: Int,
    val highRisk: Int,
    val mediumRisk: Int,
    val findings: List<ScanFinding>
)
