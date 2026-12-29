package com.hrb.firewall

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

class DnsPacketProcessorTest {
    @Test
    fun parsesDnsQuestionDomain() {
        val packet = queryPacket("Sub.Example.com")
        val parsed = DnsPacketProcessor.parseIpv4DnsQuery(packet)
        assertNotNull(parsed)
        assertEquals("sub.example.com", parsed!!.domain)
    }

    @Test
    fun buildsNxdomainAndWrapsIpv4UdpReply() {
        val request = queryPacket("blocked.example")
        val query = DnsPacketProcessor.parseIpv4DnsQuery(request)!!
        val dnsReply = DnsPacketProcessor.nxdomain(query)
        assertEquals(0x8183, ((dnsReply[2].toInt() and 0xFF) shl 8) or (dnsReply[3].toInt() and 0xFF))
        val packet = DnsPacketProcessor.wrapUdpIpv4Response(request, dnsReply)
        assertNotNull(packet)
        val reply = packet!!
        assertEquals(53, u16(reply, 20))
        assertEquals(53000, u16(reply, 22))
        assertEquals(20 + 8 + dnsReply.size, reply.size)
    }

    @Test
    fun rejectsNonUdpPackets() {
        val packet = queryPacket("example.com")
        packet[9] = 6
        assertNull(DnsPacketProcessor.parseIpv4DnsQuery(packet))
    }

    private fun queryPacket(domain: String): ByteArray {
        val question = ArrayList<Byte>()
        domain.split(".").forEach { label ->
            question.add(label.length.toByte())
            label.toByteArray(Charsets.US_ASCII).forEach(question::add)
        }
        question.add(0)
        question.add(0); question.add(1) // A
        question.add(0); question.add(1) // IN

        val dns = ByteArray(12 + question.size)
        dns[0] = 0x12; dns[1] = 0x34
        dns[2] = 0x01; dns[3] = 0x00
        dns[5] = 0x01
        question.toByteArray().copyInto(dns, 12)

        val udpLength = 8 + dns.size
        val ipLength = 20 + udpLength
        val packet = ByteArray(ipLength)
        packet[0] = 0x45
        packet[2] = (ipLength ushr 8).toByte()
        packet[3] = ipLength.toByte()
        packet[8] = 64
        packet[9] = 17
        packet[12] = 10; packet[13] = 77; packet[14] = 0; packet[15] = 10
        packet[16] = 10; packet[17] = 77; packet[18] = 0; packet[19] = 2
        packet[20] = (53000 ushr 8).toByte(); packet[21] = 53000.toByte()
        packet[22] = 0; packet[23] = 53
        packet[24] = (udpLength ushr 8).toByte(); packet[25] = udpLength.toByte()
        dns.copyInto(packet, 28)
        return packet
    }

    private fun u16(data: ByteArray, offset: Int): Int =
        ((data[offset].toInt() and 0xFF) shl 8) or (data[offset + 1].toInt() and 0xFF)
}
