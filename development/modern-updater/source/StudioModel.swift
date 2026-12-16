import AppKit
import SwiftUI

enum SectionID: String, CaseIterable {
    case monitor = "实时监视", slots = "效果分配", update = "固件升级", service = "只读维护"
    var live: Bool { self == .monitor || self == .slots }
    var glyph: String {
        switch self {
        case .monitor: return "waveform.path.ecg"
        case .slots: return "circle.grid.2x2"
        case .update: return "arrow.down.to.line"
        case .service: return "cpu"
        }
    }
}
struct PanelInfo: Decodable {
    let owner: String
    let direct, assign_idle: Bool
    var storage:String?
    var device_id:String?
    var saveHelp:String {
        switch storage {
        case "unsupported":
            let details = L("这版固件未启用此主控版本的断电保存。分配会立即生效，关机后恢复默认。")
            return device_id.map { details + "  (" + $0 + ")" } ?? details
        case "occupied":
            return L("机器的保存区已有其他资料。分配会立即生效，关机后恢复默认。")
        case "error":
            return L("机器未能确认写入。断电前请记录当前分配。")
        default:
            return saveLabel
        }
    }
    var saveLabel:String {
        switch storage {
        case "ready":return L("自动保存已就绪")
        case "saving":return L("正在保存，请勿拔线")
        case "saved":return L("已保存到机器")
        case "error":return L("保存未确认，请检查设备")
        case "occupied":return L("存储区已占用，仅本次有效")
        case "unsupported":return L("本次开机有效")
        default:return L("仅本次有效")
        }
    }
    var displayOwner: String { L(owner == "中央" ? "活跃" : owner) }
    func canApply(_ index:Int,_ fx:Int) -> Bool {
        slots.indices.contains(index) && slots[index] != fx && (index<8 ? 1...86 : 0...86).contains(fx) &&
        (!direct || (assign_idle && owner=="空闲"))
    }
    let program, central, queue, source_mask, clock: Int
    let bpm: Double
    let midi: Bool
    let slots, left, right, xy: [Int]
    func input(_ side:Int) -> String { source_mask & (1 << side) == 0 ? "RCA" : (side == 0 ? "USB 1/2" : "USB 3/4") }
    var valid: Bool { (slots.count == 14 || slots.count == 16) && left.count == 4 && right.count == 4 && xy.count == 2 && (0...3).contains(clock) }
}
struct Snapshot: Decodable {
    let cycles, generation, loads, owner: Int
    let same: Bool
    let levels: [String:Double?]
    let stamp: String
}
enum Catalog {
    static let names = (try? String(contentsOf: Bundle.main.url(forResource:"Programs",withExtension:"txt") ?? URL(fileURLWithPath:"/dev/null"),encoding:.utf8))?.components(separatedBy:"\n") ?? []
    static func name(_ n:Int) -> String { n == 0 ? L("未分配") : (names.indices.contains(n-1) ? names[n-1] : "FX \(n)") }
    static let slots = ["左盘 · 上","左盘 · 右","左盘 · 下","左盘 · 左","右盘 · 上","右盘 · 右","右盘 · 下","右盘 · 左","左侧 Play","左侧 Sync","左侧 Cue","右侧 Play","右侧 Sync","右侧 Cue","左侧 Shift","右侧 Shift"]
}
@MainActor
final class MonitorModel: ObservableObject {
    @Published var panel: PanelInfo?
    @Published var snap: Snapshot?
    @Published var active = false
    @Published var stopping = false
    @Published var service = false
    @Published var capture: Int?
    @Published var following = false
    @Published var recording = false
    @Published var changing = false
    @Published var info = ""
    @Published var fraction: Double = 0
    @Published var message = ""
    @Published var problem = false
    @Published var saved: URL?
    private var process: Process?
    private var input: FileHandle?
    private var lastActivity = Date()
    private var timer: Timer?
    @Published var stale = false
    let reports = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Documents/KAOSS DJ/诊断报告",isDirectory:true)
    func reveal() {
        if let saved,FileManager.default.fileExists(atPath:saved.path) {
            NSWorkspace.shared.activateFileViewerSelecting([saved])
        } else {
            do {
                try FileManager.default.createDirectory(at:reports,withIntermediateDirectories:true)
                NSWorkspace.shared.open(reports)
            } catch { note(error.localizedDescription,true) }
        }
    }
    func note(_ text:String,_ error:Bool=false) { message=text; problem=error }
    func start(_ args:[String]=[]) {
        guard !active, let file=Bundle.main.url(forResource:"Monitor",withExtension:"pyz") else { return }
        service = !args.isEmpty
        panel=nil; snap=nil; info=""; fraction=0; stale=false
        let p=Process(), read=Pipe(), write=Pipe()
        p.executableURL=URL(fileURLWithPath:"/usr/bin/python3")
        p.arguments=["-IBu",file.path,service ? "service" : "monitor",reports.path]+args
        p.standardInput=write
        p.standardOutput=read
        p.standardError=read
        do { try p.run() } catch { note(error.localizedDescription,true); service=false;return }
        process=p; input=write.fileHandleForWriting
        note(service ? "正在只读访问设备…" : "正在连接 KAOSS DJ…")
        active=true; lastActivity=Date()
        timer=Timer.scheduledTimer(withTimeInterval:1,repeats:true) { [weak self] _ in
            Task { @MainActor in
                guard let self, self.active, !self.service else {return}
                self.stale=Date().timeIntervalSince(self.lastActivity)>2.0
            }
        }
        DispatchQueue.global(qos:.userInitiated).async { [weak self] in
            let handle=read.fileHandleForReading
            var buffer=Data()
            while true {
                let data=handle.availableData
                if data.isEmpty {break}
                buffer.append(data)
                while let end=buffer.firstIndex(of:10) {
                    let line=Data(buffer[..<end])
                    buffer.removeSubrange(...end)
                    DispatchQueue.main.async { [weak self] in self?.receive(line) }
                }
            }
            p.waitUntilExit()
            DispatchQueue.main.async { [weak self] in self?.closed(p.terminationStatus) }
        }
    }
    private func closed(_ code:Int32) {
        timer?.invalidate(); timer=nil
        if !problem {
            if stopping {note("已断开连接。")}
            else if service && code==0 {note("已完成只读检查，结果保存在本机。")}
            else {note("连接已中断，请检查 USB 和开机模式。",true)}
        }
        try? input?.close()
        process=nil; input=nil; panel=nil; snap=nil
        active=false; stopping=false; service=false; capture=nil; changing=false
        recording=false; following=false; stale=false
    }
    func send(_ op:String,_ values:[String:Any]=[:]) {
        guard let input, !stopping, !service, active else {return}
        var request=values; request["op"]=op
        do {
            var data=try JSONSerialization.data(withJSONObject:request)
            data.append(10)
            try input.write(contentsOf:data)
        } catch { note("USB 连接已结束，请重新连接。",true);process?.terminate() }
    }
    func stop() {
        guard active,!stopping else {return}
        if service { process?.terminate() } else { send("stop") }
        stopping=true; note("正在释放连接…")
    }
    func close() { try? input?.close(); if process?.isRunning==true { process?.terminate() } }
    func receive(_ line:Data) {
        guard let x=try? JSONSerialization.jsonObject(with:line) as? [String:Any],let kind=x["kind"] as? String else {
            note("读取组件启动异常。请检查系统 Python 3 和 libusb。",true);return
        }
        let text=x["text"] as? String ?? ""
        switch kind {
        case "panel":
            if let next=try? JSONDecoder().decode(PanelInfo.self,from:line),next.valid {
                if panel==nil {note("面板已连接。开启 DSP 监视可查看音频快照。")}
                panel=next; lastActivity=Date();stale=false
            } else {note("面板数据不完整，已停止。",true);process?.terminate()}
        case "capture": capture=x["done"] as? Int
        case "dsp":
            snap=try? JSONDecoder().decode(Snapshot.self,from:line)
            capture=nil
            if let s=snap, !problem {note("DSP 快照 #\(s.generation)  ·  \(s.cycles) 周期  ·  已加载 \(s.loads) 次")}
        case "assigned":
            changing=false
            if let storage=x["storage"] as? String {panel?.storage=storage}
            if let i=x["slot"] as? Int,let n=x["fx"] as? Int,Catalog.slots.indices.contains(i) {
                if x["direct"] as? Bool == true {
                    note("已应用并读回确认   "+Catalog.slots[i]+"  ·  "+Catalog.name(n))
                } else {
                    note("已回读确认   \(Catalog.slots[i])  ·  \(Catalog.name(n))，可以松开 Shift。")
                }
            }
        case "waiting": capture=nil;snap=nil;note(text)
        case "failure","refused": changing=false;capture=nil;note(text,true)
        case "saved":
            if let path=x["path"] as? String {saved=URL(fileURLWithPath:path);note("已保存  "+(saved?.lastPathComponent ?? ""))}
        case "log": recording=x["on"] as? Bool ?? false;if recording {note("正在记录面板数据，不保存音频。")}
        case "follow": following=x["on"] as? Bool ?? false;if !following {capture=nil;note("已停止 DSP 监视。")}
        case "info":info=text
        case "progress":if let done=x["done"] as? Double,let total=x["total"] as? Double,total>0 {fraction=done/total}
        default:break
        }
    }
}
