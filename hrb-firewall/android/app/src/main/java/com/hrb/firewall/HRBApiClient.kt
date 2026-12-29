package com.hrb.firewall

import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.time.Instant

data class PendingScreenRequest(
    val sessionId: String,
    val requestedAt: String,
    val requestedBy: String
)

class HRBApiClient(baseUrl: String) {
    private val base: String = validateBaseUrl(baseUrl)

    fun enroll(invite: String, deviceName: String, appVersion: String): String {
        val response = post(
            "/v1/devices/enroll",
            JSONObject()
                .put("enrollment_token", invite)
                .put("display_name", deviceName)
                .put("platform", "android")
                .put("app_version", appVersion),
            null
        )
        return response.getString("device_credential")
    }

    fun heartbeat(deviceCredential: String) {
        post("/v1/device/heartbeat", JSONObject(), deviceCredential)
    }

    fun revokeDevice(deviceCredential: String) {
        post("/v1/device/revoke", JSONObject(), deviceCredential)
    }


    fun fetchFirewallRules(deviceCredential: String): List<String> {
        val response = get("/v1/device/firewall/rules", deviceCredential)
        val domains = response.optJSONArray("domains") ?: JSONArray()
        return (0 until domains.length()).mapNotNull { index ->
            domains.optString(index).takeIf { it.isNotBlank() }
        }
    }


    fun registerScreenConsent(deviceCredential: String, sessionRef: String, expiresAt: Instant) {
        post("/v1/device/screen-consents", JSONObject()
            .put("platform_session_ref", sessionRef)
            .put("expires_at", expiresAt.toString()), deviceCredential)
    }

    fun revokeScreenConsent(deviceCredential: String, sessionRef: String) {
        delete("/v1/device/screen-consents/$sessionRef", deviceCredential)
    }

    fun pendingScreenRequests(deviceCredential: String): List<PendingScreenRequest> {
        val rows = getArray("/v1/device/screen-sessions", deviceCredential)
        return (0 until rows.length()).mapNotNull { index ->
            val row = rows.optJSONObject(index) ?: return@mapNotNull null
            val id = row.optString("session_id")
            if (id.isBlank()) null else PendingScreenRequest(
                sessionId = id,
                requestedAt = row.optString("requested_at"),
                requestedBy = row.optString("requested_by", "Admin")
            )
        }
    }

    fun acceptScreenRequest(deviceCredential: String, sessionId: String) {
        post("/v1/device/screen-sessions/$sessionId/accept", JSONObject(), deviceCredential)
    }

    fun declineScreenRequest(deviceCredential: String, sessionId: String) {
        post("/v1/device/screen-sessions/$sessionId/end", JSONObject(), deviceCredential)
    }

    fun uploadDeepScan(deviceCredential: String, summary: ScanSummary) {
        val findings = JSONArray()
        summary.findings.forEach { finding ->
            val reasons = JSONArray()
            finding.reasons.forEach { reason -> reasons.put(reason) }
            val row = JSONObject()
                .put("package_name", finding.packageName)
                .put("app_label", finding.appLabel.take(160))
                .put("risk", finding.risk)
                .put("reasons", reasons)
            finding.apkSha256?.let { row.put("apk_sha256", it) }
            finding.signerSha256?.let { row.put("signer_sha256", it) }
            findings.put(row)
        }
        val payload = JSONObject()
            .put("scan_type", "deep")
            .put("engine_version", "android-static-0.1.0")
            .put("definition_version", "local-heuristics")
            .put("completed_at", Instant.now().toString())
            .put("findings", findings)
        post("/v1/scans", payload, deviceCredential)
    }


    private fun get(path: String, bearer: String): JSONObject {
        val connection = URL(base + path).openConnection() as HttpURLConnection
        connection.requestMethod = "GET"
        connection.connectTimeout = 10_000
        connection.readTimeout = 10_000
        connection.setRequestProperty("Accept", "application/json")
        connection.setRequestProperty("Authorization", "Bearer $bearer")
        try {
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val body = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            if (code !in 200..299) {
                val detail = runCatching { JSONObject(body).optString("detail") }.getOrDefault("")
                throw IllegalStateException(if (detail.isNotBlank()) detail else "Server error HTTP $code")
            }
            return JSONObject(body)
        } finally {
            connection.disconnect()
        }
    }


    private fun getArray(path: String, bearer: String): JSONArray {
        val connection = URL(base + path).openConnection() as HttpURLConnection
        connection.requestMethod = "GET"
        connection.connectTimeout = 10_000
        connection.readTimeout = 10_000
        connection.setRequestProperty("Accept", "application/json")
        connection.setRequestProperty("Authorization", "Bearer $bearer")
        try {
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val body = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            if (code !in 200..299) {
                val detail = runCatching { JSONObject(body).optString("detail") }.getOrDefault("")
                throw IllegalStateException(if (detail.isNotBlank()) detail else "Server error HTTP $code")
            }
            return JSONArray(body)
        } finally {
            connection.disconnect()
        }
    }

    private fun delete(path: String, bearer: String): JSONObject {
        val connection = URL(base + path).openConnection() as HttpURLConnection
        connection.requestMethod = "DELETE"
        connection.connectTimeout = 10_000
        connection.readTimeout = 10_000
        connection.setRequestProperty("Accept", "application/json")
        connection.setRequestProperty("Authorization", "Bearer $bearer")
        try {
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val body = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            if (code !in 200..299) {
                val detail = runCatching { JSONObject(body).optString("detail") }.getOrDefault("")
                throw IllegalStateException(if (detail.isNotBlank()) detail else "Server error HTTP $code")
            }
            return JSONObject(body)
        } finally {
            connection.disconnect()
        }
    }

    private fun post(path: String, payload: JSONObject, bearer: String?): JSONObject {
        val connection = URL(base + path).openConnection() as HttpURLConnection
        connection.requestMethod = "POST"
        connection.connectTimeout = 10_000
        connection.readTimeout = 20_000
        connection.doOutput = true
        connection.setRequestProperty("Content-Type", "application/json")
        connection.setRequestProperty("Accept", "application/json")
        if (bearer != null) connection.setRequestProperty("Authorization", "Bearer $bearer")
        try {
            connection.outputStream.use { it.write(payload.toString().toByteArray(Charsets.UTF_8)) }
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val body = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            if (code !in 200..299) {
                val detail = runCatching { JSONObject(body).optString("detail") }.getOrDefault("")
                throw IllegalStateException(if (detail.isNotBlank()) detail else "Server error HTTP $code")
            }
            return JSONObject(body)
        } finally {
            connection.disconnect()
        }
    }

    private fun validateBaseUrl(value: String): String {
        val uri = URI(value.trim())
        require(uri.scheme.equals("https", ignoreCase = true)) {
            "HRB Private Server must use HTTPS. Do not send device credentials over plain HTTP."
        }
        require(uri.host != null && uri.userInfo == null && uri.query == null && uri.fragment == null) {
            "Invalid server URL"
        }
        return value.trim().trimEnd('/')
    }
}
