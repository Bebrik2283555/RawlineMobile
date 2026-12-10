package app.rawline.mobile.bg.test

import app.rawline.mobile.bg.carrier.OlcRtcRoomsUpdate
import app.rawline.mobile.bg.carrier.QwdttPing
import app.rawline.mobile.database.ProxyEntity
import app.rawline.mobile.outbound.types.Qwdtt
import app.rawline.mobile.outbound.types.Csqtt
import app.rawline.mobile.outbound.types.OlcRtc
import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test

class FourNativeProfilesTest {
    @Test fun fourthProfileRunsAfterOneOfThreeCompletesAndEveryResultArrives(): Unit = runBlocking {
        val three=CompletableDeferred<Unit>()
        val release=CompletableDeferred<Unit>()
        val results=mutableListOf<Int>()
        var active=0
        var started=0
        var peak=0
        val sweep=launch {
            runIndependentProbes(listOf(1,2,3,4),3,{ false }) { id ->
                active++;started++;peak=maxOf(peak,active)
                if(started==3) three.complete(Unit)
                try { release.await();results.add(id) } finally { active-- }
            }
        }
        three.await();yield()
        assertEquals(3,started)
        release.complete(Unit);sweep.join()
        assertEquals(listOf(1,2,3,4),results.sorted())
        assertEquals(3,peak)
        assertEquals(0,active)
    }

    @Test fun rawQueueUsesRawPortAndCsqttUsesItsActualPeerPort() {
        val first=Qwdtt().apply { server="192.0.2.1";serverPort=56000;rawPort=56003;deviceId="fixture";mode="raw" }
        val second=Qwdtt().apply { server=first.server;serverPort=56001;rawPort=56003;deviceId="fixture";mode="raw" }
        assertEquals(first.probeSessionKey(),second.probeSessionKey())
        second.rawPort=56004
        assertNotEquals(first.probeSessionKey(),second.probeSessionKey())
        first.mode="wg"
        assertEquals("56000",first.probeSessionKey()[2])
        val cs=Csqtt().apply { serverPort=46000;rawPort=56003 }
        assertEquals("46000",cs.probeSessionKey()[2])
    }

    @Test fun vkAccountAndTeamsPingPolicyAndOlcRoomsEventParsing() {
        val qwdttAccount=ProxyEntity(type="qwdtt").apply { putOutbound(Qwdtt().apply { server="192.0.2.1";password="p";vkAuth="account" }) }
        val qwdttTeams=ProxyEntity(type="qwdtt").apply { putOutbound(Qwdtt().apply { server="192.0.2.1";password="p" }) }
        val qwdttAnon=ProxyEntity(type="qwdtt").apply { putOutbound(Qwdtt().apply { server="192.0.2.1";password="p";vkAuth="anonymous" }) }
        val olcVkAccount=ProxyEntity(type="olcrtc").apply { putOutbound(OlcRtc().apply {
            parseFromJson(app.rawline.mobile.outbound.json.jsonObjectOf("provider" to "vkcalls","transport" to "vp8channel","room" to "https://vk.ru/call/join/ABCDEF1234567890","key" to "a".repeat(64),"vk_auth" to "account"))
        }) }
        val olcVkTeams=ProxyEntity(type="olcrtc").apply { putOutbound(OlcRtc().apply { parseFromLink("olcrtc://vkcalls?vp8channel@https://vk.ru/call/join/ABCDEF1234567890#" + "a".repeat(64)) }) }
        val olcDion=ProxyEntity(type="olcrtc").apply { putOutbound(OlcRtc().apply { parseFromLink("olcrtc://dion?vp8channel@dion-room#" + "a".repeat(64)) }) }
        assertTrue(UrlTestRunner.isVkLaneProfile(qwdttAccount))
        assertTrue(UrlTestRunner.isVkLaneProfile(qwdttTeams))
        assertTrue(UrlTestRunner.isVkLaneProfile(olcVkAccount))
        assertFalse(UrlTestRunner.isVkLaneProfile(olcDion))
        assertTrue(UrlTestRunner.needsAccountTurnAuth(qwdttAccount))
        assertFalse(UrlTestRunner.needsAccountTurnAuth(qwdttTeams))
        assertFalse(UrlTestRunner.needsAccountTurnAuth(qwdttAnon))
        assertTrue(UrlTestRunner.needsAccountTurnAuth(olcVkAccount))
        assertFalse(UrlTestRunner.needsAccountTurnAuth(olcVkTeams))
        assertFalse(UrlTestRunner.needsAccountTurnAuth(olcDion))
        assertTrue(QwdttPing.isAuthorizedLine("[VK Auth] Account TURN creds received for link x"))
        assertTrue(QwdttPing.isAuthorizedLine("[STREAM 999] [VK Auth] Using injected account creds (urls=2)"))
        assertTrue(QwdttPing.isAuthorizedLine("[STREAM 0] [VK Teams] Креды получены из кэша: TURN 192.0.2.1:19302"))
        assertFalse(QwdttPing.isAuthorizedLine("[STREAM 0] [VK Teams] Не вышло: timeout"))

        val json = """{"primary":"tokPrimary123456","primary_exp":1800000000,"reserve":"tokReserve123456","reserve_exp":1800003600}"""
        val b64 = java.util.Base64.getEncoder().encodeToString(json.toByteArray(Charsets.UTF_8))
        val parsedB64 = OlcRtcRoomsUpdate.parse("[OLCRTC_ROOMS] $b64")
        val parsedJson = OlcRtcRoomsUpdate.parse("[OLCRTC_ROOMS] $json")
        assertEquals(parsedJson, parsedB64)
        assertEquals("tokPrimary123456", parsedB64!!.primary)
        assertEquals(1800000000L, parsedB64.primaryExp)
        assertEquals("tokReserve123456", parsedB64.reserve)
        assertEquals(1800003600L, parsedB64.reserveExp)
    }
}
