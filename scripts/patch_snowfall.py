#!/usr/bin/env python3
"""Add an in-app snowfall overlay and its Settings screen to Telegram-iOS.

The overlay lives in AppDelegate.swift (TelegramUI module); the Settings
controller lives in PeerInfoSettingsItems.swift (PeerInfoScreen module).
They must be in the SAME module where each is referenced, because Swift
does not see internal types across Bazel modules.

Only two already-compiled Swift files are touched, so no Bazel BUILD edits are
needed. The overlay is a transparent UIView installed on the application's
key window: it never leaves the app and never intercepts touches.
"""

import pathlib
import sys

ROOT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None

APP_DELEGATE = "submodules/TelegramUI/Sources/AppDelegate.swift"
SETTINGS_ITEMS = "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoSettingsItems.swift"

MARKER = "KiteGrams: snowfall overlay"

INSTALL_ANCHOR = "        self.nativeWindow = window\n"
INSTALL_NEW = """        self.nativeWindow = window
        KiteGramsSnowfall.shared.install(in: window)
"""

# Anchor MUST include the whole Saved Messages item, not just its opening
# line. An earlier version stopped at the opening `{` and inserted the
# snowfall row INSIDE the savedMessages action closure. It still compiled and
# passed a naive grep check, but the row was only appended when the user
# tapped "Saved Messages" and immediately navigated away -- so it was never
# visible in Settings. That is why the user kept reporting "снежинок нет".
ROW_ANCHOR = '''    items[.shortcuts]!.append(PeerInfoScreenDisclosureItem(id: 1, text: presentationData.strings.Settings_SavedMessages, icon: PresentationResourcesSettings.savedMessages, action: {
        interaction.openSettings(.savedMessages)
    }))
'''
ROW_NEW = ROW_ANCHOR + '''    items[.shortcuts]!.append(PeerInfoScreenDisclosureItem(id: 90, text: "❄️ Снежинки", icon: PresentationResourcesSettings.appearance, action: {
        context.sharedContext.mainWindow?.present(KiteGramsSnowfallSettingsController(navigationBarPresentationData: nil), on: .root)
    }))
'''

