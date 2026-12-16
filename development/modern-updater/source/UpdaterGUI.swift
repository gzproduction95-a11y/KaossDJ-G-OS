import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct FirmwareChoice {
    let title: String
    let detail: String
    let file: URL?
    let stockRestore: Bool
}

@MainActor
private final class FirmwareDropView: NSHostingView<Console> {
    var highlight: ((Bool) -> Void)?
    var canSelect: () -> Bool = { false }
    var selectFiles: (([URL]) -> Void)?

    private func firmwareURLs(_ sender: NSDraggingInfo) -> [URL]? {
        guard canSelect(), sender.draggingSourceOperationMask.contains(.copy),
              let files = sender.draggingPasteboard.readObjects(
                forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL],
              FirmwareFiles.acceptsDrop(files) else { return nil }
        return files
    }

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        let accept=firmwareURLs(sender) != nil
        highlight?(accept)
        return accept ? .copy : []
    }

    override func draggingExited(_ sender:NSDraggingInfo?) { highlight?(false) }
    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        highlight?(false)
        guard let files = firmwareURLs(sender), let selectFiles else { return false }
        selectFiles(files)
        return true
    }
}

@main
@MainActor
final class UpdaterGUI: NSObject, ObservableObject, NSApplicationDelegate, NSWindowDelegate {
    private let folder = Bundle.main.bundleURL.resolvingSymlinksInPath().deletingLastPathComponent()
    @Published var english=Language.english
    func setLanguage(_ en:Bool){
        guard !busy else {return}
        UserDefaults.standard.set(en ? "en":"zh",forKey:Language.preference)
        english=en
        configureMenus()
        window.title="kaossdj-kantrol"
    }
    let live=MonitorModel()
    @Published var section=SectionID.update
    @Published var vsbChoices: [FirmwareChoice] = []
    @Published var binChoices: [URL] = []
    @Published var selectedVSB: URL?
    @Published var selectedBIN: URL?
    @Published var stockRestore=false
    @Published var status=""
    @Published var progress=0.0
    @Published var indeterminate=false
    @Published var busy=false
    @Published var secondStep=false
    @Published var hovering=false
    private var binSelectedManually=false
    private let worker = DispatchQueue(label:"kaoss-dj.updater")
    private var window:NSWindow!
    private var dspProgressTimer: Timer?
    private var dspLastUpdate: TimeInterval = 0
    private var dspStatus = ""
    var needsDSP:Bool { !stockRestore && (selectedBIN != nil || selectedVSB.map { DSPInstall.requiresDSP($0) } == true) }
    var selection:FirmwareChoice? { vsbChoices.first { $0.file==selectedVSB && $0.stockRestore==stockRestore } }
    func navigate(_ target:SectionID) {
        guard !busy,window.attachedSheet==nil,!live.changing,!live.service else {return}
        if !target.live && live.active {live.stop()}
        if section.live != target.live && !live.active {live.note("")}
        section=target
    }
    static func main() {
        signal(SIGPIPE,SIG_IGN)
        let app = NSApplication.shared
        app.appearance=NSAppearance(named:.darkAqua)
        let delegate = UpdaterGUI()
        app.delegate = delegate
        app.setActivationPolicy(.regular)
        app.run()
        withExtendedLifetime(delegate) {}
    }

