import CryptoKit
import Foundation

struct DSPManifest: Codable {
    let vsbSHA256: String
    let binSHA256: String
    let installerSHA256: String
    let binName: String
    let signature: Data

    static func sidecar(for vsb: URL) -> URL {
        FirmwareFiles.metadata(for: vsb, suffix: ".dsp.json")
    }

    static func installer(for vsb: URL) -> URL {
        FirmwareFiles.metadata(for: vsb, suffix: ".installer.pyz")
    }

    var message: Data {
        Data("KAOSS DJ DSP release v1\n\(vsbSHA256)\n\(binSHA256)\n\(installerSHA256)\n\(binName)\n".utf8)
    }

    static func digest(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    static func boundedRead(_ file: URL, limit: Int) throws -> Data {
        guard FirmwareFiles.isFile(file) else { throw UpdateError("缺少文件 \(file.lastPathComponent)。") }
        let handle = try FileHandle(forReadingFrom: file)
        defer { try? handle.close() }
        let data = try handle.read(upToCount: limit + 1) ?? Data()
        guard !data.isEmpty, data.count <= limit else { throw UpdateError("文件长度异常 \(file.lastPathComponent)。") }
        return data
    }

    private static func read(for vsb: URL) throws -> Self {
        let data = try boundedRead(sidecar(for: vsb), limit: 2048)
        let ticket = try JSONDecoder().decode(Self.self, from: data)
        guard ticket.binName == URL(fileURLWithPath: ticket.binName).lastPathComponent,
              !ticket.binName.contains(where: { $0.isNewline }),
              ticket.binName.lowercased().hasSuffix(".bin") else {
            throw UpdateError("发布清单里的 BIN 文件名无效。")
        }
        return ticket
    }

    static func previewBIN(for vsb: URL) -> String? { (try? read(for: vsb))?.binName }

    static func verified(for vsb: URL, vsbSHA: String) throws -> Self {
        let ticket = try read(for: vsb)
        let key = try Curve25519.Signing.PublicKey(rawRepresentation: ReleaseSignature.publicKey)
        guard ticket.vsbSHA256 == vsbSHA, key.isValidSignature(ticket.signature, for: ticket.message) else {
            throw UpdateError("VSB 与 DSP 配套发布签名不符。")
        }
        return ticket
    }
}

struct DSPInstall {
    private static let pairedSHA: Set<String> = [
        "9a6dfe7df608bf84df85a34ba6615a51e7eb9729b60071670aca12f4a978b77c",
        "c68be729b5acfa506b6ea80bcca32475ccf87e94405bce285526e116b8871a00",
    ]
    private let vsb: Data
    private let bin: Data
    private let installer: Data

    static func requiresDSP(_ vsb: URL) -> Bool {
        FileManager.default.fileExists(atPath: DSPManifest.sidecar(for: vsb).path)
    }

    init?(image: Firmware, file: URL, bin: URL?) throws {
        guard Self.requiresDSP(file) || image.isPairedRecording || Self.pairedSHA.contains(image.sha256)
            || bin != nil else { return nil }
        guard let bin else { throw UpdateError("请选择该 VSB 配套的 DSP BIN。") }
        let manifest = try DSPManifest.verified(for: file, vsbSHA: image.sha256)
        self.vsb = try DSPManifest.boundedRead(file, limit: 45312)
        self.bin = try DSPManifest.boundedRead(bin, limit: 983040)
        installer = try DSPManifest.boundedRead(DSPManifest.installer(for: file), limit: 2_000_000)
        guard DSPManifest.digest(self.vsb) == manifest.vsbSHA256,
              DSPManifest.digest(self.bin) == manifest.binSHA256,
              DSPManifest.digest(installer) == manifest.installerSHA256 else {
            throw UpdateError("VSB、BIN 或外部安装程序与同一套发布不匹配。")
        }
    }

    enum Stage: String {
        case check
        case install
        case restore
    }

    struct ProgressUpdate {
        let fraction: Double?
        let message: String

        init(line: String) {
            let fields = line.split(separator: "\t", maxSplits: 2)
            if fields.count == 3, fields[0] == "KAOSS_PROGRESS",
               let fraction = Double(fields[1]), (0..<1).contains(fraction) {
                self.fraction = fraction
                message = String(fields[2])
            } else {
                fraction = nil
                message = line
            }
        }
    }

    func run(_ stage: Stage, progress: (ProgressUpdate) -> Void = { _ in }) throws -> String {
        let temporary = FileManager.default.temporaryDirectory
            .appendingPathComponent("KaossDJ-DSP-" + UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: temporary, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        defer { try? FileManager.default.removeItem(at: temporary) }
        let helper = temporary.appendingPathComponent("installer.pyz")
        let vsbFile = temporary.appendingPathComponent("mcu.vsb")
        let binFile = temporary.appendingPathComponent("dsp.bin")
        try installer.write(to: helper)
        try vsb.write(to: vsbFile)
        try bin.write(to: binFile)
        let task = Process()
        let output = Pipe()
        task.currentDirectoryURL = temporary
        task.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        task.arguments = ["-IBu", helper.path, stage.rawValue, vsbFile.path, binFile.path]
        task.standardOutput = output
        task.standardError = output
        task.standardInput = FileHandle.nullDevice
        try task.run()
        var pending = Data()
        var lines = [String]()
        func consume(_ bytes: Data) {
            let line = String(decoding: bytes, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
            guard !line.isEmpty else { return }
            let update = ProgressUpdate(line: line)
            lines.append(update.message)
            if lines.count > 12 { lines.removeFirst() }
            progress(update)
        }
        while true {
            let data = output.fileHandleForReading.availableData
            if data.isEmpty { break }
            pending.append(data)
            while let end = pending.firstIndex(of: 10) {
                consume(pending.prefix(upTo: end))
                pending.removeSubrange(...end)
            }
        }
        consume(pending)
        task.waitUntilExit()
        guard task.terminationStatus == 0 else {
            throw Failure(message: lines.suffix(5).joined(separator: "\n"),
                          writingStarted: task.terminationStatus == 3 || task.terminationReason == .uncaughtSignal)
        }
        return lines.last ?? ""
    }

    struct Failure: LocalizedError {
        let message: String
        let writingStarted: Bool
        var errorDescription: String? {
            message.isEmpty ? "DSP 安装程序退出，未返回状态。" : message
        }
    }
}
