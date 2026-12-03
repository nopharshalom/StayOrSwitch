package expo.modules.demodecisions

import android.app.Activity
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Bundle

/** Fires at readyAt and posts the alert if the trip is still waiting for an answer. */
class DemoAlertReceiver : BroadcastReceiver() {
  override fun onReceive(context: Context, intent: Intent) {
    val id = intent.getStringExtra(DemoDecisions.EXTRA_ID) ?: return
    DemoDecisions.createChannel(context)
    runCatching { DemoDecisions.postAlert(context, id) }
  }
}

/** Handles the Stay button in the background: the user stays in Google Maps. */
class DemoActionReceiver : BroadcastReceiver() {
  override fun onReceive(context: Context, intent: Intent) {
    runCatching { DemoDecisions.handleStay(context, intent) }
  }
}

/** Handles the Switch button. Android only lets an activity open Maps from a notification. */
class DemoSwitchActivity : Activity() {
  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    // A recreated activity must not replay an ambiguous Switch handoff.
    if (savedInstanceState == null) DemoDecisions.handleSwitch(this, intent)
    finish()
  }
}
