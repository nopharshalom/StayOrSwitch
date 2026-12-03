package expo.modules.demodecisions

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import expo.modules.kotlin.exception.CodedException
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition

class DemoDecisionsModule : Module() {
  private val context: Context
    get() = appContext.reactContext ?: throw CodedException("React context is unavailable.")

  override fun definition() = ModuleDefinition {
    Name("DemoDecisions")
    Events("onHandoffProblem")

    // Android 13 shows the notification permission prompt only once a channel exists.
    OnCreate { appContext.reactContext?.let { DemoDecisions.createChannel(it) } }

    OnStartObserving { DemoDecisions.problemListener = { sendEvent("onHandoffProblem") } }
    OnStopObserving { DemoDecisions.problemListener = null }

    AsyncFunction("read") { DemoDecisions.read(context)?.encode() }

    AsyncFunction("migrate") { legacy: String ->
      if (DemoDecisions.read(context) == null) DemoDecisions.replace(context, DemoTrip.parse(legacy))
    }

    AsyncFunction("replace") { trip: String -> DemoDecisions.replace(context, DemoTrip.parse(trip)) }

    AsyncFunction("markScheduled") { id: String -> DemoDecisions.markScheduled(context, id) }

    // Like iOS, an in-app Switch opens revised directions right away.
    OnActivityEntersForeground { appContext.currentActivity?.let { DemoDecisions.openPendingSwitch(it) } }

    AsyncFunction("decide") { id: String, action: String ->
      if (action !in DemoTrip.actions) return@AsyncFunction null
      val decided = DemoDecisions.decide(context, id, action) ?: return@AsyncFunction null
      if (action == DemoTrip.SWITCH) appContext.currentActivity?.let { DemoDecisions.openPendingSwitch(it) }
      decided.encode()
    }

    AsyncFunction("retry") { id: String, browser: Boolean ->
      appContext.currentActivity?.let { DemoDecisions.retry(it, id, browser) }
    }

    AsyncFunction("takeProblem") { DemoDecisions.takeProblem() }

    // Android only: the native host schedules and posts the demo alert itself.
    AsyncFunction("schedule") { id: String -> DemoDecisions.schedule(context, id) }

    AsyncFunction("exactAlarmsAllowed") { DemoDecisions.exactAlarmsAllowed(context) }

    AsyncFunction("openExactAlarmSettings") {
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        val activity = appContext.currentActivity ?: throw CodedException("No activity is in front.")
        activity.startActivity(Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM,
          Uri.parse("package:${activity.packageName}")))
      }
    }

    AsyncFunction("openMaps") { url: String, browser: Boolean ->
      val activity = appContext.currentActivity ?: throw CodedException("No activity is in front.")
      if (!DemoDecisions.openMaps(activity, url, browser)) throw CodedException("Google Maps could not open.")
    }
  }
}
