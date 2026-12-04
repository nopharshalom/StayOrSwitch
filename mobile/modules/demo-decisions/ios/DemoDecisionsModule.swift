import ExpoModulesCore
import Foundation

public final class DemoDecisionsModule: Module {
  private var observer: NSObjectProtocol?
  private var controlledObserver: NSObjectProtocol?

  public func definition() -> ModuleDefinition {
    Name("DemoDecisions")
    Events("onHandoffProblem", "onControlledProblem")

    OnStartObserving { [weak self] in
      self?.observer = NotificationCenter.default.addObserver(
        forName: DemoDecisions.handoffProblem, object: nil, queue: .main
      ) { [weak self] _ in self?.sendEvent("onHandoffProblem") }
      self?.controlledObserver = NotificationCenter.default.addObserver(
        forName: ControlledDecisions.problem, object: nil, queue: .main
      ) { [weak self] _ in self?.sendEvent("onControlledProblem") }
    }
    OnStopObserving {
      if let observer = self.observer { NotificationCenter.default.removeObserver(observer) }
      self.observer = nil
      if let controlledObserver = self.controlledObserver {
        NotificationCenter.default.removeObserver(controlledObserver)
      }
      self.controlledObserver = nil
    }

    AsyncFunction("takeControlledProblem") { () async -> Bool in
      await ControlledDecisions.shared.takeProblem()
    }

    AsyncFunction("enrollControlled") { (base: String, token: String, device: String?, environment: String) in
      try await ControlledDecisions.shared.enroll(base: base, bearer: token, token: device, environment: environment)
    }

    AsyncFunction("readControlled") { () -> String? in
      try await ControlledDecisions.shared.snapshot()
    }

    AsyncFunction("stopControlled") { (revoke: Bool) in
      try await ControlledDecisions.shared.stop(revoke: revoke)
    }

    AsyncFunction("chooseControlled") { (action: String) in
      try await ControlledDecisions.shared.choose(action)
    }

    AsyncFunction("retryControlled") { (browser: Bool) in
      await ControlledDecisions.shared.retry(browser: browser)
    }

    AsyncFunction("refreshControlledRegistration") { (token: String, environment: String) in
      try await ControlledDecisions.shared.refreshRegistration(token: token, environment: environment)
    }

    AsyncFunction("read") { () -> String? in
      try MainActor.assumeIsolated { try self.encode(DemoDecisions.shared.read()) }
    }.runOnQueue(.main)

    AsyncFunction("migrate") { (legacy: String) in
      try MainActor.assumeIsolated {
        if try DemoDecisions.shared.read() == nil {
          try DemoDecisions.shared.replace(self.decode(legacy))
        }
      }
    }.runOnQueue(.main)

    AsyncFunction("replace") { (trip: String) in
      try MainActor.assumeIsolated { try DemoDecisions.shared.replace(self.decode(trip)) }
    }.runOnQueue(.main)

    AsyncFunction("markScheduled") { (id: String) in
      try MainActor.assumeIsolated { try DemoDecisions.shared.markScheduled(id: id) }
    }.runOnQueue(.main)

    AsyncFunction("decide") { (id: String, action: String) -> String? in
      try MainActor.assumeIsolated {
        guard let action = DemoTrip.Action(rawValue: action) else { return nil }
        return try self.encode(DemoDecisions.shared.decide(id: id, action: action))
      }
    }.runOnQueue(.main)

    AsyncFunction("retry") { (id: String, browser: Bool) in
      MainActor.assumeIsolated { DemoDecisions.shared.retry(id: id, browser: browser) }
    }.runOnQueue(.main)

    AsyncFunction("takeProblem") { () -> String? in
      MainActor.assumeIsolated { DemoDecisions.shared.takeProblem() }
    }.runOnQueue(.main)
  }

  private func encode(_ trip: DemoTrip?) throws -> String? {
    guard let trip else { return nil }
    return String(decoding: try JSONEncoder().encode(trip), as: UTF8.self)
  }

  private func decode(_ trip: String) throws -> DemoTrip {
    try JSONDecoder().decode(DemoTrip.self, from: Data(trip.utf8))
  }
}
