package app.rawline.mobile.outbound.types
import app.rawline.mobile.outbound.*
import app.rawline.mobile.outbound.json.*
import app.rawline.mobile.outbound.link.*
import app.rawline.mobile.bg.carrier.*
import java.util.UUID

class OlcRtc:Outbound("olcrtc"),NativeCarrier {
    companion object {
        private val META_KEYS = setOf("vk_auth", "reserve", "room_exp", "reserve_exp", "dtls_profile", "udp_enabled")
        private val SALUTEJAZZ_ROOM = Regex("[a-z0-9]{4,16}:[a-z0-9]{4,16}")
        private val TEAMS_TOKEN = Regex("[A-Za-z0-9_.-]{8,256}")

        internal fun isValidVkTeamsLink(value: String): Boolean {
            if (value.isEmpty()) return true
            if (value.length > 2048 || value.any { it in "\r\n" || it.isWhitespace() }) return false
            if (value.startsWith("https://") || value.startsWith("http://")) {
                val url = LinkParser.parse(value)
                return url.isValid && url.host.isNotEmpty()
            }
            return TEAMS_TOKEN.matches(value)
        }
    }

    override val carrierKind get()=CarrierKind.OLCRTC
    override val isTcpOnlyBridge: Boolean get() {
        val transport = data.string("transport")
        return transport != "vp8channel" &&
            !(transport == "datachannel" && data.string("provider") in listOf("wbstream", "salutejazz"))
    }
    var deviceId=UUID.randomUUID().toString()
    private var data=JsonObject()
    fun isVkCalls(): Boolean = data.string("provider") == "vkcalls"
    fun vkAuthMode(): String = data.string("vk_auth").lowercase().ifEmpty { if (isVkCalls()) "teams" else "" }
    fun usesAccountTurnAuth(): Boolean = isVkCalls() && vkAuthMode() == "account"
    fun usesTeamsAuth(): Boolean = isVkCalls() && vkAuthMode() == "teams"
    override fun displayType()="olcRTC"

    private fun updateServerFromRoom() {
        val provider = data.string("provider")
        val room = data.string("room")
        server = when {
            provider == "salutejazz" -> "salutejazz"
            room.startsWith("https://") || room.startsWith("http://") -> LinkParser.parse(room).host.ifEmpty { provider }
            provider == "jitsi" && room.isNotEmpty() -> LinkParser.parse("https://$room").host.ifEmpty { "jitsi" }
            else -> provider
        }
        serverPort = 443
    }

    fun applyRoomsUpdate(primary: String, primaryExp: Long, reserve: String, reserveExp: Long): Boolean {
        if (!isVkCalls()) return false
        var changed = false
        if (primary.isNotEmpty() && isValidVkTeamsLink(primary) && primary != data.string("room")) {
            data["room"] = primary
            changed = true
        }
        if (primaryExp > 0L && primaryExp != longValue("room_exp")) {
            data["room_exp"] = primaryExp
            changed = true
        }
        if (reserve.isNotEmpty() && isValidVkTeamsLink(reserve) && reserve != data.string("reserve")) {
            data["reserve"] = reserve
            changed = true
        }
        if (reserveExp > 0L && reserveExp != longValue("reserve_exp")) {
            data["reserve_exp"] = reserveExp
            changed = true
        }
        if (changed) updateServerFromRoom()
        return changed
    }

    private fun longValue(key: String): Long = when (val v = data[key]) {
        is Number -> v.toLong()
        is String -> v.toLongOrNull() ?: 0L
        else -> 0L
    }

