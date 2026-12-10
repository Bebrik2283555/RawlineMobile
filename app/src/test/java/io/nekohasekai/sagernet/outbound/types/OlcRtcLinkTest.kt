package app.rawline.mobile.outbound.types

import app.rawline.mobile.bg.carrier.CarrierBridgeCredentials
import app.rawline.mobile.outbound.json.jsonObjectOf
import app.rawline.mobile.outbound.link.LinkCodec
import org.junit.Assert.*
import org.junit.Test

class OlcRtcLinkTest {
    private val validKey = "a".repeat(64)

    @Test fun ghostlaneCallLinksKeepTheProviderAndRoom() {
        val providers = mapOf("vkcalls" to "https://vk.com/call/join/test", "mtslink" to "https://my.mts-link.ru/j/test")
        for ((provider, room) in providers) {
            val link = "olcrtc://$provider?vp8channel@$room#$validKey"
            val profile = OlcRtc()
            assertTrue(profile.parseFromLink(link + "\$Test #1"))
            assertEquals("Test #1", profile.name)
            assertEquals(provider, profile.exportToJson().string("provider"))
            assertEquals("vp8channel", profile.exportToJson().string("transport"))
            assertEquals(room, profile.exportToJson().string("room"))
            assertEquals(validKey, profile.exportToJson().string("key"))
            val expectedHost = if (provider == "vkcalls") "vk.com" else "my.mts-link.ru"
            assertEquals(expectedHost, profile.server)
            assertEquals(443, profile.serverPort)
        }
    }

    @Test fun olderLinksDropTheVideoOptionsTheClientNoLongerTakes() {
        val profile = OlcRtc()
        assertTrue(profile.parseFromLink("olcrtc://jitsi?videochannel<video-w=1080&video-h=1080&video-fps=30&video-bitrate=900&video-hw=none&video-codec=qrcode>@https://meet.example.org/room#$validKey"))
        assertFalse(profile.exportToJson().obj("options").contains("video-bitrate"))
    }

    @Test fun legacyEscapedRoomExportsUsingTheOriginalLinkFormat() {
        val profile = OlcRtc()
        val prefix = "olcrtc://jitsi?datachannel@"
        val tail = "#$validKey"
        assertTrue(profile.parseFromLink(prefix + "https%3A%2F%2Fmeet.example.org%2Froom" + tail))
        assertEquals(prefix + "https://meet.example.org/room" + tail, profile.exportToLink())
    }

    @Test fun saluteJazzRoomFormatAndLinkRoundTrip() {
        val rawRoom = "abcd1234:pass5678"
        val link = "olcrtc://salutejazz?datachannel@$rawRoom#$validKey\$Jazz"
        val profile = OlcRtc()
        assertTrue(profile.parseFromLink(link))
        assertEquals("salutejazz", profile.server)
        assertEquals(rawRoom, profile.exportToJson().string("room"))
        assertEquals("Jazz", profile.name)
        val exported = profile.exportToLink()
        assertEquals("olcrtc://salutejazz?datachannel@${LinkCodec.percentEncodeAll(rawRoom)}#$validKey\$Jazz", exported)
        val reparsed = OlcRtc()
        assertTrue(reparsed.parseFromLink(exported))
        assertEquals(rawRoom, reparsed.exportToJson().string("room"))

        assertFalse(OlcRtc().parseFromLink("olcrtc://salutejazz?datachannel@https://jazz.sber.ru/room#$validKey"))
        assertFalse(OlcRtc().parseFromLink("olcrtc://salutejazz?datachannel@ab:12#$validKey"))
        assertFalse(OlcRtc().parseFromLink("olcrtc://salutejazz?datachannel@ABCD1234:pass5678#$validKey"))
        assertFalse(OlcRtc().parseFromLink("olcrtc://salutejazz?vp8channel@$rawRoom#$validKey"))
    }