    func configureMenus() {
        let menu = NSMenu()
        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        let recover = NSMenuItem(title: L("恢复原厂 DSP…"), action: #selector(checkDSPRecovery), keyEquivalent: "")
        recover.target = self
        appMenu.addItem(recover)
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: L("退出 kaossdj-kantrol"), action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        menu.addItem(appItem)
        appItem.submenu = appMenu
        NSApp.mainMenu = menu

        let edit=NSMenuItem()
        menu.addItem(edit)
        let actions=NSMenu(title:L("编辑"))
        edit.submenu=actions
        for (name,sel,key) in [(L("复制"),"copy:","c"),(L("粘贴"),"paste:","v"),(L("全选"),"selectAll:","a")] {
            actions.addItem(withTitle:name,action:NSSelectorFromString(sel),keyEquivalent:key)
        }
    }
    func applicationDidFinishLaunching(_ notification: Notification) {
        configureMenus()
        reloadFiles(initial:true)
        if selectedVSB == nil {section = .monitor}
        let content=FirmwareDropView(rootView:Console(app:self, live:live))
        content.canSelect={ [weak self] in
            guard let self else {return false}
            return !self.busy && !self.live.active && self.window.attachedSheet == nil
        }
        content.selectFiles={ [weak self] files in self?.chooseFiles(files) }
        content.highlight={ [weak self] value in self?.hovering=value }
        content.registerForDraggedTypes([.fileURL])
        window=NSWindow(contentRect:NSRect(x:0,y:0,width:976,height:638),
            styleMask:[.titled,.closable,.miniaturizable,.resizable,.fullSizeContentView],
            backing:.buffered,defer:false)
        window.title = "kaossdj-kantrol"
        window.titlebarAppearsTransparent=true
        window.titleVisibility = .hidden
        window.isMovableByWindowBackground=true
        window.backgroundColor=NSColor(srgbRed:0.035,green:0.04,blue:0.05,alpha:1)
        window.contentView=content
        window.contentMinSize=NSSize(width:940,height:630)
        window.delegate=self
        window.center()
        #if PREVIEW
        runPreview(content)
        #else
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps:true)
        #endif
    }
    func applicationWillTerminate(_ notification:Notification){live.close()}
    func rescan(){
        if let v=selectedVSB,!FirmwareFiles.isFile(v) {selectedVSB=nil;stockRestore=false}
        if let b=selectedBIN,!FirmwareFiles.isFile(b) {selectedBIN=nil;binSelectedManually=false}
        reloadFiles(initial:selectedVSB==nil)
    }
    private func reloadFiles(initial: Bool = false) {
        let files = FirmwareFiles(in: folder, additional: [selectedVSB, selectedBIN].compactMap { $0 })
        if initial && files.vsb.count == 1 { selectedVSB = files.vsb.first }
        if !binSelectedManually {
            selectedBIN = FirmwareFiles.matchingDSP(for: selectedVSB, candidates: files.bin)
        }
        vsbChoices = files.vsb.flatMap { file in
            let normal = FirmwareChoice(title: file.lastPathComponent, detail: "主控固件", file: file, stockRestore: false)
            if file.lastPathComponent.lowercased() == "kaossdj_v0106.vsb" {
                return [normal, FirmwareChoice(title: "恢复原厂 · " + file.lastPathComponent, detail: "原厂主控",
                                               file: file, stockRestore: true)]
            }
            return [normal]
        }
        binChoices = files.bin
        status="选择文件后检查设备。写入前会请你确认。"
        progress=0
        secondStep=false
    }
    func selectFirmware(_ choice:FirmwareChoice?) {
        selectedVSB=choice?.file
        stockRestore=choice?.stockRestore ?? false
        binSelectedManually=false
        reloadFiles()
    }
    func selectDSP(_ file:URL?) {
        selectedBIN=file
        binSelectedManually=true
        reloadFiles()
    }
    func browseFile(_ ext: String) {
        let panel = NSOpenPanel()
        panel.directoryURL = folder
        panel.allowedContentTypes = [UTType(filenameExtension: ext) ?? .data]
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.prompt = L("选取")
        panel.beginSheetModal(for: window) { [weak self] response in
            guard response == .OK, let file = panel.url else { return }
            self?.chooseFiles([file])
        }
    }

    func chooseFiles(_ files: [URL]) {
        guard !busy, !live.active, FirmwareFiles.acceptsDrop(files) else { return }
        section = .update
        if let vsb = files.first(where: { $0.pathExtension.lowercased() == "vsb" }) {
            selectedVSB = vsb.standardizedFileURL
            stockRestore = false
            binSelectedManually = false
        }
        if let bin = files.first(where: { $0.pathExtension.lowercased() == "bin" }) {
            selectedBIN = bin.standardizedFileURL
            binSelectedManually = true
        }
        reloadFiles()
    }

    nonisolated private func dspPlan(_ plan: FlashPlan, file: URL, bin: URL?) throws -> DSPInstall? {
        if plan.stockRestore { return nil }
        let dsp = try DSPInstall(image: plan.image, file: file, bin: bin)
        _ = try dsp?.run(.check)
        return dsp
    }

    @objc func checkDSPOnly() {
        checkDSP(restore: false)
    }

    @objc func checkDSPRecovery() {
        checkDSP(restore: true)
    }

