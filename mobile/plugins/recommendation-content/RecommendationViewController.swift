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
