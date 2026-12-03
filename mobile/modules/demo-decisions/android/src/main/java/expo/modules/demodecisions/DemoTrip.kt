package expo.modules.demodecisions

import android.net.Uri
import android.util.AtomicFile
import org.json.JSONObject
import java.io.File

/**
 * Android counterpart of DemoTrip in DemoTripStore.swift. The JSON written by
 * JavaScript is kept whole so the notification can show the display fields
 * (lines, direction) that the decision logic itself does not need.
 */
class DemoTrip private constructor(private val json: JSONObject) {
  val id: String get() = json.getString("id")
  val destination: String get() = json.getString("destination")
  val recommendation: JSONObject get() = json.getJSONObject("recommendation")
  val readyAt: Double get() = json.getDouble("readyAt")
  val expiresAt: Double get() = json.getDouble("expiresAt")
  val recommendationId: String? get() = optional("recommendationId")
  val revision: Int? get() = if (json.isNull("revision")) null else json.getInt("revision")

  var scheduled: Boolean
    get() = json.optBoolean("scheduled", false)
    set(value) { json.put("scheduled", value) }
  var action: String?
    get() = optional("action")
    set(value) { json.put("action", value ?: JSONObject.NULL) }
  var handoff: String?
    get() = optional("handoff")
    set(value) { json.put("handoff", value ?: JSONObject.NULL) }

  fun accepts(id: String, now: Double) = this.id == id && action == null && readyAt <= now && now < expiresAt

  fun matches(requestId: String, tripId: String?, recommendationId: String?, revision: Int?): Boolean {
    val savedRecommendation = this.recommendationId ?: return false
    val savedRevision = this.revision ?: return false
    return id == requestId && id == tripId && savedRecommendation == recommendationId && savedRevision == revision
  }

  /** Revised directions from the transfer station to the same final destination. */
  fun switchDirections(): String = mapsDirections(recommendation.getString("transferOrigin"), destination)

  fun display(key: String): String? =
    if (recommendation.isNull(key)) null else recommendation.get(key).toString()

  fun encode(): String = json.toString()

  private fun optional(key: String): String? = if (json.isNull(key)) null else json.getString(key)

  companion object {
    const val STAY = "STAY"
    const val SWITCH = "SWITCH"
    const val STOP = "STOP"
    val actions = setOf(STAY, SWITCH, STOP)

    /** Parses and validates a trip; malformed input throws instead of being stored. */
    fun parse(text: String): DemoTrip {
      val trip = DemoTrip(JSONObject(text))
      trip.id; trip.destination; trip.readyAt; trip.expiresAt; trip.revision
      for (key in listOf("headline", "alert", "reason", "transferOrigin", "instructions")) {
        trip.recommendation.getString(key)
      }
      trip.recommendation.getInt("stayMinutes")
      trip.recommendation.getInt("switchMinutes")
      require(trip.action == null || trip.action in actions) { "Unknown demo action" }
      return trip
    }

    /** Same URL as mapsDirections(..., web = true) in src/demo-journey.ts. */
    fun mapsDirections(from: String, to: String): String = Uri.Builder()
      .scheme("https").authority("www.google.com").path("/maps/dir/")
      .appendQueryParameter("api", "1")
      .appendQueryParameter("origin", from)
      .appendQueryParameter("destination", to)
      .appendQueryParameter("travelmode", "transit")
      .build().toString()
  }
}

/** App-private storage, readable after the first unlock like the iOS file protection class. */
class DemoTripStore(directory: File) {
  private val file = AtomicFile(File(directory, "StayOrSwitch/demo-trip.json"))

  fun read(): DemoTrip? {
    if (!file.baseFile.exists()) return null
    return DemoTrip.parse(String(file.readFully(), Charsets.UTF_8))
  }

  fun write(trip: DemoTrip) {
    file.baseFile.parentFile?.mkdirs()
    val stream = file.startWrite()
    try {
      stream.write(trip.encode().toByteArray(Charsets.UTF_8))
      file.finishWrite(stream)
    } catch (error: Exception) {
      file.failWrite(stream)
      throw error
    }
  }
}
