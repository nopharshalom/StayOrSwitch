import UIKit
import UserNotifications
import UserNotificationsUI

final class RecommendationViewController: UIViewController, UNNotificationContentExtension {
  private let card = UIStackView()
  private var expiryTimer: Timer?

  override func viewDidLoad() {
    super.viewDidLoad()
    view.backgroundColor = .systemBackground
    card.axis = .vertical
    card.spacing = 9
    card.translatesAutoresizingMaskIntoConstraints = false
    view.addSubview(card)
    NSLayoutConstraint.activate([
      card.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 16),
      card.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -16),
      card.topAnchor.constraint(equalTo: view.topAnchor, constant: 14)
    ])
  }

  override func viewDidLayoutSubviews() {
    super.viewDidLayoutSubviews()
    let width = view.bounds.width
    guard width > 32 else { return }
    let size = card.systemLayoutSizeFitting(
      CGSize(width: width - 32, height: UIView.layoutFittingCompressedSize.height),
      withHorizontalFittingPriority: .required, verticalFittingPriority: .fittingSizeLevel
    )
    let preferred = CGSize(width: width, height: ceil(size.height) + 28)
    if preferredContentSize != preferred { preferredContentSize = preferred }
  }

  func didReceive(_ notification: UNNotification) {
    loadViewIfNeeded()
    expiryTimer?.invalidate()
    let content = notification.request.content
    let data = content.userInfo
    if content.categoryIdentifier == "SOS_CONTROLLED_DECISION_V1" {
      displayControlled(data)
      return
    }
    guard data["schema"] as? Int == 1,
          let expiry = data["expiresAt"] as? Double,
          let current = data["currentLine"] as? String,
          let alternative = data["alternativeLine"] as? String,
          let direction = data["direction"] as? String,
          let reason = data["reason"] as? String,
          let stay = data["stayMinutes"] as? Int,
          let change = data["switchMinutes"] as? Int else {
      display([label(content.title, .headline), label(content.body, .body)])
      return
    }

    let remaining = expiry / 1_000 - Date().timeIntervalSince1970
    guard remaining > 0 else { displayExpired(); return }
    display([
      label(content.title, .headline),
      label("Save about \(stay - change) min", .title2, color: .systemGreen),
      lineRow(current, "Stay · \(stay) min remaining", color: .systemYellow, textColor: .black),
      lineRow(alternative, "Switch · \(change) min remaining", color: .systemPurple, textColor: .white),
      label(direction, .subheadline),
      label(reason, .footnote, color: .secondaryLabel),
      label("Google Maps shows transit options. Look for the Manhattan-bound 7.", .footnote, color: .secondaryLabel)
    ])
    expiryTimer = .scheduledTimer(withTimeInterval: remaining, repeats: false) { [weak self] _ in
      Task { @MainActor in self?.displayExpired() }
    }
  }

  private func displayControlled(_ data: [AnyHashable: Any]) {
    guard data["schema"] as? Int == 1, data["kind"] as? String == "controlled_test",
          let deadline = data["deadline"] as? Double,
          let current = data["currentLine"] as? String,
          let alternative = data["alternativeLine"] as? String,
          let stay = data["stayMinutes"] as? Int, (1...180).contains(stay),
          let change = data["switchMinutes"] as? Int, (1...180).contains(change),
          let station = data["station"] as? String,
          let direction = data["direction"] as? String,
          let reason = data["reason"] as? String,
          let destination = data["destination"] as? String,
          destination == "Times Square–42 St, Manhattan, NY",
          [current, alternative].allSatisfy({ $0.range(of: "^[A-Z0-9]{1,3}$", options: .regularExpression) != nil }),
          [station, direction, reason].allSatisfy({ !$0.isEmpty && $0.count <= 200 }) else {
      display([label("StayOrSwitch test unavailable", .headline)])
      extensionContext?.notificationActions = []
      return
    }
    let remaining = deadline - Date().timeIntervalSince1970
    guard remaining > 0 else { displayExpired(); return }
    let colors: [String: UIColor] = ["N": .systemYellow, "Q": .systemYellow, "R": .systemYellow,
      "W": .systemYellow, "7": .systemPurple, "1": .systemRed, "2": .systemRed, "3": .systemRed,
      "4": .systemGreen, "5": .systemGreen, "6": .systemGreen]
    func row(_ line: String, _ text: String) -> UIStackView {
      lineRow(line, text, color: colors[line] ?? .systemGray,
              textColor: colors[line] == .systemYellow ? .black : .white)
    }
    let difference = stay - change
    let savings = difference > 0 ? "Simulated savings · \(difference) min" : "No simulated savings"
    display([
      label("StayOrSwitch test", .headline),
      label(savings, .title2, color: .systemGreen),
      row(current, "Stay · \(stay) min remaining"),
      row(alternative, "Switch · \(change) min remaining"),
      label(station, .subheadline), label(direction, .subheadline),
      label(destination, .footnote), label(reason, .footnote, color: .secondaryLabel),
      label("Expires \(Date(timeIntervalSince1970: deadline).formatted(date: .omitted, time: .shortened))",
            .footnote, color: .secondaryLabel)
    ])
    expiryTimer = .scheduledTimer(withTimeInterval: remaining, repeats: false) { [weak self] _ in
      Task { @MainActor in self?.displayExpired() }
    }
  }

  func didReceive(
    _ response: UNNotificationResponse,
    completionHandler completion: @escaping (UNNotificationContentExtensionResponseOption) -> Void
  ) {
    completion(.dismissAndForwardAction)
  }

  private func displayExpired() {
    display([label("This recommendation expired", .headline)])
    extensionContext?.notificationActions = []
  }

  private func display(_ views: [UIView]) {
    card.arrangedSubviews.forEach { $0.removeFromSuperview() }
    views.forEach { card.addArrangedSubview($0) }
    view.setNeedsLayout()
  }

  private func label(_ text: String, _ style: UIFont.TextStyle, color: UIColor = .label) -> UILabel {
    let label = UILabel()
    label.text = text
    label.textColor = color
    label.font = .preferredFont(forTextStyle: style)
    label.adjustsFontForContentSizeCategory = true
    label.numberOfLines = 0
    return label
  }

  private func lineRow(_ line: String, _ text: String, color: UIColor, textColor: UIColor) -> UIStackView {
    let badge = label(line, .subheadline, color: textColor)
    badge.textAlignment = .center
    badge.backgroundColor = color
    badge.layer.cornerRadius = 14
    badge.clipsToBounds = true
    badge.accessibilityLabel = "\(line) train"
    badge.widthAnchor.constraint(greaterThanOrEqualToConstant: 28).isActive = true
    badge.heightAnchor.constraint(greaterThanOrEqualToConstant: 28).isActive = true
    badge.setContentHuggingPriority(.required, for: .horizontal)

    let row = UIStackView(arrangedSubviews: [badge, label(text, .subheadline)])
    row.alignment = .center
    row.spacing = 8
    return row
  }
}
