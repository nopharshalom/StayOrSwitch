import ExpoModulesCore
import Foundation

private struct StartSessionArgs: Decodable {
  let tripId: String
  let routeVersion: Int
  let apiBaseUrl: String
  let token: String
  let expiresAt: Double
}

public final class TripLocationModule: Module {
  private var observer: NSObjectProtocol?

  public func definition() -> ModuleDefinition {
    Name("TripLocation")
    Events("onStatusChanged")

    OnStartObserving { [weak self] in
      self?.observer = NotificationCenter.default.addObserver(
        forName: TripLocationManager.statusChanged, object: nil, queue: .main
      ) { [weak self] _ in
        Task { @MainActor in
          if let json = try? self?.encode(TripLocationManager.shared.currentSnapshot()) {
            self?.sendEvent("onStatusChanged", ["snapshot": json])
          }
        }
      }
    }

    OnStopObserving {
      if let observer = self.observer { NotificationCenter.default.removeObserver(observer) }
      self.observer = nil
    }

    AsyncFunction("requestWhenInUseAsync") { (promise: Promise) in
      Task { @MainActor in
        TripLocationManager.shared.requestWhenInUseIfNeeded { granted in
          promise.resolve(granted)
        }
      }
    }

    AsyncFunction("startSession") { (argsJson: String) -> String in
      let args = try JSONDecoder().decode(StartSessionArgs.self, from: Data(argsJson.utf8))
      return try MainActor.assumeIsolated {
        let snap = try TripLocationManager.shared.startSession(
          tripId: args.tripId,
          routeVersion: args.routeVersion,
          apiBaseUrl: args.apiBaseUrl,
          token: args.token,
          expiresAt: args.expiresAt
        )
        return try self.encode(snap)
      }
    }.runOnQueue(.main)

    AsyncFunction("stopSession") { (tripId: String, serverConfirmed: Bool) -> String in
      try MainActor.assumeIsolated {
        try self.encode(TripLocationManager.shared.stopSession(tripId: tripId, serverConfirmed: serverConfirmed))
      }
    }.runOnQueue(.main)

    AsyncFunction("markServerStopConfirmed") { (tripId: String) in
      MainActor.assumeIsolated {
        TripLocationManager.shared.markServerStopConfirmed(tripId: tripId)
      }
    }.runOnQueue(.main)

    AsyncFunction("reconcileTripState") { (tripId: String, lifecycle: String, routeVersion: Int, expiresAt: Double) -> String in
      try MainActor.assumeIsolated {
        try self.encode(TripLocationManager.shared.reconcileTripState(
          tripId: tripId, lifecycle: lifecycle, routeVersion: routeVersion, expiresAt: expiresAt
        ))
      }
    }.runOnQueue(.main)

    AsyncFunction("flushPending") {
      MainActor.assumeIsolated {
        TripLocationManager.shared.flushPending(force: true)
      }
    }.runOnQueue(.main)

    AsyncFunction("getStatus") { () -> String in
      try MainActor.assumeIsolated {
        try self.encode(TripLocationManager.shared.currentSnapshot())
      }
    }.runOnQueue(.main)
  }

  private func encode<T: Encodable>(_ value: T) throws -> String {
    String(decoding: try JSONEncoder().encode(value), as: UTF8.self)
  }
}