    override fun parseFromJson(obj:JsonObject):Boolean {
        data=obj.copy();name=obj.string("name").ifEmpty { obj.string("tag") }
        for((key,value) in listOf("provider" to "jitsi","transport" to "datachannel","dns" to "8.8.8.8:53")) if(!data.contains(key)) data[key]=value
        if(data.string("provider")=="vkcalls" && data.string("vk_auth").isEmpty()) data["vk_auth"]="teams"
        if(obj.string("device_id").isNotEmpty()) deviceId=obj.string("device_id")
        updateServerFromRoom()
        return valid()
    }
    private fun valid():Boolean {
        val provider=data.string("provider");val transport=data.string("transport");val room=data.string("room")
        val allowed=when(provider) {
            "jitsi" -> listOf("datachannel","vp8channel","seichannel","videochannel")
            "telemost" -> listOf("vp8channel","videochannel")
            "wbstream" -> listOf("datachannel","vp8channel","seichannel","videochannel")
            "salutejazz","max","ktalk" -> listOf("datachannel")
            "vkcalls","mtslink","dion" -> listOf("vp8channel")
            else -> return false
        }
        if(transport !in allowed) return false
        if(provider=="max" && data.string("token").isBlank()) return false
        if(provider=="wbstream" && transport=="datachannel" && data.string("token").isEmpty()) return false
        if(!data.string("key").matches(Regex("[0-9a-fA-F]{64}"))) return false
        if(provider=="vkcalls" && vkAuthMode()=="teams") {
            if(!isValidVkTeamsLink(room)) return false
        } else {
            if(room.isBlank() || room.any { it in "\r\n" }) return false
        }
        if(provider=="salutejazz" && !room.matches(SALUTEJAZZ_ROOM)) return false
        if(provider=="jitsi") {
            val url=LinkParser.parse(if(room.startsWith("https://")) room else "https://"+room)
            if(!url.isValid || url.scheme!="https" || url.host.isEmpty() || url.path.length<2 || url.userName.isNotEmpty()) return false
        }
        if(data.contains("dtls_profile")) {
            val dtlsProfile=data["dtls_profile"] as? String ?: return false
            if(dtlsProfile !in listOf("","off","chrome-linux-138-compat-v1")) return false
        }
        if(data.contains("udp_enabled") && data["udp_enabled"] !is Boolean) return false
        if(data.contains("vk_auth")) {
            val vkAuth=data["vk_auth"] as? String ?: return false
            if(vkAuth !in listOf("","teams","account","anonymous")) return false
        }
        if(data.contains("reserve")) {
            val reserve=data["reserve"] as? String ?: return false
            if(!isValidVkTeamsLink(reserve)) return false
        }
        for(expKey in listOf("room_exp","reserve_exp")) {
            if(data.contains(expKey)) {
                val raw=data[expKey]
                val parsed=when(raw) {
                    is Number -> raw.toLong()
                    is String -> raw.toLongOrNull()
                    else -> null
                } ?: return false
                if(parsed < 0L) return false
            }
        }
        val dns=LinkParser.parse("tcp://"+data.string("dns"))
        if(!dns.isValid || dns.host.isEmpty() || dns.port !in 1..65535 || dns.path.isNotEmpty() || dns.userName.isNotEmpty()) return false
        val options=data.obj("options")
        val limits=mapOf("vp8-fps" to 1..120,"vp8-batch" to 1..64,"fps" to 1..120,"batch" to 1..64,"frag" to 1..65535,"ack-ms" to 1..60000,
            "video-w" to 1..4096,"video-h" to 1..4096,"video-fps" to 1..120,"video-qr-size" to 0..65535,"video-tile-module" to 1..270,"video-tile-rs" to 0..200)
        for((key,value) in options) {
            if(key=="video-codec") { if(value !in listOf("qrcode","tile")) return false }
            else if(key=="video-qr-recovery") { if(value !in listOf("low","medium","high","highest")) return false }
            else { val number=value.toString().toIntOrNull() ?: return false;val range=limits[key] ?: return false;if(number !in range) return false }
        }
        if(options.string("video-codec")=="tile" && (options["video-w"].toString()!="1080" || options["video-h"].toString()!="1080")) return false
        return true
    }

    private fun applyMetaQuery(obj: JsonObject, key: String, decodedValue: String): Boolean {
        when (key) {
            "vk_auth", "reserve", "dtls_profile" -> obj[key] = decodedValue
            "room_exp", "reserve_exp" -> obj[key] = decodedValue.toLongOrNull() ?: return false
            "udp_enabled" -> obj[key] = when (decodedValue.lowercase()) {
                "true", "1" -> true
                "false", "0" -> false
                else -> return false
            }
        }
        return true
    }

