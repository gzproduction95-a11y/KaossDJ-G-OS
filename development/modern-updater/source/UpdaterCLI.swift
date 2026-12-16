import Darwin
import Foundation

@main
enum UpdaterCLI {
    static func main() {
        do { try run() }
        catch {
            FileHandle.standardError.write(Data("停止：\(error)\n".utf8))
            exit(1)
        }
    }

    static func run() throws {
        var arguments = Array(CommandLine.arguments.dropFirst())
        let mode = arguments.isEmpty ? "check" : arguments.removeFirst()
        if ["help", "--help", "-h"].contains(mode) {
            print("""
                KAOSS DJ macOS 更新工具
                check [VSB]    核验文件并读取设备更新协议和版本
                verify [VSB]   只核验本地 VSB
                devices        查看 CoreMIDI 端口
                update [VSB]   仅用于将较旧设备升级到原厂 1.06（需手动确认）
                restore-stock-106 [VSB]  将报告 1.06 的 IPL 设备恢复为原厂 1.06
                recording-test VSB  立即写入指定的独立录音测试包
                spi-diagnostic-test VSB  写入指定的 SPI 取证测试包
                """)
            return
        }
        if mode == "devices", arguments.isEmpty { MIDIPair.list(); return }
        let recordingTrial = mode == "recording-test" || mode == "spi-diagnostic-test"
        let stockRestore = mode == "restore-stock-106"
        guard ["check", "verify", "update", "recording-test", "spi-diagnostic-test", "restore-stock-106"].contains(mode),
              arguments.count <= 1,
              !recordingTrial || arguments.count == 1 else {
            throw UpdateError("参数不明。输入 help 查看用法")
        }
        let bundled = URL(fileURLWithPath: CommandLine.arguments[0]).resolvingSymlinksInPath()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("official/KaossDJ_v0106.vsb")
        let imageURL = arguments.first.map { URL(fileURLWithPath: $0) } ?? bundled
        let image = try Firmware(contentsOf: imageURL)
        print("文件：\(imageURL.lastPathComponent)，版本 \(image.version.text)")
        print("区域：0x5000–0xFFFF，\(image.payload.count) 字节")
        print("SHA‑256：\(image.sha256)")
        if mode == "verify" {
            let authorized = image.sha256 == Firmware.stock106SHA || image.isSameVersionTrial
            print(authorized ? "固件结构和发布身份核验通过。" : "固件结构通过。当前文件缺少受信任的发布身份。")
            return
        }
        if mode == "update" || recordingTrial || stockRestore {
            try validateTransferImage(image, recordingTrial: recordingTrial)
        }
        if mode == "spi-diagnostic-test" && !image.isSPIDiagnostic {
            throw UpdateError("SPI 取证入口仅接受核验过的 SPI 取证包")
        }
        if mode == "recording-test" && !image.isRecordingTrial {
            throw UpdateError("录音试刷入口仅接受核验过的独立录音测试包")
        }
        let pair = try MIDIPair.find()
        print("端口：\(pair.label)")
        var link = try MacMIDI(pair: pair)
        let device = try inspect(&link, image: image)
        let count = try image.packetCount(for: device.capabilities)
        print("设备版本：\(device.version.text)")
        print("设备协议：\(device.capabilities.protocolVersion)，\(count) 包，每包 \(device.capabilities.packetSize) 字节")
        if mode == "check" {
            print("只读检查通过。本次只发送设备能力和版本查询。")
            return
        }
        if stockRestore {
            try validateTransferVersion(image, device: device, recordingTrial: false, stockRestore: true)
            print("准备恢复原厂 1.06。请保持 USB 供电和数据连接。")
        } else if recordingTrial {
            let name: String
            if image.isStandaloneSPIDiagnostic {
                name = "独立模式 SPI 取证版"
            } else {
                name = image.isSPIDiagnostic ? "SPI 取证测试版" : "独立录音测试版"
            }
            print("准备向实体 KAOSS DJ 写入\(name)。请保持 USB 供电和数据连接。")
        } else {
            guard device.version < image.version else {
                print("设备已是相同或更新版本，跳过写入。")
                return
            }
            guard isatty(STDIN_FILENO) == 1 else { throw UpdateError("写入必须在 Terminal 中由使用者确认") }
            print("准备将实体 KAOSS DJ 从 \(device.version.text) 更新到原厂 1.06。")
            print("开始后请保持 USB 供电和数据连接。输入 UPDATE 1.06 并回车开始：", terminator: "")
            fflush(stdout)
            guard readLine() == "UPDATE 1.06" else { print("已取消，未发送写入请求。"); return }
            let rechecked = try inspect(&link, image: image)
            guard rechecked.version == device.version, rechecked.capabilities == device.capabilities else {
                throw UpdateError("设备状态在确认期间改变，未发送写入请求")
            }
        }
        fflush(stdout)
        do {
            try transfer(&link, image: image, device: device, recordingTrial: recordingTrial,
                         stockRestore: stockRestore) { done, total in
                if done == total || done == 1 || done % 16 == 0 {
                    print("设备已确认 \(done) / \(total) 包")
                    fflush(stdout)
                }
            }
        } catch {
            throw UpdateError("写入未完成。请保持设备供电并保留 Terminal 输出。\n\(error)")
        }
        print("设备已确认全部数据包。按原厂流程重启 KAOSS DJ，再检查开机和 USB 功能。")
    }
}
