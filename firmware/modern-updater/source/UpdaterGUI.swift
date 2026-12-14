import AppKit
import UniformTypeIdentifiers

private struct FirmwareChoice {
    let title: String
    let detail: String
    let file: URL?
    let stockRestore: Bool

    static func bundled(_ title: String, _ detail: String, _ resource: String, stockRestore: Bool = false) -> Self {
        Self(title: title, detail: detail, file: Bundle.main.url(forResource: resource, withExtension: "vsb"),
             stockRestore: stockRestore)
    }
}

@MainActor
private final class FirmwareDropView: NSView {
    var canSelect: () -> Bool = { false }
    var selectFile: ((URL) -> Void)?

    private func firmwareURL(_ sender: NSDraggingInfo) -> URL? {
        guard canSelect(), sender.draggingSourceOperationMask.contains(.copy),
              let files = sender.draggingPasteboard.readObjects(
                forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL],
              files.count == 1, let file = files.first, !file.hasDirectoryPath,
              file.pathExtension.lowercased() == "vsb" else { return nil }
        return file
    }

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        firmwareURL(sender) == nil ? [] : .copy
    }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        guard let file = firmwareURL(sender), let selectFile else { return false }
        selectFile(file)
        return true
    }
}

@main
@MainActor
final class UpdaterGUI: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private let bundled: [FirmwareChoice] = [
        .bundled("Master USB 回录取证版", "48 kHz · 实测只录到 Deck A 干声，用于读取切源状态。",
                 "KaossDJ_1.06_Standalone_Master_48k_ReturnStatus_OFFLINE"),
        .bundled("Deck B USB 录音诊断版", "48 kHz · 已实测录音干净，录音源为 Deck B",
                 "KaossDJ_1.06_Standalone_SSI0_48k_DIAGNOSTIC"),
        .bundled("Korg 原厂 1.06", "用于升级低于 1.06 的机器",
                 "KaossDJ_v0106"),
        .bundled("独立模式 SPI 取证", "用于查找音频处理程序。Standalone 档按住 A+B 插 USB 进入取证。",
                 "KaossDJ_1.06_Standalone_SPI_Early_Registers_OFFLINE"),
        .bundled("恢复原厂 1.06", "把已装测试固件的 1.06 设备恢复为原厂 1.06。",
                 "KaossDJ_v0106", stockRestore: true),
    ]
    private var custom: FirmwareChoice?
    private let worker = DispatchQueue(label: "kaoss-dj.updater")
    private let picker = NSPopUpButton(frame: .zero, pullsDown: false)
    private let browse = NSButton(title: "选取 VSB…", target: nil, action: nil)
    private let flash = NSButton(title: "检查设备…", target: nil, action: nil)
    private let summary = NSTextField(wrappingLabelWithString: "")
    private let status = NSTextField(wrappingLabelWithString: "")
    private let progress = NSProgressIndicator()
    private var window: NSWindow!
    private var busy = false {
        didSet {
            for control in [picker, browse, flash] { control.isEnabled = !busy }
        }
    }

    static func main() {
        let app = NSApplication.shared
        let delegate = UpdaterGUI()
        app.delegate = delegate
        app.setActivationPolicy(.regular)
        app.run()
        withExtendedLifetime(delegate) {}
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "退出 KAOSS DJ 刷机工具", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        menu.addItem(appItem)
        appItem.submenu = appMenu
        NSApp.mainMenu = menu

        let title = NSTextField(labelWithString: "KAOSS DJ")
        title.font = .systemFont(ofSize: 30, weight: .bold)
        let instructions = NSTextField(wrappingLabelWithString: "按住 A、B 和中央 Touch Pad Mode，再插 USB。屏幕显示 IPL 后松手。")
        instructions.font = .systemFont(ofSize: 14)
        summary.font = .systemFont(ofSize: 12)
        summary.textColor = .secondaryLabelColor
        status.font = .systemFont(ofSize: 13, weight: .medium)

        picker.addItems(withTitles: bundled.map(\.title))
        picker.target = self
        picker.action = #selector(selectFirmware)
        picker.setAccessibilityLabel("固件")
        browse.target = self
        browse.action = #selector(browseForFirmware)
        flash.target = self
        flash.action = #selector(checkAndFlash)
        flash.bezelStyle = .rounded
        flash.keyEquivalent = "\r"
        flash.controlSize = .large
        progress.style = .bar
        progress.isIndeterminate = false
        progress.isDisplayedWhenStopped = true
        progress.minValue = 0
        progress.maxValue = 1
        progress.setAccessibilityLabel("刷机进度")

        let choices = NSStackView(views: [picker, browse])
        choices.orientation = .horizontal
        choices.spacing = 10
        picker.setContentHuggingPriority(.defaultLow, for: .horizontal)
        picker.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        let firmwareLabel = NSTextField(labelWithString: "固件（可将一个 .vsb 文件拖入窗口）")
        firmwareLabel.font = .systemFont(ofSize: 13, weight: .semibold)
        let firmware = column([firmwareLabel, choices, summary], spacing: 7)
        let activity = column([progress, status], spacing: 9)
        let header = column([title, instructions], spacing: 10)
        let actionRow = NSStackView(views: [NSView(), flash])
        actionRow.orientation = .horizontal
        let stack = column([header, firmware, activity, actionRow], spacing: 23)
        let content = FirmwareDropView()
        content.canSelect = { [weak self] in
            guard let self else { return false }
            return !self.busy && self.window.attachedSheet == nil
        }
        content.selectFile = { [weak self] file in self?.chooseFile(file) }
        content.registerForDraggedTypes([.fileURL])
        content.addSubview(stack)
        stack.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 28),
            stack.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -28),
            stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 26),
            stack.bottomAnchor.constraint(lessThanOrEqualTo: content.bottomAnchor, constant: -24),
            status.heightAnchor.constraint(greaterThanOrEqualToConstant: 60),
        ])
        selectFirmware()

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 550, height: 365),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "KAOSS DJ 刷机工具"
        window.contentView = content
        window.contentMinSize = NSSize(width: 500, height: 365)
        window.delegate = self
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func column(_ views: [NSView], spacing: CGFloat) -> NSStackView {
        let stack = NSStackView(views: views)
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = spacing
        for view in views {
            view.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
        }
        return stack
    }

    private var selection: FirmwareChoice? {
        let index = picker.indexOfSelectedItem
        return bundled.indices.contains(index) ? bundled[index] : custom
    }

    @objc private func selectFirmware() {
        summary.stringValue = selection?.detail ?? ""
        status.stringValue = "检查通过后会显示刷机确认。"
        progress.doubleValue = 0
    }

    @objc private func browseForFirmware() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [UTType(filenameExtension: "vsb") ?? .data]
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.prompt = "选取"
        panel.beginSheetModal(for: window) { [weak self] response in
            guard let self, response == .OK, let file = panel.url else { return }
            self.chooseFile(file)
        }
    }

    private func chooseFile(_ file: URL) {
        guard !busy else { return }
        custom = FirmwareChoice(title: "自选 VSB", detail: file.lastPathComponent, file: file, stockRestore: false)
        if picker.numberOfItems == bundled.count { picker.addItem(withTitle: "自选 VSB") }
        picker.selectItem(at: bundled.count)
        selectFirmware()
    }

    @objc private func checkAndFlash() {
        guard !busy, let choice = selection else { return }
        guard let file = choice.file else {
            status.stringValue = "找不到内置固件。请重新拷贝完整的 .app。"
            return
        }
        busy = true
        status.stringValue = "正在检查固件和设备…"
        progress.doubleValue = 0
        worker.async { [self] in
            do {
                let plan = try FlashPlan(file: file, stockRestore: choice.stockRestore)
                let pair = try MIDIPair.find()
                var link = try MacMIDI(pair: pair)
                let device = try plan.check(&link)
                DispatchQueue.main.async { self.confirm(plan, pair: pair, device: device, choice: choice) }
            } catch {
                DispatchQueue.main.async { self.finish("未开始刷写。\n\(error)") }
            }
        }
    }

    private func confirm(_ plan: FlashPlan, pair: MIDIPair, device: DeviceStatus, choice: FirmwareChoice) {
        status.stringValue = "检查通过 · KAOSS DJ \(device.version.text)"
        let dialog = NSAlert()
        dialog.messageText = "开始刷写？"
        let target: String
        if plan.image.isStandaloneSPIDiagnostic {
            target = "固件类型：独立模式 SPI 取证。普通 Controller 沿用原厂启动。"
        } else if plan.image.isSPIDiagnostic {
            target = "固件类型：SPI 取证测试包。Controller 档用于读取板上存储。"
        } else if plan.image.isReturnStatusTrial {
            target = "独立录音取证。此版实测只录到 Deck A 干声。"
        } else {
            target = plan.recordingTrial ? "固件类型：独立录音测试包" : "固件类型：Korg 原厂"
        }
        dialog.informativeText = "\(choice.title)\n\(choice.detail)\n\(target)\n设备 \(device.version.text) → 固件 \(plan.image.version.text)\n\n刷写期间保持 USB 连接和供电。"
        dialog.addButton(withTitle: "开始刷机").keyEquivalent = ""
        dialog.addButton(withTitle: "取消").keyEquivalent = "\u{1b}"
        dialog.beginSheetModal(for: window) { [weak self] response in
            guard let self else { return }
            if response == .alertFirstButtonReturn {
                self.write(plan, pair: pair, device: device)
            } else {
                self.finish("已取消，设备尚未写入。")
            }
        }
    }

    private func write(_ plan: FlashPlan, pair: MIDIPair, device: DeviceStatus) {
        status.stringValue = "正在复查设备连接…"
        worker.async { [self] in
            var started = false
            do {
                let current = try MIDIPair.find()
                guard current == pair else { throw UpdateError("USB 端口已变化，请重新检查。") }
                var link = try MacMIDI(pair: current)
                try plan.write(&link, expected: device) {
                    started = true
                    DispatchQueue.main.async { self.status.stringValue = "正在开始刷写，请保持 USB 连接…" }
                } progress: { done, total in
                    DispatchQueue.main.async {
                        self.progress.doubleValue = Double(done) / Double(total)
                        self.status.stringValue = "设备已确认 \(done) / \(total) 包 · 请保持 USB 连接"
                    }
                }
                let next: String
                if plan.image.isStandaloneSPIDiagnostic {
                    next = "要进入取证，拔掉 USB，把开关拨到 Standalone，按住 A+B 再插 USB。"
                } else if plan.image.isReturnStatusTrial {
                    next = "拔掉 USB，把开关拨到 Standalone，插回 USB 正常开机，再做 45 秒录音检查。"
                } else {
                    next = "关闭工具，拔插 USB 正常重启，再检查开机和音频。"
                }
                DispatchQueue.main.async { self.finish("设备已确认全部数据包。\n\(next)") }
            } catch {
                let prefix = started ? "刷写未完成。请保持设备供电并记录下方错误。" : "未开始刷写。"
                DispatchQueue.main.async { self.finish("\(prefix)\n\(error)") }
            }
        }
    }

    private func finish(_ message: String) {
        busy = false
        status.stringValue = message
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool { !busy }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        busy ? .terminateCancel : .terminateNow
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}