    private func checkDSP(restore: Bool) {
        guard !busy, !live.active, section == .update, let file = selection?.file else { return }
        secondStep=true
        let bin = selectedBIN
        busy = true
        status = "正在核对主控固件与 DSP 镜像…"
        progress = 0
        worker.async { [self] in
            do {
                let plan = try FlashPlan(file: file)
                guard let dsp = try dspPlan(plan, file: file, bin: bin) else {
                    throw UpdateError("请选择配套的 VSB 和 DSP 镜像。")
                }
                DispatchQueue.main.async { self.confirmDSP(dsp, afterMCU: false, restore: restore) }
            } catch {
                DispatchQueue.main.async { self.finish("未开始写入。\n\(self.installError(error))") }
            }
        }
    }

    @objc func checkAndFlash() {
        guard !busy, !live.active, section == .update, let choice = selection else { return }
        secondStep=false
        guard let file = choice.file else {
            status = "请选择主控 VSB 固件。"
            return
        }
        let bin = selectedBIN
        busy = true
        status = "正在检查固件和设备…"
        progress = 0
        worker.async { [self] in
            do {
                let plan = try FlashPlan(file: file, stockRestore: choice.stockRestore)
                let dsp = try dspPlan(plan, file: file, bin: bin)
                let pair = try MIDIPair.find()
                var link = try MacMIDI(pair: pair)
                let device = try plan.check(&link)
                DispatchQueue.main.async { self.confirm(plan, pair: pair, device: device, choice: choice, dsp: dsp) }
            } catch {
                DispatchQueue.main.async { self.finish("未开始刷写。\n\(self.installError(error))") }
            }
        }
    }

    private func confirm(_ plan: FlashPlan, pair: MIDIPair, device: DeviceStatus, choice: FirmwareChoice, dsp: DSPInstall?) {
        status = "检查通过 · KAOSS DJ \(device.version.text)"
        let dialog = NSAlert()
        dialog.messageText = dsp == nil ? L("开始刷写？") : L("第 1 步 · 安装主控？")
        let target: String
        if dsp != nil {
            target = "先在 IPL 写入所选 VSB，再切换 USB 维护模式写入所选 BIN。"
        } else if plan.image.isStandaloneSPIDiagnostic {
            target = "固件类型：独立模式 SPI 取证。普通 Controller 沿用原厂启动。"
        } else if plan.image.isSPIDiagnostic {
            target = "固件类型：SPI 取证测试包。Controller 档用于读取板上存储。"
        } else if plan.image.isReturnStatusTrial {
            target = "独立录音取证。此版实测只录到 Deck A 干声。"
        } else {
            target = plan.recordingTrial ? "固件类型：独立录音测试包" : "固件类型：Korg 原厂"
        }
        dialog.informativeText = english ? "\(Language.output(choice.title))\n\(L(choice.detail))\n\(L(target))\nDevice \(device.version.text) → Firmware \(plan.image.version.text)\n\nKeep USB connected and powered throughout the update." : "\(choice.title)\n\(choice.detail)\n\(target)\n设备 \(device.version.text) → 固件 \(plan.image.version.text)\n\n刷写期间保持 USB 连接和供电。"
        dialog.addButton(withTitle: L("开始刷机")).keyEquivalent = ""
        dialog.addButton(withTitle: L("取消")).keyEquivalent = "\u{1b}"
        dialog.beginSheetModal(for: window) { [weak self] response in
            guard let self else { return }
            if response == .alertFirstButtonReturn {
                self.write(plan, pair: pair, device: device, dsp: dsp)
            } else {
                self.finish("已取消，设备尚未写入。")
            }
        }
    }

