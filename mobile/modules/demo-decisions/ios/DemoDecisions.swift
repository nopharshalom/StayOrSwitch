import UIKit
import UserNotifications

@MainActor
public final class DemoDecisions: NSObject, UNUserNotificationCenterDelegate {
  public static let shared = DemoDecisions()

  static let category = "DEMO_TRIP_DECISION"
  static let stayAction = "DEMO_STAY"
  static let switchAction = "DEMO_SWITCH"
  nonisolated static let handoffProblem = Notification.Name("StayOrSwitchDemoHandoffProblem")

  private let store = DemoTripStore(file: URL.applicationSupportDirectory.appendingPathComponent("StayOrSwitch/demo-trip.json"))
  private weak var downstream: UNUserNotificationCenterDelegate?
  private var foregroundProblem: String?
  private var launchInProgress = false

  public func install() {
    let center = UNUserNotificationCenter.current()
    if center.delegate !== self {
      downstream = center.delegate
      center.delegate = self
    }
  }

  func read() throws -> DemoTrip? { try store.read() }

  func replace(_ trip: DemoTrip) throws {
    let previous = try store.read()
    try store.write(trip)
    foregroundProblem = nil
    if let previous, previous.id != trip.id { clearAlert(previous.id) }
  }

  func markScheduled(id: String) throws {
    guard var trip = try store.read(), trip.id == id, trip.action == nil else { return }
    trip.scheduled = true
    try store.write(trip)
  }

  func decide(id: String, action: DemoTrip.Action) throws -> DemoTrip? {
    guard var trip = try store.read(), trip.id == id, trip.action == nil,
          action == .stop || trip.accepts(id: id, at: now) else { return nil }
    trip.action = action
    if action == .change { trip.handoff = .pending }
    try store.write(trip)
    clearAlert(id)
    if action == .change { openPendingSwitch() }
    return trip
  }

  public func receiveSceneResponse(_ response: UNNotificationResponse) {
    let request = response.notification.request
    if request.content.categoryIdentifier == ControlledDecisions.category {
      if !ControlledDecisions.shared.handle(response), response.actionIdentifier == UNNotificationDefaultActionIdentifier {
        downstream?.userNotificationCenter?(UNUserNotificationCenter.current(), didReceive: response, withCompletionHandler: {})
      }
      return
    }
    guard request.content.categoryIdentifier == Self.category else { return }
    if !handleDemoAction(response), response.actionIdentifier == UNNotificationDefaultActionIdentifier {
      downstream?.userNotificationCenter?(UNUserNotificationCenter.current(), didReceive: response, withCompletionHandler: {})
    }
  }

  public func openPendingSwitch() {
    ControlledDecisions.shared.becameActive()
    guard !launchInProgress, let trip = try? store.read(), trip.handoff == .pending else { return }
    launch(trip, browser: false)
  }

  func retry(id: String, browser: Bool) {
    guard !launchInProgress, let trip = try? store.read(), trip.id == id,
          trip.handoff == .failed || trip.handoff == .claimed else { return }
    launch(trip, browser: browser)
  }

  func takeProblem() -> String? {
    defer { foregroundProblem = nil }
    return foregroundProblem
  }

  private var now: Double { Date().timeIntervalSince1970 * 1_000 }

  private func clearAlert(_ id: String) {
    let center = UNUserNotificationCenter.current()
    center.removePendingNotificationRequests(withIdentifiers: [id])
    center.removeDeliveredNotifications(withIdentifiers: [id])
  }

  private func reportProblem(_ id: String) {
    foregroundProblem = id
    NotificationCenter.default.post(name: Self.handoffProblem, object: nil)
  }

  private func launch(_ trip: DemoTrip, browser: Bool) {
    let application = UIApplication.shared
    let active = application.applicationState == .active ||
      application.connectedScenes.contains { $0.activationState == .foregroundActive }
    guard active else { return }
    var claimed = trip
    guard now < trip.expiresAt else {
      claimed.handoff = .failed
      try? store.write(claimed)
      reportProblem(trip.id)
      return
    }
    do {
      claimed.handoff = .claimed
      try store.write(claimed)
    } catch {
      reportProblem(trip.id)
      return
    }

    guard let directions = trip.switchDirections(browser: browser) else {
      finishLaunch(id: trip.id, opened: false)
      return
    }

    launchInProgress = true
    application.open(directions, options: [:]) { opened in
      Task { @MainActor in self.finishLaunch(id: trip.id, opened: opened) }
    }
  }

  private func finishLaunch(id: String, opened: Bool) {
    launchInProgress = false
    guard var trip = try? store.read(), trip.id == id, trip.handoff == .claimed else { return }
    trip.handoff = opened ? .opened : .failed
    try? store.write(trip)
    if !opened { reportProblem(id) }
  }

  private func handleDemoAction(_ response: UNNotificationResponse) -> Bool {
    let request = response.notification.request
    let actionId = response.actionIdentifier
    guard request.content.categoryIdentifier == Self.category,
          actionId == Self.stayAction || actionId == Self.switchAction else { return false }
    let id = request.identifier
    let info = request.content.userInfo
    do {
      guard let trip = try store.read(),
            trip.matches(requestId: id, tripId: info["tripId"] as? String,
                         recommendationId: info["recommendationId"] as? String,
                         revision: info["revision"] as? Int) else {
        clearAlert(id)
        if actionId == Self.switchAction { reportProblem(id) }
        return true
      }
      // The same response can arrive through both the notification delegate and the scene.
      if trip.action != nil { return true }
      if try decide(id: id, action: actionId == Self.stayAction ? .stay : .change) == nil {
        clearAlert(id)
        if actionId == Self.switchAction { reportProblem(id) }
      }
    } catch {
      if actionId == Self.switchAction { reportProblem(id) }
    }
    return true
  }

  public nonisolated func userNotificationCenter(
    _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
    withCompletionHandler completion: @escaping @Sendable () -> Void
  ) {
    Task { @MainActor in
      if ControlledDecisions.shared.handle(response) || self.handleDemoAction(response) { completion(); return }
      if let downstream = self.downstream,
         downstream.userNotificationCenter?(center, didReceive: response, withCompletionHandler: completion) != nil { return }
      completion()
    }
  }

  public nonisolated func userNotificationCenter(
    _ center: UNUserNotificationCenter, willPresent notification: UNNotification,
    withCompletionHandler completion: @escaping @Sendable (UNNotificationPresentationOptions) -> Void
  ) {
    Task { @MainActor in
      if let downstream = self.downstream,
         downstream.userNotificationCenter?(center, willPresent: notification, withCompletionHandler: completion) != nil { return }
      completion([])
    }
  }

  public nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, openSettingsFor notification: UNNotification?) {
    Task { @MainActor in self.downstream?.userNotificationCenter?(center, openSettingsFor: notification) }
  }
}
