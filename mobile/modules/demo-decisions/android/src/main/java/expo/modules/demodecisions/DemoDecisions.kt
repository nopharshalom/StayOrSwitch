package expo.modules.demodecisions

import android.app.Activity
import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.graphics.drawable.Icon
import android.net.Uri
import android.os.Build
import android.widget.RemoteViews

/**
 * Android counterpart of DemoDecisions.swift. The native host owns the demo trip,
 * the scheduled alert and the Stay/Switch decisions, so the notification buttons
 * work while Google Maps is in front and when JavaScript is not running.
 */
object DemoDecisions {
  const val CHANNEL = "demo-recommendations"
  const val MAPS_PACKAGE = "com.google.android.apps.maps"
  const val EXTRA_ID = "id"
  const val EXTRA_TRIP = "tripId"
  const val EXTRA_RECOMMENDATION = "recommendationId"
  const val EXTRA_REVISION = "revision"
  private const val NOTIFICATION = 1
  // Matches "scheme" in app.json; expo-router opens /recommendation?id=…
  private const val APP_SCHEME = "stayorswitch"

  private var foregroundProblem: String? = null
  @Volatile var problemListener: (() -> Unit)? = null

  private fun store(context: Context) = DemoTripStore(context.filesDir)
  private val now: Double get() = System.currentTimeMillis().toDouble()

  @Synchronized fun read(context: Context): DemoTrip? = store(context).read()

  @Synchronized fun replace(context: Context, trip: DemoTrip) {
    val previous = store(context).read()
    store(context).write(trip)
    foregroundProblem = null
    if (previous != null && previous.id != trip.id) clearAlert(context, previous.id)
  }

  @Synchronized fun markScheduled(context: Context, id: String) {
    val trip = store(context).read() ?: return
    if (trip.id != id || trip.action != null) return
    trip.scheduled = true
    store(context).write(trip)
  }

  @Synchronized fun decide(context: Context, id: String, action: String): DemoTrip? {
    val trip = store(context).read() ?: return null
    if (trip.id != id || trip.action != null) return null
    if (action != DemoTrip.STOP && !trip.accepts(id, now)) return null
    trip.action = action
    if (action == DemoTrip.SWITCH) trip.handoff = "pending"
    store(context).write(trip)
    clearAlert(context, id)
    return trip
  }

  @Synchronized fun takeProblem(): String? = foregroundProblem.also { foregroundProblem = null }

  fun reportProblem(id: String) {
    synchronized(this) { foregroundProblem = id }
    problemListener?.invoke()
  }

  // Scheduling

  fun createChannel(context: Context) {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
    val channel = NotificationChannel(CHANNEL, "Demo recommendations", NotificationManager.IMPORTANCE_HIGH)
    channel.description = "Simulated Stay or Switch alerts for the Times Square demo."
    context.getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
  }

  fun exactAlarmsAllowed(context: Context): Boolean =
    Build.VERSION.SDK_INT < Build.VERSION_CODES.S ||
      context.getSystemService(AlarmManager::class.java).canScheduleExactAlarms()