# Lives in AppDelegate.swift. Only the overlay and its singleton are here;
# the Settings controller is appended to PeerInfoSettingsItems.swift below.
OVERLAY_SOURCE = '''
// KiteGrams: snowfall overlay. Everything stays inside the application window.
private final class KiteGramsSnowfallView: UIView {
    private struct Flake {
        var x: CGFloat
        var y: CGFloat
        var radius: CGFloat
        var speed: CGFloat
        var drift: CGFloat
        var phase: CGFloat
        var alpha: CGFloat
    }

    private var flakes: [Flake] = []
    private var displayLink: CADisplayLink?
    private var lastTimestamp: CFTimeInterval = 0
    private var sizeScale: CGFloat = 1.0
    private var speedScale: CGFloat = 1.0
    private var targetCount: Int = 80
    private var wind: CGFloat = 0

    override init(frame: CGRect) {
        super.init(frame: frame)
        self.isUserInteractionEnabled = false
        self.isOpaque = false
        self.backgroundColor = .clear
        self.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        self.reload()
        NotificationCenter.default.addObserver(self, selector: #selector(self.reload), name: NSNotification.Name("KiteGramsSnowfallChanged"), object: nil)
        let link = CADisplayLink(target: self, selector: #selector(self.tick(_:)))
        link.add(to: .main, forMode: .common)
        self.displayLink = link
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    deinit {
        self.displayLink?.invalidate()
        NotificationCenter.default.removeObserver(self)
    }

    @objc private func reload() {
        let defaults = UserDefaults.standard
        let enabled = defaults.object(forKey: "kg_snow_enabled") as? Bool ?? false
        let size = defaults.object(forKey: "kg_snow_size") as? Double ?? 0.45
        let speed = defaults.object(forKey: "kg_snow_speed") as? Double ?? 0.35
        let density = defaults.object(forKey: "kg_snow_density") as? Double ?? 0.50
        let windValue = defaults.object(forKey: "kg_snow_wind") as? Double ?? 0.30
        self.sizeScale = 0.6 + CGFloat(size) * 1.4
        self.speedScale = 0.5 + CGFloat(speed) * 1.5
        self.wind = (CGFloat(windValue) - 0.5) * 70.0
        self.targetCount = enabled ? Int(24 + density * 196) : 0
        if self.flakes.count > self.targetCount {
            self.flakes.removeLast(self.flakes.count - self.targetCount)
        }
        while self.flakes.count < self.targetCount {
            let radius = (1.2 + CGFloat.random(in: 0 ... 2.2)) * self.sizeScale
            self.flakes.append(Flake(
                x: CGFloat.random(in: 0 ... max(1, self.bounds.width)),
                y: CGFloat.random(in: -self.bounds.height ... 0),
                radius: radius,
                speed: (28 + CGFloat.random(in: 0 ... 70)) * self.speedScale,
                drift: 0.6 + CGFloat.random(in: 0 ... 0.8),
                phase: CGFloat.random(in: 0 ... 6.28),
                alpha: 0.35 + CGFloat.random(in: 0 ... 0.45)
            ))
        }
        self.isHidden = !enabled
        self.setNeedsDisplay()
    }

    @objc private func tick(_ link: CADisplayLink) {
        if self.isHidden { return }
        if self.lastTimestamp == 0 {
            self.lastTimestamp = link.timestamp
            return
        }
        var dt = CGFloat(link.timestamp - self.lastTimestamp)
        self.lastTimestamp = link.timestamp
        if dt > 0.1 { dt = 1.0 / 60.0 }
        let w = self.bounds.width
        let h = self.bounds.height
        for i in self.flakes.indices {
            self.flakes[i].phase += dt * 1.4
            self.flakes[i].y += self.flakes[i].speed * dt
            self.flakes[i].x += (self.wind * self.flakes[i].drift + sin(self.flakes[i].phase) * 8) * dt
            if self.flakes[i].y - self.flakes[i].radius > h {
                self.flakes[i].y = -self.flakes[i].radius * 2
                self.flakes[i].x = CGFloat.random(in: 0 ... max(1, w))
            }
            if self.flakes[i].x < -20 { self.flakes[i].x = w + 20 }
            if self.flakes[i].x > w + 20 { self.flakes[i].x = -20 }
        }
        self.setNeedsDisplay()
    }

    private var lastLayoutSize: CGSize = .zero

    override func layoutSubviews() {
        super.layoutSubviews()
        // The window can still be zero-sized when the overlay is installed,
        // so all flakes may have been seeded at (0, 0). As soon as real bounds
        // arrive (or rotate), re-seed them across the whole screen.
        let size = self.bounds.size
        guard size.width > 0, size.height > 0 else { return }
        if size.width != self.lastLayoutSize.width || size.height != self.lastLayoutSize.height {
            self.lastLayoutSize = size
            self.flakes.removeAll()
            self.reload()
        }
    }

    override func draw(_ rect: CGRect) {
        guard let context = UIGraphicsGetCurrentContext() else { return }
        context.clear(rect)
        // Match the working Android overlay: white flakes on a dark theme,
        // light blue on a light theme. Pure white is invisible on Telegram's
        // default white background, which is why enabling snow looked broken.
        let color: UIColor
        if #available(iOS 13.0, *) {
            color = self.traitCollection.userInterfaceStyle == .dark
                ? UIColor.white
                : UIColor(red: 0.56, green: 0.72, blue: 0.87, alpha: 1.0)
        } else {
            color = UIColor(red: 0.56, green: 0.72, blue: 0.87, alpha: 1.0)
        }
        context.setFillColor(color.cgColor)
        for flake in self.flakes {
            context.setAlpha(flake.alpha)
            context.fillEllipse(in: CGRect(x: flake.x - flake.radius, y: flake.y - flake.radius,
                                           width: flake.radius * 2, height: flake.radius * 2))
        }
    }
}

final class KiteGramsSnowfall: NSObject {
    static let shared = KiteGramsSnowfall()
    private var overlay: KiteGramsSnowfallView?

    func install(in window: UIWindow) {
        guard self.overlay == nil else { return }
        let view = KiteGramsSnowfallView(frame: window.bounds)
        window.addSubview(view)
        self.overlay = view
    }
}
'''