    override fun parseFromLink(link:String):Boolean {
        if(!link.startsWith("olcrtc://") || link.length>16384) return false
        val text=link.substring(9);val question=text.indexOf('?');val at=text.indexOf('@',question+1);val hash=text.indexOf('#',at+1)
        if(question<1 || at<=question || hash<=at) return false
        val dollar=text.indexOf('$',hash+1)
        val room = text.substring(at + 1, hash)
        val keyAndQuery = text.substring(hash+1,if(dollar<0) text.length else dollar)
        val keyQueryIdx = keyAndQuery.indexOf('?')
        val key = if (keyQueryIdx < 0) keyAndQuery else keyAndQuery.substring(0, keyQueryIdx)
        val obj=jsonObjectOf("type" to type,"provider" to text.substring(0,question),
            "room" to if (room.isEmpty() || room.startsWith("https://") || room.startsWith("http://")) room else LinkCodec.decodeFully(room),
            "key" to key,"name" to if(dollar<0) "" else LinkCodec.decodeFully(text.substring(dollar+1)))
        var spec=text.substring(question+1,at);val bracket=spec.indexOf('<')
        if(bracket>=0) {
            if(!spec.endsWith('>')) return false
            val query=LinkParser.parse("https://options.invalid/?"+spec.substring(bracket+1,spec.length-1)).query
            val options=JsonObject()
            for((k,value) in query.items) {
                val decoded = LinkCodec.decodeFully(value)
                if (k in META_KEYS) {
                    if (!applyMetaQuery(obj, k, decoded)) return false
                } else {
                    if(options.contains(k)) return false
                    if(k !in listOf("video-bitrate","video-hw")) options[k]=decoded
                }
            }
            if(!options.isEmpty()) obj["options"]=options
            spec=spec.substring(0,bracket)
        }
        if(keyQueryIdx >= 0) {
            val query=LinkParser.parse("https://options.invalid/?"+keyAndQuery.substring(keyQueryIdx+1)).query
            for((k,value) in query.items) {
                if (k in META_KEYS && !applyMetaQuery(obj, k, LinkCodec.decodeFully(value))) return false
            }
        }
        obj["transport"]=spec;return parseFromJson(obj)
    }
    override fun exportToJson()=data.copy().also { it["type"]=type;it["name"]=name;it["device_id"]=deviceId }
    override fun exportIdentity()=exportToJson().also {
        it.remove("name");it.remove("tag");it.remove("device_id")
        it.remove("vk_auth");it.remove("reserve");it.remove("room_exp");it.remove("reserve_exp")
    }
    override fun exportToLink():String {
        if(!valid() || data.string("token").isNotEmpty() || data.string("channel").isNotEmpty()) return ""
        var spec=data.string("transport")
        val extras=linkedMapOf<String, String>()
        val options=data.obj("options")
        for(k in options.sortedKeys()) extras[k]=options[k].toString()
        if(isVkCalls() && vkAuthMode() != "teams") extras["vk_auth"]=vkAuthMode()
        if(data.string("reserve").isNotEmpty()) extras["reserve"]=data.string("reserve")
        if(longValue("room_exp") > 0L) extras["room_exp"]=longValue("room_exp").toString()
        if(longValue("reserve_exp") > 0L) extras["reserve_exp"]=longValue("reserve_exp").toString()
        if(data.string("dtls_profile").isNotEmpty()) extras["dtls_profile"]=data.string("dtls_profile")
        if(data.contains("udp_enabled")) extras["udp_enabled"]=data.bool("udp_enabled").toString()
        if(extras.isNotEmpty()) spec+="<"+extras.entries.joinToString("&") { it.key+"="+LinkCodec.percentEncodeAll(it.value) }+">"
        val room = data.string("room")
        val linkRoom = if (room.isEmpty() || room.startsWith("https://") || room.startsWith("http://")) room else LinkCodec.percentEncodeAll(room)
        return "olcrtc://"+data.string("provider")+"?"+spec+"@"+linkRoom+"#"+data.string("key")+if(name.isEmpty()) "" else "$"+LinkCodec.percentEncodeAll(name)
    }
    override fun build(ctx:BuildContext)=BuildResult(JsonObject(),"olcRTC requires a prepared native transport bridge")
    override fun privateConfig(port:Int,udpPort:Int,credentials:CarrierBridgeCredentials)=exportToJson().also {
        require(valid() && deviceId.isNotBlank());it["socks"]="127.0.0.1:$port";it["socks_user"]=credentials.username;it["socks_pass"]=credentials.password
        if(!it.contains("udp_enabled")) it["udp_enabled"]=!isTcpOnlyBridge
        if(data.string("provider")=="vkcalls") it["vk_auth"]=vkAuthMode()
    }
}