  /** Schedules the alert at readyAt. Returns whether Android will deliver it on time. */
  @Synchronized fun schedule(context: Context, id: String): Boolean {
    val trip = store(context).read()
    require(trip != null && trip.id == id && trip.action == null) { "The demo trip changed." }
    val alarms = context.getSystemService(AlarmManager::class.java)
    val trigger = trip.readyAt.toLong()
    val operation = alarmIntent(context, id, PendingIntent.FLAG_UPDATE_CURRENT)!!
    val exact = exactAlarmsAllowed(context)
    if (exact) alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, trigger, operation)
    else alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, trigger, operation)
    return exact
  }

  private fun alarmIntent(context: Context, id: String, flags: Int): PendingIntent? =
    PendingIntent.getBroadcast(
      context, 0,
      Intent(context, DemoAlertReceiver::class.java)
        .setData(Uri.fromParts("stayorswitch-demo", "alert/$id", null))
        .putExtra(EXTRA_ID, id),
      flags or PendingIntent.FLAG_IMMUTABLE,
    )

  private fun clearAlert(context: Context, id: String) {
    alarmIntent(context, id, PendingIntent.FLAG_NO_CREATE)?.let {
      context.getSystemService(AlarmManager::class.java).cancel(it)
      it.cancel()
    }
    context.getSystemService(NotificationManager::class.java).cancel(id, NOTIFICATION)
  }

  // Notification

  fun postAlert(context: Context, id: String) {
    val trip = synchronized(this) { store(context).read() } ?: return
    val remaining = trip.expiresAt - now
    if (trip.id != id || trip.action != null || remaining <= 0) return

    val current = trip.display("currentLine") ?: "current"
    val alternative = trip.display("alternativeLine") ?: "alternative"
    val stay = trip.recommendation.getInt("stayMinutes")
    val change = trip.recommendation.getInt("switchMinutes")
    val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) Notification.Builder(context, CHANNEL)
    else @Suppress("DEPRECATION") Notification.Builder(context).setPriority(Notification.PRIORITY_HIGH)

    val headline = trip.recommendation.getString("headline")
    val expanded = RemoteViews(context.packageName, R.layout.stayorswitch_demo_decision).apply {
      // The custom expanded view replaces the system title, so it carries the headline itself.
      setTextViewText(R.id.stayorswitch_headline, headline)
      setTextViewText(R.id.stayorswitch_saving, "Save about ${stay - change} min")
      setTextViewText(R.id.stayorswitch_current_badge, current)
      setContentDescription(R.id.stayorswitch_current_badge, "$current train")
      setTextViewText(R.id.stayorswitch_current_text, "Stay · $stay min remaining")
      setTextViewText(R.id.stayorswitch_alternative_badge, alternative)
      setContentDescription(R.id.stayorswitch_alternative_badge, "$alternative train")
      setTextViewText(R.id.stayorswitch_alternative_text, "Switch · $change min remaining")
      setTextViewText(R.id.stayorswitch_direction, trip.display("direction") ?: "")
      setTextViewText(R.id.stayorswitch_reason, trip.recommendation.getString("reason"))
      setTextViewText(R.id.stayorswitch_hint,
        "Google Maps shows transit options. Look for the Manhattan-bound $alternative.")
    }

    val notification = builder
      .setSmallIcon(R.drawable.stayorswitch_notification)
      .setColor(0xFF0039A6.toInt())
      .setContentTitle(headline)
      .setContentText("Demo · ${trip.recommendation.getString("alert")}")
      .setStyle(Notification.DecoratedCustomViewStyle())
      .setCustomBigContentView(expanded)
      .setCategory(Notification.CATEGORY_RECOMMENDATION)
      .setVisibility(Notification.VISIBILITY_PUBLIC)
      .setAutoCancel(true)
      .setOnlyAlertOnce(true)
      .setContentIntent(openRecommendation(context, id))
      .addAction(action(context, "Stay on $current", actionIntent(context, trip, DemoTrip.STAY)))
      .addAction(action(context, "Switch to $alternative", switchIntent(context, trip)))
      .apply { if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) setTimeoutAfter(remaining.toLong()) }
      .build()
    context.getSystemService(NotificationManager::class.java).notify(id, NOTIFICATION, notification)
  }

  private fun action(context: Context, title: String, intent: PendingIntent) =
    Notification.Action.Builder(Icon.createWithResource(context, R.drawable.stayorswitch_notification), title, intent).build()

  private fun Intent.withTrip(trip: DemoTrip): Intent = this
    .putExtra(EXTRA_ID, trip.id)
    .putExtra(EXTRA_TRIP, trip.id)
    .putExtra(EXTRA_RECOMMENDATION, trip.recommendationId)
    .putExtra(EXTRA_REVISION, trip.revision ?: -1)

  private fun actionIntent(context: Context, trip: DemoTrip, action: String) = PendingIntent.getBroadcast(
    context, 0,
    Intent(context, DemoActionReceiver::class.java)
      .setData(Uri.fromParts("stayorswitch-demo", "${action.lowercase()}/${trip.id}", null))
      .withTrip(trip),
    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
  )

  private fun switchIntent(context: Context, trip: DemoTrip) = PendingIntent.getActivity(
    context, 0,
    Intent(context, DemoSwitchActivity::class.java)
      .setData(Uri.fromParts("stayorswitch-demo", "switch/${trip.id}", null))
      .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
      .withTrip(trip),
    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
  )

  private fun recommendationLink(context: Context, id: String) =
    Intent(Intent.ACTION_VIEW, Uri.parse("$APP_SCHEME://recommendation?id=${Uri.encode(id)}"))
      .setPackage(context.packageName)
      .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

  /** A normal tap opens the in-app recommendation, like the iOS fallback. */
  private fun openRecommendation(context: Context, id: String) = PendingIntent.getActivity(
    context, 0, recommendationLink(context, id),
    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
  )

  // Notification responses

  private fun Intent.matches(trip: DemoTrip?, id: String): Boolean {
    val revision = getIntExtra(EXTRA_REVISION, -1)
    return trip != null && trip.matches(id, getStringExtra(EXTRA_TRIP), getStringExtra(EXTRA_RECOMMENDATION),
      if (revision < 0) null else revision)
  }

  /** Records Stay from the notification without bringing the app forward. */
  fun handleStay(context: Context, intent: Intent) {
    val id = intent.getStringExtra(EXTRA_ID) ?: return
    synchronized(this) {
      val trip = store(context).read()
      if (!intent.matches(trip, id)) { clearAlert(context, id); return }
      if (trip!!.action != null) return
      if (decide(context, id, DemoTrip.STAY) == null) clearAlert(context, id)
    }
  }

  /** Records Switch and opens revised directions from the activity in front. */
  fun handleSwitch(activity: Activity, intent: Intent) {
    val id = intent.getStringExtra(EXTRA_ID) ?: return
    val decided = synchronized(this) {
      val trip = store(activity).read()
      if (!intent.matches(trip, id)) { clearAlert(activity, id); null }
      else if (trip!!.action != null) return
      else decide(activity, id, DemoTrip.SWITCH).also { if (it == null) clearAlert(activity, id) }
    }
    if (decided == null || !launch(activity, decided, browser = false)) {
      reportProblem(id)
      activity.startActivity(recommendationLink(activity, id))
    }
  }

  /** Opens Maps for a Switch recorded in the app, as openPendingSwitch does on iOS. */
  fun openPendingSwitch(activity: Activity) {
    // Check and claim together so a second caller cannot open Maps again.
    val trip = synchronized(this) {
      val pending = store(activity).read()?.takeIf { it.handoff == "pending" } ?: return
      pending.handoff = "claimed"
      store(activity).write(pending)
      pending
    }
    if (!launch(activity, trip, browser = false)) reportProblem(trip.id)
  }

  fun retry(activity: Activity, id: String, browser: Boolean) {
    val trip = synchronized(this) { store(activity).read() } ?: return
    if (trip.id != id || (trip.handoff != "failed" && trip.handoff != "claimed")) return
    if (!launch(activity, trip, browser)) reportProblem(id)
  }

  /** Claims the handoff, then opens Google Maps. Returns false when Maps could not open. */
  private fun launch(activity: Activity, trip: DemoTrip, browser: Boolean): Boolean {
    synchronized(this) {
      if (now >= trip.expiresAt) {
        trip.handoff = "failed"
        runCatching { store(activity).write(trip) }
        return false
      }
      trip.handoff = "claimed"
      try { store(activity).write(trip) } catch (error: Exception) { return false }
    }
    val opened = openMaps(activity, trip.switchDirections(), browser)
    synchronized(this) {
      val latest = store(activity).read()
      if (latest != null && latest.id == trip.id && latest.handoff == "claimed") {
        latest.handoff = if (opened) "opened" else "failed"
        runCatching { store(activity).write(latest) }
      }
    }
    return opened
  }

  /**
   * Opens the Google Maps app, or the browser when asked. Maps is single-task and keeps
   * its open directions when a new link arrives at the existing screen, so the Maps
   * task is restarted to show the new route (e.g. from Queensboro Plaza after Switch).
   */
  fun openMaps(activity: Activity, url: String, browser: Boolean): Boolean {
    val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url))
    if (!browser) {
      intent.setPackage(MAPS_PACKAGE)
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)
    }
    return try {
      activity.startActivity(intent)
      true
    } catch (error: ActivityNotFoundException) {
      false
    }
  }
}