# Lives in PeerInfoSettingsItems.swift (PeerInfoScreen module), because that
# is where the Settings row constructs it. ViewController /
# NavigationBarPresentationData come from Display, already imported there.
SETTINGS_SOURCE = '''
// KiteGrams: snowfall overlay Settings controller. Defined in this module so
// the Settings row can construct it (Swift cannot see internal types across modules).
final class KiteGramsSnowfallSettingsController: ViewController {
    private let stack = UIStackView()
    private var didLayout = false

    override init(navigationBarPresentationData: NavigationBarPresentationData?) {
        super.init(navigationBarPresentationData: navigationBarPresentationData)
        self.title = "Снежинки"
        self.navigationItem.title = "Снежинки"
    }

    required init(coder aDecoder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override func displayNodeDidLoad() {
        super.displayNodeDidLoad()
        self.stack.axis = .vertical
        self.stack.spacing = 18
        self.stack.translatesAutoresizingMaskIntoConstraints = false
        self.displayNode.view.addSubview(self.stack)
        NSLayoutConstraint.activate([
            self.stack.leadingAnchor.constraint(equalTo: self.displayNode.view.leadingAnchor, constant: 20),
            self.stack.trailingAnchor.constraint(equalTo: self.displayNode.view.trailingAnchor, constant: -20),
            self.stack.topAnchor.constraint(equalTo: self.displayNode.view.topAnchor, constant: 76)
        ])

        let scroll = UIScrollView()
        scroll.translatesAutoresizingMaskIntoConstraints = false
        self.displayNode.view.addSubview(scroll)
        NSLayoutConstraint.activate([
            scroll.leadingAnchor.constraint(equalTo: self.displayNode.view.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: self.displayNode.view.trailingAnchor),
            scroll.topAnchor.constraint(equalTo: self.stack.topAnchor),
            scroll.bottomAnchor.constraint(equalTo: self.displayNode.view.bottomAnchor)
        ])
        self.displayNode.view.bringSubviewToFront(self.stack)

        self.stack.addArrangedSubview(self.makeSwitchRow(title: "Включить снежинки", key: "kg_snow_enabled", initial: false) { value in
            UserDefaults.standard.set(value, forKey: "kg_snow_enabled")
        })
        self.stack.addArrangedSubview(self.makeSliderRow(title: "Размер", key: "kg_snow_size", initial: 0.45))
        self.stack.addArrangedSubview(self.makeSliderRow(title: "Скорость", key: "kg_snow_speed", initial: 0.35))
        self.stack.addArrangedSubview(self.makeSliderRow(title: "Количество", key: "kg_snow_density", initial: 0.50))
        self.stack.addArrangedSubview(self.makeSliderRow(title: "Ветер", key: "kg_snow_wind", initial: 0.30))

        let hint = UILabel()
        hint.text = "Снег рисуется только внутри приложения и не перехватывает нажатия."
        hint.numberOfLines = 0
        hint.font = .systemFont(ofSize: 13)
        hint.textColor = .secondaryLabel
        self.stack.addArrangedSubview(hint)

        let done = UIButton(type: .system)
        done.setTitle("Готово", for: .normal)
        done.addTarget(self, action: #selector(self.close), for: .touchUpInside)
        self.stack.addArrangedSubview(done)
    }

    private func makeSwitchRow(title: String, key: String, initial: Bool, _ changed: @escaping (Bool) -> Void) -> UIView {
        let row = UIView()
        row.backgroundColor = .secondarySystemBackground
        row.layer.cornerRadius = 10
        let label = UILabel()
        label.text = title
        label.translatesAutoresizingMaskIntoConstraints = false
        row.addSubview(label)
        let control = UISwitch()
        control.isOn = UserDefaults.standard.object(forKey: key) as? Bool ?? initial
        control.translatesAutoresizingMaskIntoConstraints = false
        control.addValueChangedTarget { source in
            guard let toggle = source as? UISwitch else { return }
            changed(toggle.isOn)
            NotificationCenter.default.post(name: NSNotification.Name("KiteGramsSnowfallChanged"), object: nil)
        }
        row.addSubview(control)
        NSLayoutConstraint.activate([
            label.leadingAnchor.constraint(equalTo: row.leadingAnchor, constant: 14),
            label.centerYAnchor.constraint(equalTo: row.centerYAnchor),
            control.trailingAnchor.constraint(equalTo: row.trailingAnchor, constant: -14),
            control.centerYAnchor.constraint(equalTo: row.centerYAnchor),
            row.heightAnchor.constraint(equalToConstant: 50)
        ])
        return row
    }

    private func makeSliderRow(title: String, key: String, initial: Double) -> UIView {
        let row = UIView()
        row.backgroundColor = .secondarySystemBackground
        row.layer.cornerRadius = 10
        let label = UILabel()
        label.text = title
        label.translatesAutoresizingMaskIntoConstraints = false
        row.addSubview(label)
        let slider = UISlider()
        slider.value = Float(UserDefaults.standard.object(forKey: key) as? Double ?? initial)
        slider.translatesAutoresizingMaskIntoConstraints = false
        slider.addValueChangedTarget { source in
            guard let slider = source as? UISlider else { return }
            UserDefaults.standard.set(Double(slider.value), forKey: key)
            NotificationCenter.default.post(name: NSNotification.Name("KiteGramsSnowfallChanged"), object: nil)
        }
        row.addSubview(slider)
        NSLayoutConstraint.activate([
            label.topAnchor.constraint(equalTo: row.topAnchor, constant: 8),
            label.leadingAnchor.constraint(equalTo: row.leadingAnchor, constant: 14),
            slider.topAnchor.constraint(equalTo: label.bottomAnchor, constant: 4),
            slider.leadingAnchor.constraint(equalTo: row.leadingAnchor, constant: 14),
            slider.trailingAnchor.constraint(equalTo: row.trailingAnchor, constant: -14),
            slider.bottomAnchor.constraint(equalTo: row.bottomAnchor, constant: -10)
        ])
        return row
    }

    @objc private func close() {
        self.presentingViewController?.dismiss(animated: true, completion: nil)
    }
}

private final class KiteGramsControlTarget: NSObject {
    private let action: (UIControl) -> Void
    init(action: @escaping (UIControl) -> Void) {
        self.action = action
        super.init()
    }
    @objc func handle(_ sender: UIControl) {
        self.action(sender)
    }
}

private var kitegramsControlTargets: [NSObject: KiteGramsControlTarget] = [:]

private extension UIControl {
    func addValueChangedTarget(_ action: @escaping (UIControl) -> Void) {
        let target = KiteGramsControlTarget(action: action)
        kitegramsControlTargets[self] = target
        self.addTarget(target, action: #selector(KiteGramsControlTarget.handle(_:)), for: .valueChanged)
    }
}
'''


