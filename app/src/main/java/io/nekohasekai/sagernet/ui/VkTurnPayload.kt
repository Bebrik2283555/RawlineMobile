package app.rawline.mobile.ui

import app.rawline.mobile.outbound.types.VkCallHash
import org.json.JSONObject
import org.json.JSONArray

/** Same private TURN_CREDS protocol as qWDTT; credentials never enter logs or profiles. */
internal object VkTurnPayload {
    fun encode(hash: String, json: String): String? = encodeForClient(hash, json, "qwdtt")

    fun encodeForClient(target: String, json: String, client: String): String? = runCatching {
        val hash = VkCallHash.strip(target)
        require(hash.matches(Regex("[A-Za-z0-9_-]{8,512}")) && json.length <= 32768)
        val root = JSONObject(json)
        val joinObj = when {
            root.optJSONObject("turn_server") != null -> root
            root.optJSONObject("response")?.optJSONObject("turn_server") != null -> root.getJSONObject("response")
            else -> null
        }
        val ts = joinObj?.optJSONObject("turn_server") ?: root
        val user = ts.getString("username")
        val pass = ts.getString("credential")
        val urls = ts.getJSONArray("urls")
        require(user.isNotBlank() && pass.isNotBlank() && urls.length() in 1..16)
        val values = (0 until urls.length()).map { urls.getString(it) }
        require(values.all { it.startsWith("turn:") || it.startsWith("turns:") })
        val payload = JSONObject().put("u", user).put("p", pass).put("urls", JSONArray(values))
        if (client == "olcrtc") {
            require(joinObj != null)
            require(joinObj.optString("endpoint").isNotBlank() && joinObj.optString("token").isNotBlank())
            val join = JSONObject()
            for (field in listOf("endpoint", "wt_endpoint", "token", "id", "user_id", "device_idx", "client_type", "p2p_forbidden", "stun_server", "turn_server")) {
                if (joinObj.has(field) && !joinObj.isNull(field)) join.put(field, joinObj.get(field))
            }
            payload.put("join", join)
        }
        hash + "|" + java.util.Base64.getEncoder().encodeToString(payload.toString().toByteArray(Charsets.UTF_8))
    }.getOrNull()
}