    @Test fun vkCallsDefaultsToTeamsSupportsReserveAndModesAndMtsLinkIceQuery() {
        val creds = CarrierBridgeCredentials("u", "p")
        val vkRoom = "https://vk.com/call/join/abc"
        val vkLink = "olcrtc://vkcalls?vp8channel@$vkRoom#$validKey\$VK"
        val vk = OlcRtc()
        assertTrue(vk.parseFromLink(vkLink))
        assertEquals("vk.com", vk.server)
        assertEquals("teams", vk.privateConfig(1080, 0, creds).string("vk_auth"))
        assertEquals(true, vk.privateConfig(1080, 0, creds)["udp_enabled"])

        // Teams mode allows empty room, 56-char join_link token, reserve, room_exp, reserve_exp.
        val token56 = "A".repeat(56)
        val reserve56 = "B".repeat(56)
        val teamsEmpty = OlcRtc()
        assertTrue(teamsEmpty.parseFromJson(jsonObjectOf(
            "provider" to "vkcalls",
            "transport" to "vp8channel",
            "room" to "",
            "key" to validKey,
            "vk_auth" to "teams",
        )))
        assertEquals("vkcalls", teamsEmpty.server)
        assertEquals("teams", teamsEmpty.privateConfig(1080, 0, creds).string("vk_auth"))

        val teamsImported = OlcRtc()
        assertTrue(teamsImported.parseFromLink("olcrtc://vkcalls?vp8channel<vk_auth=teams&reserve=$reserve56&room_exp=1900000000&reserve_exp=1900003600>@$token56#$validKey\$Teams"))
        assertEquals(token56, teamsImported.exportToJson().string("room"))
        assertEquals(reserve56, teamsImported.exportToJson().string("reserve"))
        assertEquals(1900000000L, (teamsImported.exportToJson()["room_exp"] as Number).toLong())
        assertEquals(1900003600L, (teamsImported.exportToJson()["reserve_exp"] as Number).toLong())
        val reimported = OlcRtc()
        assertTrue(reimported.parseFromLink(teamsImported.exportToLink()))
        assertEquals(token56, reimported.exportToJson().string("room"))
        assertEquals(reserve56, reimported.exportToJson().string("reserve"))

        // Query suffix after #key also parses vk_auth=teams&reserve=...
        val querySuffix = OlcRtc()
        assertTrue(querySuffix.parseFromLink("olcrtc://vkcalls?vp8channel@$token56#$validKey?vk_auth=teams&reserve=$reserve56&room_exp=123&reserve_exp=456\$Q"))
        assertEquals(reserve56, querySuffix.exportToJson().string("reserve"))
        assertEquals("Q", querySuffix.name)

        // applyRoomsUpdate persists rotated primary and reserve rooms.
        assertTrue(teamsEmpty.applyRoomsUpdate(token56, 1900001000L, reserve56, 1900004600L))
        assertEquals(token56, teamsEmpty.exportToJson().string("room"))
        assertEquals(reserve56, teamsEmpty.exportToJson().string("reserve"))
        assertFalse(teamsEmpty.applyRoomsUpdate(token56, 1900001000L, reserve56, 1900004600L))

        val vkAccount = OlcRtc()
        assertTrue(vkAccount.parseFromJson(jsonObjectOf(
            "provider" to "vkcalls",
            "transport" to "vp8channel",
            "room" to vkRoom,
            "key" to validKey,
            "vk_auth" to "account",
        )))
        assertTrue(vkAccount.usesAccountTurnAuth())
        assertEquals("account", vkAccount.privateConfig(1080, 0, creds).string("vk_auth"))

        val vkAnon = OlcRtc()
        assertTrue(vkAnon.parseFromJson(jsonObjectOf(
            "provider" to "vkcalls",
            "transport" to "vp8channel",
            "room" to vkRoom,
            "key" to validKey,
            "vk_auth" to "anonymous",
        )))
        assertEquals("anonymous", vkAnon.privateConfig(1080, 0, creds).string("vk_auth"))
        assertFalse(OlcRtc().parseFromJson(jsonObjectOf(
            "provider" to "vkcalls",
            "transport" to "vp8channel",
            "room" to vkRoom,
            "key" to validKey,
            "vk_auth" to "invalid-mode",
        )))
        assertFalse(OlcRtc().parseFromJson(jsonObjectOf(
            "provider" to "vkcalls",
            "transport" to "vp8channel",
            "room" to "bad\nroom",
            "key" to validKey,
            "vk_auth" to "teams",
        )))

        for (ice in listOf("", "?ice=udp", "?ice=both")) {
            val room = "https://my.mts-link.ru/j/123/456$ice"
            val mtsLink = "olcrtc://mtslink?vp8channel@$room#$validKey"
            val mts = OlcRtc()
            assertTrue("expected valid mtslink $ice", mts.parseFromLink(mtsLink))
            assertEquals("my.mts-link.ru", mts.server)
            assertEquals(room, mts.exportToJson().string("room"))
            val exported = mts.exportToLink()
            assertEquals(mtsLink, exported)
            val reparsed = OlcRtc()
            assertTrue(reparsed.parseFromLink(exported))
            assertEquals(room, reparsed.exportToJson().string("room"))
        }
        assertFalse(OlcRtc().parseFromLink("olcrtc://mtslink?videochannel@https://my.mts-link.ru/j/123/456#$validKey"))
    }