def patch(path: pathlib.Path, anchor: str, replacement: str) -> None:
    source = path.read_text(encoding="utf-8")
    if MARKER in source:
        print("snowfall: already patched", path)
        return
    if source.count(anchor) != 1:
        raise SystemExit("expected one %r in %s, found %d" % (anchor[:60], path, source.count(anchor)))
    path.write_text(source.replace(anchor, replacement, 1), encoding="utf-8", newline="\n")
    print("snowfall: patched", path)


def main() -> int:
    if ROOT is None:
        print("usage: patch_snowfall.py <source-dir>", file=sys.stderr)
        return 2
    app = ROOT / APP_DELEGATE
    settings = ROOT / SETTINGS_ITEMS
    patch(app, INSTALL_ANCHOR, INSTALL_NEW)
    source = app.read_text(encoding="utf-8")
    if "KiteGramsSnowfallView" not in source:
        app.write_text(source + OVERLAY_SOURCE, encoding="utf-8", newline="\n")
        print("snowfall: appended overlay sources")
    patch(settings, ROW_ANCHOR, ROW_NEW)
    source = settings.read_text(encoding="utf-8")
    # ROW_NEW уже содержит имя KiteGramsSnowfallSettingsController в вызове
    # present(), поэтому проверять просто подстроку нельзя -- тяже найти
    # именно ОБЪЯВЛЕНИЕ класса, иначе source не дAppendится и контроллер
    # останется неопределённым (cannot find ... in scope).
    if "final class KiteGramsSnowfallSettingsController" not in source:
        settings.write_text(source + SETTINGS_SOURCE, encoding="utf-8", newline="\n")
        print("snowfall: appended settings controller")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
