package com.hrb.firewall

import java.nio.charset.StandardCharsets

data class DnsQueryPacket(
    val domain: String,
    val dnsPayload: ByteArray,
    val questionEnd: Int
)

object DnsPacketProcessor {
    fun parseIpv4DnsQuery(packet: ByteArray): DnsQueryPacket? {
        if (packet.size < 28 || (packet[0].toInt() ushr 4 and 0x0F) != 4) return null
        val ipHeaderLength = (packet[0].toInt() and 0x0F) * 4
        if (ipHeaderLength < 20 || packet.size < ipHeaderLength + 8 + 12) return null
        if ((packet[9].toInt() and 0xFF) != 17) return null // UDP only
        val fragment = u16(packet, 6)
        if ((fragment and 0x1FFF) != 0) return null
        val udpOffset = ipHeaderLength
        if (u16(packet, udpOffset + 2) != 53) return null
        val udpLength = u16(packet, udpOffset + 4)
        if (udpLength < 20 || udpOffset + udpLength > packet.size) return null
        val dns = packet.copyOfRange(udpOffset + 8, udpOffset + udpLength)
        if (u16(dns, 4) != 1 || dns.size < 17) return null

        var offset = 12
        val labels = mutableListOf<String>()
        while (offset < dns.size) {
            val length = dns[offset].toInt() and 0xFF
            offset++
            if (length == 0) break
            if (length > 63 || offset + length > dns.size) return null
            // Query-name compression pointers are intentionally not accepted.
            val label = String(dns, offset, length, StandardCharsets.US_ASCII)
            if (label.any { it.code < 33 || it.code > 126 }) return null
            labels += label
            offset += length
        }
        if (labels.isEmpty() || offset + 4 > dns.size) return null
        val questionEnd = offset + 4
        return DnsQueryPacket(labels.joinToString(".").lowercase(), dns, questionEnd)
    }

    fun nxdomain(query: DnsQueryPacket): ByteArray = dnsError(query, 3)

    fun servfail(query: DnsQueryPacket): ByteArray = dnsError(query, 2)

    private fun dnsError(query: DnsQueryPacket, rcode: Int): ByteArray {
        val question = query.dnsPayload.copyOfRange(12, query.questionEnd)
        val response = ByteArray(12 + question.size)
        query.dnsPayload.copyOfRange(0, 2).copyInto(response, 0) // transaction ID
        val flags = u16(query.dnsPayload, 2)
        val responseFlags = (flags and 0x7900) or 0x8080 or rcode
        response[2] = (responseFlags ushr 8).toByte()
        response[3] = responseFlags.toByte()
        response[5] = 1 // QDCOUNT
        question.copyInto(response, 12)
        return response
    }

    fun wrapUdpIpv4Response(request: ByteArray, dnsResponse: ByteArray): ByteArray? {
        if (request.size < 28 || dnsResponse.size > 65000) return null
        val ipHeaderLength = (request[0].toInt() and 0x0F) * 4
        if (ipHeaderLength < 20 || request.size < ipHeaderLength + 8) return null
        val udpOffset = ipHeaderLength
        val totalLength = ipHeaderLength + 8 + dnsResponse.size
        if (totalLength > 65535) return null

        val response = ByteArray(totalLength)
        request.copyOfRange(0, ipHeaderLength).copyInto(response, 0)
        // Swap IPv4 source and destination addresses.
        request.copyOfRange(16, 20).copyInto(response, 12)
        request.copyOfRange(12, 16).copyInto(response, 16)
        response[2] = (totalLength ushr 8).toByte()
        response[3] = totalLength.toByte()
        response[8] = 64 // TTL
        response[10] = 0
        response[11] = 0
        val ipChecksum = checksum(response, 0, ipHeaderLength)
        response[10] = (ipChecksum ushr 8).toByte()
        response[11] = ipChecksum.toByte()

        val udpLength = 8 + dnsResponse.size
        val requestSourcePort = u16(request, udpOffset)
        val requestDestPort = u16(request, udpOffset + 2)
        response[udpOffset] = (requestDestPort ushr 8).toByte()
        response[udpOffset + 1] = requestDestPort.toByte()
        response[udpOffset + 2] = (requestSourcePort ushr 8).toByte()
        response[udpOffset + 3] = requestSourcePort.toByte()
        response[udpOffset + 4] = (udpLength ushr 8).toByte()
        response[udpOffset + 5] = udpLength.toByte()
        response[udpOffset + 6] = 0 // IPv4 UDP checksum may be zero.
        response[udpOffset + 7] = 0
        dnsResponse.copyInto(response, udpOffset + 8)
        return response
    }

    private fun checksum(data: ByteArray, offset: Int, length: Int): Int {
        var sum = 0L
        var index = offset
        val end = offset + length
        while (index + 1 < end) {
            sum += (((data[index].toInt() and 0xFF) shl 8) or (data[index + 1].toInt() and 0xFF)).toLong()
            index += 2
        }
        if (index < end) sum += ((data[index].toInt() and 0xFF) shl 8).toLong()
        while ((sum ushr 16) != 0L) sum = (sum and 0xFFFF) + (sum ushr 16)
        return sum.inv().toInt() and 0xFFFF
    }

    private fun u16(data: ByteArray, offset: Int): Int =
        ((data[offset].toInt() and 0xFF) shl 8) or (data[offset + 1].toInt() and 0xFF)
}
