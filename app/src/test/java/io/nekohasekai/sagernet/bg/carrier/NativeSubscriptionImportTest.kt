package app.rawline.mobile.bg.carrier

import app.rawline.mobile.outbound.`import`.ProfileImport
import app.rawline.mobile.outbound.types.Qwdtt
import app.rawline.mobile.outbound.types.Csqtt
import org.junit.Assert.*
import org.junit.Test

class NativeSubscriptionImportTest {
    @Test fun csqttAndQwdttDefaultToTeamsAndSupportAccountAndAnonymousModes() {
        val creds=CarrierBridgeCredentials("user","pass")
        val teamsDefault=ProfileImport.parse("""{"type":"csqtt","server":"203.0.113.6","server_port":46000,"password":"example","workers":27}""")
        val teamsProfile=teamsDefault.outbounds.single() as Csqtt
        assertEquals("teams",teamsProfile.vkAuth)
        assertEquals(27,teamsProfile.workers)
        val teamsPriv=teamsProfile.privateConfig(1080,1081,creds)
        assertEquals("teams",teamsPriv.string("vk_auth"))
        assertTrue(teamsPriv.array("hashes").isEmpty())

        val accountResult=ProfileImport.parse("""{"type":"csqtt","server":"203.0.113.6","server_port":46000,"password":"example","vk_auth":"account","hash_source":"auto","hashes":["exampleHash123456789"]}""")
        val accountProfile=accountResult.outbounds.single() as Csqtt
        assertEquals("auto",accountProfile.hashSource)
        assertEquals(listOf("exampleHash123456789"),accountProfile.hashes)
        assertEquals("account",accountProfile.privateConfig(1080,1081,creds).string("vk_auth"))
        assertEquals("vkcalls",accountProfile.privateConfig(1080,1081,creds).string("vk_anon_path"))

        val anon=ProfileImport.parse("""{"type":"csqtt","server":"203.0.113.6","server_port":46000,"password":"example","vk_auth":"anonymous","hashes":["exampleHash123456789"]}""")
        assertEquals("anonymous",(anon.outbounds.single() as Csqtt).privateConfig(1080,1081,creds).string("vk_auth"))

        val compat=ProfileImport.parse("""{"type":"csqtt","server":"203.0.113.6","server_port":46000,"password":"example","csqtt_version":"2.1.9","hashes":["exampleHash123456789"]}""")
        assertFalse((compat.outbounds.single() as Csqtt).privateConfig(1080,1081,creds).contains("vk_auth"))

        val qwdttTeams=ProfileImport.parse("""{"type":"qwdtt","server":"203.0.113.5","server_port":56000,"password":"example","workers":54}""").outbounds.single() as Qwdtt
        assertEquals("teams",qwdttTeams.vkAuth)
        assertEquals(54,qwdttTeams.workers)
        assertEquals("teams",qwdttTeams.privateConfig(1080,1081,creds).string("vk_auth"))
        assertTrue(qwdttTeams.privateConfig(1080,1081,creds).array("hashes").isEmpty())

        val qwdttAccount=ProfileImport.parse("""{"type":"qwdtt","server":"203.0.113.5","server_port":56000,"password":"example","vk_auth":"account","hashes":["exampleHash123456789"]}""").outbounds.single() as Qwdtt
        assertEquals("account",qwdttAccount.privateConfig(1080,1081,creds).string("vk_auth"))
    }
    @Test fun importsAndroidWrapperWithoutType() {
        val result = ProfileImport.parse("""{"subscriptionName":"Demo","profiles":[{"name":"Demo node","peer":"203.0.113.5:56000","password":"example","hashes":["exampleHash123456789"],"workersPerHash":18,"listenPort":9999}]}""")
        assertEquals(1,result.outbounds.size)
        val node = result.outbounds.single() as Qwdtt
        assertEquals("203.0.113.5",node.server)
        assertEquals(56000,node.serverPort)
        assertEquals(18,node.workers)
        assertEquals("Demo node",node.name)
    }
    @Test fun importsCsqttNativeObjectInsteadOfCustomSingBox() {
        val result = ProfileImport.parse("""{"type":"csqtt","server":"203.0.113.6","server_port":46000,"password":"example","hashes":["exampleHash123456789"]}""")
        assertTrue(result.outbounds.single() is Csqtt)
    }
}
