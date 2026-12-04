import Foundation

struct DemoTrip: Codable {
  enum Action: String, Codable { case stay = "STAY", change = "SWITCH", stop = "STOP" }
  enum Handoff: String, Codable { case pending, claimed, opened, failed }

  struct Recommendation: Codable {
    let headline: String
    let alert: String
    let reason: String
    let transferOrigin: String
    let instructions: String
    let stayMinutes: Int
    let switchMinutes: Int
  }

  let id: String
  let origin: String
  let destination: String
  let recommendation: Recommendation
  let readyAt: Double
  let expiresAt: Double
  let recommendationId: String?
  let revision: Int?
  var scheduled: Bool
  var action: Action?
  var handoff: Handoff?

  func accepts(id: String, at now: Double) -> Bool {
    self.id == id && action == nil && readyAt <= now && now < expiresAt
  }

  func matches(requestId: String, tripId: String?, recommendationId: String?, revision: Int?) -> Bool {
    guard let savedRecommendation = self.recommendationId, let savedRevision = self.revision else { return false }
    return id == requestId && id == tripId && savedRecommendation == recommendationId && savedRevision == revision
  }

  func switchDirections(browser: Bool) -> URL? {
    transitDirections(origin: recommendation.transferOrigin, destination: destination, browser: browser)
  }
}

func transitDirections(origin: String, destination: String, browser: Bool) -> URL? {
    var url = URLComponents()
    url.scheme = browser ? "https" : "comgooglemaps"
    url.host = browser ? "www.google.com" : ""
    if browser { url.path = "/maps/dir/" }
    url.queryItems = [
      URLQueryItem(name: browser ? "origin" : "saddr", value: origin),
      URLQueryItem(name: browser ? "destination" : "daddr", value: destination),
      URLQueryItem(name: browser ? "travelmode" : "directionsmode", value: "transit")
    ]
    if browser { url.queryItems?.insert(URLQueryItem(name: "api", value: "1"), at: 0) }
    return url.url
}

struct DemoTripStore {
  let file: URL

  func read() throws -> DemoTrip? {
    do {
      return try JSONDecoder().decode(DemoTrip.self, from: Data(contentsOf: file))
    } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
      return nil
    }
  }

  func write(_ trip: DemoTrip) throws {
    try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
    try JSONEncoder().encode(trip).write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
  }
}