    private func write(_ plan: FlashPlan, pair: MIDIPair, device: DeviceStatus, dsp: DSPInstall?) {
        status = "正在复查设备连接…"
        worker.async { [self] in
            var started = false
            do {
                let current = try MIDIPair.find()
                guard current == pair else { throw UpdateError("USB 端口已变化，请重新检查。") }
                var link = try MacMIDI(pair: current)
                try plan.write(&link, expected: device) {
                    started = true
                    DispatchQueue.main.async { self.status = "正在开始刷写，请保持 USB 连接…" }
                } progress: { done, total in
                    DispatchQueue.main.async {
                        self.progress = Double(done) / Double(total)
                        self.status = "设备已确认 \(done) / \(total) 包 · 请保持 USB 连接"
                    }
                }
                if let dsp {
                    DispatchQueue.main.async { self.progress=0; self.confirmDSP(dsp, afterMCU: true) }
                    return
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

    private func confirmDSP(_ dsp: DSPInstall, afterMCU: Bool, restore: Bool = false) {
        secondStep=true
        status = restore ? "准备恢复原厂 DSP。" :
            afterMCU ? "主控写入完成。准备进入 USB 维护模式。" : "准备继续安装 DSP。"
        let dialog = NSAlert()
        dialog.messageText = restore ? L("恢复原厂 DSP？") : L("第 2 步 · 安装 DSP")
        let action = restore ? L("确认，恢复 DSP") : L("确认，安装 DSP")
        dialog.informativeText = english ? "Set the switch to Standalone. Unplug USB and hold only A+B while reconnecting to your Mac.\nRelease when USb appears, then click “\(action)”." : """
            把开关拨到 Standalone。拔掉 USB，只按住 A+B 插回 Mac。
            屏幕显示 USb 后松手，再点「\(action)」。
            """
        dialog.addButton(withTitle: action).keyEquivalent = ""
        dialog.addButton(withTitle: L("取消")).keyEquivalent = "\u{1b}"
        dialog.beginSheetModal(for: window) { [weak self] response in
            guard let self else { return }
            if response == .alertFirstButtonReturn {
                self.writeDSP(dsp, restore: restore)
            } else {
                self.finish(restore ? "已取消 DSP 恢复。" : "DSP 安装已暂停。准备好后点「继续 DSP 安装」。")
            }
        }
    }

    private func writeDSP(_ dsp: DSPInstall, restore: Bool) {
        dspStatus = "正在连接 DSP 安装程序"
        dspLastUpdate = ProcessInfo.processInfo.systemUptime
        progress = 0
        indeterminate = true
        refreshDSPProgress()
        dspProgressTimer = Timer.scheduledTimer(timeInterval: 1, target: self,
                                                selector: #selector(tickDSPProgress(_:)),
                                                userInfo: nil, repeats: true)
        worker.async { [self] in
            do {
                let result = try dsp.run(restore ? .restore : .install) { update in
                    DispatchQueue.main.async { self.receiveDSPProgress(update) }
                }
                DispatchQueue.main.async {
                    self.indeterminate = false
                    self.progress = 1
                    self.finish(result)
                }
            } catch {
                let started = (error as? DSPInstall.Failure)?.writingStarted ?? false
                DispatchQueue.main.async {
                    let next = started ? "保留错误信息并保持设备供电。" : "检查 USb 模式和所选文件后再试。"
                    let headline = restore ? "DSP 恢复未完成" : "DSP 安装未完成"
                    if self.progress>=1 { self.progress=0 }
                    self.finish("\(headline)\n\(self.installError(error))\n\(next)")
                }
            }
        }
    }

    private func receiveDSPProgress(_ update: DSPInstall.ProgressUpdate) {
        dspLastUpdate = ProcessInfo.processInfo.systemUptime
        dspStatus = update.message
        if let fraction = update.fraction {
            if indeterminate {
                indeterminate = false
            }
            progress = max(progress, fraction)
        }
        refreshDSPProgress()
    }

    @objc private func tickDSPProgress(_ timer: Timer) {
        refreshDSPProgress()
    }

    private func refreshDSPProgress() {
        let seconds = Int(ProcessInfo.processInfo.systemUptime - dspLastUpdate)
        let completion = indeterminate ? "" : "进度 \(Int(progress * 100))% · "
        let activity = seconds < 8
            ? "\(seconds) 秒前更新"
            : "已 \(seconds) 秒无新进度，正在等待设备"
        status = "\(dspStatus)\n\(completion)\(activity) · 请保持 USB 连接"
    }

    private func installError(_ error: Error) -> String {
        if let failure = error as? DSPInstall.Failure {
            return failure.localizedDescription
        }
        return String(describing: error)
    }

    private func finish(_ message: String) {
        dspProgressTimer?.invalidate()
        dspProgressTimer = nil
        indeterminate = false
        busy = false
        status = message
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool { !busy }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        busy ? .terminateCancel : .terminateNow
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}
