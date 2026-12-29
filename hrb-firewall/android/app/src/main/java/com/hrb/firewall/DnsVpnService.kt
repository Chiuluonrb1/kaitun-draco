package com.hrb.firewall

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.net.VpnService
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.ParcelFileDescriptor
import java.io.FileInputStream
import java.io.FileOutputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * DNS-only VPN: routes only the synthetic DNS server through TUN.
 * Other IP traffic is not routed into this VPN and remains untouched.
 */
class DnsVpnService : VpnService() {
    private val running = AtomicBoolean(false)
    private val executor = Executors.newSingleThreadExecutor()
    private val networkExecutor = Executors.newSingleThreadExecutor()
    private var tun: ParcelFileDescriptor? = null
    @Volatile private var blockedDomains: Set<String> = emptySet()
    @Volatile private var stopRequested = false

    override fun onBind(intent: Intent?) = super.onBind(intent)

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopRequested = true
            stopDnsVpn()
            return START_NOT_STICKY
        }
        stopRequested = false
        val domains = intent?.getStringArrayListExtra(EXTRA_BLOCKED_DOMAINS).orEmpty()
        val localDomains = domains.map { it.trim().trimEnd('.').lowercase() }
            .filter { it.isNotBlank() && it.length <= 253 && it.contains('.') }
        blockedDomains = localDomains.toSet()
        val serverUrl = intent?.getStringExtra(EXTRA_SERVER_URL)
        val deviceCredential = intent?.getStringExtra(EXTRA_DEVICE_CREDENTIAL)
        startAsForeground()
        if (!serverUrl.isNullOrBlank() && !deviceCredential.isNullOrBlank()) {
            networkExecutor.execute {
                val remoteRules = runCatching { HRBApiClient(serverUrl).fetchFirewallRules(deviceCredential) }
                    .getOrDefault(emptyList())
                if (!stopRequested) {
                    blockedDomains = (localDomains + remoteRules)
                        .map { it.trim().trimEnd('.').lowercase() }
                        .filter { it.isNotBlank() && it.length <= 253 && it.contains('.') }
                        .toSet()
                    startDnsVpn()
                }
            }
        } else {
            startDnsVpn()
        }
        return START_NOT_STICKY
    }

    private fun startAsForeground() {
        val channelId = "hrb_dns_firewall"
        val manager = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= 26) {
            manager.createNotificationChannel(NotificationChannel(channelId, "HRB DNS Firewall", NotificationManager.IMPORTANCE_LOW))
        }
        val notification = if (Build.VERSION.SDK_INT >= 26) {
            Notification.Builder(this, channelId)
                .setContentTitle("HRB DNS Firewall")
                .setContentText("DNS filtering is active. Other traffic is not routed through HRB.")
                .setSmallIcon(android.R.drawable.ic_lock_lock)
                .setOngoing(true).build()
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
                .setContentTitle("HRB DNS Firewall")
                .setContentText("DNS filtering is active")
                .setSmallIcon(android.R.drawable.ic_lock_lock)
                .setOngoing(true).build()
        }
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    private fun startDnsVpn() {
        if (stopRequested || !running.compareAndSet(false, true)) return
        val descriptor = Builder()
            .setSession("HRB DNS Firewall")
            .setMtu(1500)
            .addAddress(TUN_ADDRESS, 30)
            .addDnsServer(DNS_ADDRESS)
            .addRoute(DNS_ADDRESS, 32)
            .establish()
        if (descriptor == null) {
            running.set(false)
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return
        }
        tun = descriptor
        executor.execute { packetLoop(descriptor) }
    }

    private fun packetLoop(descriptor: ParcelFileDescriptor) {
        val input = FileInputStream(descriptor.fileDescriptor)
        val output = FileOutputStream(descriptor.fileDescriptor)
        val buffer = ByteArray(32767)
        try {
            while (running.get()) {
                val count = input.read(buffer)
                if (count <= 0) continue
                val packet = buffer.copyOf(count)
                val query = DnsPacketProcessor.parseIpv4DnsQuery(packet) ?: continue
                val responseDns = if (isBlocked(query.domain)) {
                    DnsPacketProcessor.nxdomain(query)
                } else {
                    runCatching { forwardDns(query.dnsPayload) }
                        .getOrElse { DnsPacketProcessor.servfail(query) }
                }
                val responsePacket = DnsPacketProcessor.wrapUdpIpv4Response(packet, responseDns) ?: continue
                output.write(responsePacket)
            }
        } catch (_: Exception) {
            // Closing the TUN descriptor interrupts the blocking read during shutdown.
        } finally {
            runCatching { input.close() }
            runCatching { output.close() }
        }
    }

    private fun isBlocked(domain: String): Boolean =
        blockedDomains.any { domain == it || domain.endsWith(".$it") }

    private fun forwardDns(query: ByteArray): ByteArray {
        DatagramSocket().use { socket ->
            check(protect(socket)) { "Unable to protect upstream DNS socket from VPN routing" }
            socket.soTimeout = 3500
            val server = InetAddress.getByName(UPSTREAM_DNS)
            socket.send(DatagramPacket(query, query.size, server, 53))
            val buffer = ByteArray(4096)
            val response = DatagramPacket(buffer, buffer.size)
            socket.receive(response)
            return buffer.copyOf(response.length)
        }
    }

    private fun stopDnsVpn() {
        stopRequested = true
        running.set(false)
        runCatching { tun?.close() }
        tun = null
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    override fun onDestroy() {
        running.set(false)
        runCatching { tun?.close() }
        tun = null
        executor.shutdownNow()
        networkExecutor.shutdownNow()
        super.onDestroy()
    }

    companion object {
        const val ACTION_START = "com.hrb.firewall.START_DNS_VPN"
        const val ACTION_STOP = "com.hrb.firewall.STOP_DNS_VPN"
        const val EXTRA_BLOCKED_DOMAINS = "blocked_domains"
        const val EXTRA_SERVER_URL = "server_url"
        const val EXTRA_DEVICE_CREDENTIAL = "device_credential"
        private const val TUN_ADDRESS = "10.77.0.1"
        private const val DNS_ADDRESS = "10.77.0.2"
        private const val UPSTREAM_DNS = "1.1.1.1"
        private const val NOTIFICATION_ID = 7304
    }
}