    @Test fun maxWbStreamAndKonturTalkValidation() {
        val creds = CarrierBridgeCredentials("u", "p")
        val maxProfile = OlcRtc()
        assertTrue(maxProfile.parseFromJson(jsonObjectOf(
            "provider" to "max",
            "transport" to "datachannel",
            "room" to "https://max.ru/joincall/abc",
            "key" to validKey,
            "token" to "max-session-token",
            "channel" to "chan-1",
            "dtls_profile" to "chrome-linux-138-compat-v1",
        )))
        assertEquals("", maxProfile.exportToLink())
        val priv = maxProfile.privateConfig(1080, 0, creds)
        assertEquals("max-session-token", priv.string("token"))
        assertEquals("chan-1", priv.string("channel"))
        assertEquals("chrome-linux-138-compat-v1", priv.string("dtls_profile"))
        assertEquals(false, priv["udp_enabled"])

        val ktalk = OlcRtc()
        assertTrue(ktalk.parseFromLink("olcrtc://ktalk?datachannel@https://acme.ktalk.ru/abcdefghijkl#$validKey"))
        assertFalse(OlcRtc().parseFromLink("olcrtc://ktalk?vp8channel@https://acme.ktalk.ru/abcdefghijkl#$validKey"))

        assertFalse(OlcRtc().parseFromJson(jsonObjectOf(
            "provider" to "max", "transport" to "datachannel", "room" to "https://max.ru/joincall/abc", "key" to validKey,
        )))
        assertFalse(OlcRtc().parseFromJson(jsonObjectOf(
            "provider" to "max", "transport" to "datachannel", "room" to "https://max.ru/joincall/abc", "key" to validKey, "token" to "   ",
        )))
        assertFalse(OlcRtc().parseFromJson(jsonObjectOf(
            "provider" to "max", "transport" to "vp8channel", "room" to "https://max.ru/joincall/abc", "key" to validKey, "token" to "tok",
        )))

        assertFalse(OlcRtc().parseFromJson(jsonObjectOf(
            "provider" to "wbstream", "transport" to "datachannel", "room" to "https://wb.example/r", "key" to validKey,
        )))
        val wb = OlcRtc()
        assertTrue(wb.parseFromJson(jsonObjectOf(
            "provider" to "wbstream", "transport" to "datachannel", "room" to "https://wb.example/r", "key" to validKey, "token" to "pub", "dtls_profile" to "off", "udp_enabled" to true,
        )))
        assertEquals("", wb.exportToLink())
        assertEquals(true, wb.privateConfig(1080, 0, creds)["udp_enabled"])
        assertEquals("off", wb.privateConfig(1080, 0, creds).string("dtls_profile"))

        val withChannel = OlcRtc()
        assertTrue(withChannel.parseFromJson(jsonObjectOf(
            "provider" to "jitsi", "transport" to "datachannel", "room" to "https://meet.example.org/room", "key" to validKey, "channel" to "ch1",
        )))
        assertEquals("", withChannel.exportToLink())

        assertFalse(OlcRtc().parseFromJson(jsonObjectOf(
            "provider" to "jitsi", "transport" to "datachannel", "room" to "https://meet.example.org/room", "key" to validKey, "dtls_profile" to "bad",
        )))
        assertFalse(OlcRtc().parseFromJson(jsonObjectOf(
            "provider" to "jitsi", "transport" to "datachannel", "room" to "https://meet.example.org/room", "key" to validKey, "udp_enabled" to "yes",
        )))
    }
}
