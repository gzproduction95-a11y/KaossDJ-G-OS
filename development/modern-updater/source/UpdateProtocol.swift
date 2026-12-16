import CryptoKit
import Foundation

struct UpdateError: Error, CustomStringConvertible {
    let description: String
    init(_ description: String) { self.description = description }
}

struct FirmwareVersion: Comparable {
    let major: UInt8
    let minor: UInt8
    var text: String { String(format: "%d.%02d", Int(major), Int(minor)) }
    static func < (lhs: Self, rhs: Self) -> Bool {
        (lhs.major, lhs.minor) < (rhs.major, rhs.minor)
    }
}

struct Capabilities: Equatable {
    let protocolVersion: Int
    let packetSize: Int
    let supportsFill: Bool
    var indexWidth: Int { protocolVersion == 0 ? 2 : 4 }
}

struct DeviceStatus: Equatable {
    let capabilities: Capabilities
    let version: FirmwareVersion
}

enum ReleaseKind: String, Codable {
    case recording
    case pairedRecording = "paired-recording"
    case standaloneSPI = "standalone-spi"
}

struct ReleaseSignature: Codable {
    // Only the public verification key is distributed with the updater.
    static let publicKey = Data(base64Encoded: "qSYiLLi5a7eESi+d+U0/gy/Tx7wXTlijloVmgeurlf4=")!
    let kind: ReleaseKind
    let signature: Data

    static func file(for image: URL) -> URL {
        FirmwareFiles.metadata(for: image, suffix: ".release.json")
    }

    static func message(for kind: ReleaseKind, sha256: String) -> Data {
        Data("KAOSS DJ/1.06/VSB release v1\n\(kind.rawValue)\n\(sha256)\n".utf8)
    }
}

struct Firmware {
    static let stock106SHA = "a15e48a3926e47bcb90dae2f6b2657a8adde3b102c687e0efabbba115156a2e5"
    static let spiDiagnosticSHA = "d2e4774628910f078778b7af67808c1d559f29ee8a4f03afcc1b79e3fe3ee2e7"
    static let standaloneSPIDiagnosticSHAs: Set<String> = [
        "ccd863cbe4a73198350ed6e8fcc9c5af91055751dac69ecc42986ad84ec48315",
        "f602fc6b9d301bf9b44d3a3a814944eb3bd49e90a441c8e396b3b7aec2c368bd",
    ]
    static let returnStatusTrialSHA = "4bed25babc58a6a1f3010bf7852631809fe10675acf94cd64250ebeee179c2c1"
    static let recordingTrialSHAs: Set<String> = [
        "3c9827795f68fe32bc1f80613ca3dd347305c17e088c589a74df4ee6ca6553a2",
        "29708650e200287655668cbbaf00f94f93c08974ae393c7abba17787b918bc94",
        "fa2d9ee6cbf5179785d149e87b9131ac44589b895169bec107c4a2b3d50d653e",
        "f2833d0e729d171778941f3dbf854698bba581e3932aa42177295068455c3405",
        "d9beff7184361f8a2c3745d29e46fed9c0efd49c673f097aecb01da990663e7b",
        returnStatusTrialSHA,
    ]
    static let systemBlock: UInt8 = 1
    static let start = 0x5000
    static let end = 0x10000
    let version: FirmwareVersion
    let sha256: String
    let payload: [UInt8]
    private var signedKind: ReleaseKind?

    var isStandaloneSPIDiagnostic: Bool { Self.standaloneSPIDiagnosticSHAs.contains(sha256) || signedKind == .standaloneSPI }
    var isReturnStatusTrial: Bool { sha256 == Self.returnStatusTrialSHA }
    var isSPIDiagnostic: Bool { sha256 == Self.spiDiagnosticSHA || isStandaloneSPIDiagnostic }
    var isPairedRecording: Bool { signedKind == .pairedRecording }
    var isRecordingTrial: Bool { Self.recordingTrialSHAs.contains(sha256) || signedKind == .recording || isPairedRecording }
    var isSameVersionTrial: Bool { isSPIDiagnostic || isRecordingTrial }

    init(_ data: Data) throws {
        let bytes = Array(data)
        func fail(_ detail: String) -> UpdateError { UpdateError("VSB 无效：\(detail)") }
        guard bytes.count == 256 + Self.end - Self.start else { throw fail("文件长度不符") }
        func word(_ at: Int) -> Int {
            (0..<4).reduce(0) { $0 | (Int(bytes[at + $1]) << ($1 * 8)) }
        }
        guard Array(bytes[0..<16]) == Array("KORG SYSTEM FILE".utf8),
              Array(bytes[16..<24]) == Array("KaossDJ".utf8) + [0],
              Array(bytes[32..<36]) == [0x53,0x59,0x53,0],
              Array(bytes[0x2C..<0x30]) == [0,1,0x28,0xff],
              bytes[0x28] == 0, bytes[0x29] == Self.systemBlock,
              word(0x30) == Self.start, word(0x34) == Self.end - Self.start,
              word(0x38) == 0, word(0x3C) == Self.end - Self.start else {
            throw fail("产品、系统块或更新范围不符")
        }
        let entry = word(0x100)
        guard entry & 1 == 1, (Self.start..<Self.end).contains(entry),
              word(0x104) == Self.start, word(0x108) == Self.end,
              bytes[0x2A] <= 0x3f, bytes[0x2B] < 0x80,
              Array(bytes[0x10C..<0x10E]) == Array(bytes[0x2A..<0x2C]) else {
            throw fail("固件头或版本字段不符")
        }
        let sum = stride(from: 0x100, to: bytes.count, by: 2).reduce(0) {
            ($0 + Int(bytes[$1]) + (Int(bytes[$1 + 1]) << 8)) & 0xffff
        }
        guard sum == 0 else { throw fail("固件校验和不符") }
        version = FirmwareVersion(major: bytes[0x2A], minor: bytes[0x2B])
        sha256 = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
        payload = Array(bytes[256...])
    }

    func validateReleaseKind(_ kind: ReleaseKind) throws {
        guard version == FirmwareVersion(major: 1, minor: 6),
              sha256 != Self.stock106SHA, sha256 != Self.spiDiagnosticSHA,
              !isSameVersionTrial || (kind == .standaloneSPI ? isStandaloneSPIDiagnostic : isRecordingTrial) else {
            throw UpdateError("发布签名与固件版本或用途不符")
        }
    }

    init(contentsOf file: URL, releaseKey: Data = ReleaseSignature.publicKey) throws {
        try self.init(Data(contentsOf: file))
        let handle: FileHandle
        do {
            handle = try FileHandle(forReadingFrom: ReleaseSignature.file(for: file))
        } catch let error as CocoaError where error.code == .fileNoSuchFile || error.code == .fileReadNoSuchFile {
            return // Historical files are authorized by their exact built-in digest.
        }
        defer { try? handle.close() }
        let data = try handle.read(upToCount: 2049) ?? Data()
        guard data.count <= 2048, let ticket = try? JSONDecoder().decode(ReleaseSignature.self, from: data),
              ticket.signature.count == 64 else { throw UpdateError("无法读取固件发布签名") }
        let key = try Curve25519.Signing.PublicKey(rawRepresentation: releaseKey)
        guard key.isValidSignature(ticket.signature, for: ReleaseSignature.message(for: ticket.kind, sha256: sha256)) else {
            throw UpdateError("固件内容或用途与发布签名不匹配")
        }
        try validateReleaseKind(ticket.kind)
        signedKind = ticket.kind
    }

    func packetCount(for profile: Capabilities) throws -> Int {
        guard [0,1].contains(profile.protocolVersion), (1...1024).contains(profile.packetSize),
              payload.count % profile.packetSize == 0, profile.packetSize % 7 != 0 else {
            throw UpdateError("设备分包大小与此 VSB 不兼容：\(profile.packetSize)")
        }
        let count = payload.count / profile.packetSize
        guard count <= 1 << (profile.indexWidth * 7) else {
            throw UpdateError("分包序号超出协议范围")
        }
        return count
    }
}

enum DeviceReply: Equatable {
    case accepted
    case progress(Int, Int)
}

enum ProtocolFrame {
    static let prefix: [UInt8] = [0xF0,0x42,0x23,0,1,0x28]
    static let capabilities = frame(0, [])
    static let version = frame(2, [Firmware.systemBlock])

    static func frame(_ opcode: UInt8, _ content: [UInt8]) -> [UInt8] {
        prefix + [opcode] + content + [0xF7]
    }

    private static func unpack(_ message: [UInt8]) throws -> (UInt8, [UInt8]) {
        guard message.count >= 8, hasPrefix(message), message.last == 0xF7,
              message.dropFirst().dropLast().allSatisfy({ $0 < 128 }) else {
            throw UpdateError("收到格式或产品 ID 不符的设备应答")
        }
        return (message[6], Array(message[7..<(message.count - 1)]))
    }

    static func hasPrefix(_ message: [UInt8]) -> Bool { message.starts(with: prefix) }
    static func hex(_ message: [UInt8]) -> String {
        message.map { String(format: "%02X", $0) }.joined(separator: " ")
    }

    private static func u7(_ value: Int, width: Int) -> [UInt8] {
        (0..<width).reversed().map { UInt8((value >> (7 * $0)) & 127) }
    }

    static func decodeCapabilities(_ message: [UInt8]) throws -> Capabilities {
        let (opcode, content) = try unpack(message)
        guard opcode == 1, let protocolCode = content.first, protocolCode <= 1 else {
            throw UpdateError("设备未返回支持的 Korg 更新协议")
        }
        let width = protocolCode == 0 ? 2 : 4
        guard content.count >= width + 2 else { throw UpdateError("设备能力应答不完整") }
        let maximum = content[1...width].reduce(0) { ($0 << 7) | Int($1) }
        guard maximum > 0 else { throw UpdateError("设备返回的分包大小为零") }
        return Capabilities(protocolVersion: Int(protocolCode), packetSize: min(1024, maximum),
                            supportsFill: content[width + 1] & 2 != 0)
    }

    static func decodeVersion(_ message: [UInt8]) throws -> FirmwareVersion {
        let (opcode, content) = try unpack(message)
        guard opcode == 3, content.count >= 2 else { throw UpdateError("设备未返回系统块版本") }
        return FirmwareVersion(major: content[0], minor: content[1])
    }

    static func start(_ image: Firmware, using profile: Capabilities) throws -> [UInt8] {
        _ = try image.packetCount(for: profile)
        var content: [UInt8] = [0, Firmware.systemBlock]
        if profile.protocolVersion == 1 {
            content += u7(Firmware.start, width: 4)
            content += u7(image.payload.count, width: 4)
        }
        content += [image.version.major | 0x40, image.version.minor]
        if profile.protocolVersion == 1 {
            content += u7(profile.packetSize, width: 4)
        }
        return frame(4, content)
    }

    static func packet(_ payload: ArraySlice<UInt8>, index: Int, using profile: Capabilities) -> [UInt8] {
        var encoded = u7(index, width: profile.indexWidth)
        if let value = payload.first, profile.supportsFill, payload.allSatisfy({ $0 == value }) {
            return frame(8, encoded + [value >> 4, value & 0x0f])
        }
        var sum = 0
        var cursor = payload.startIndex
        while cursor < payload.endIndex {
            let end = min(cursor + 7, payload.endIndex)
            let group = payload[cursor..<end]
            let mask = group.enumerated().reduce(UInt8(0)) { accumulator, pair in
                accumulator | (((pair.element >> 7) & 1) << pair.offset)
            }
            encoded.append(mask)
            sum += Int(mask)
            for value in group {
                encoded.append(value & 127)
                sum += Int(value & 127)
            }
            cursor = end
        }
        encoded.append(UInt8(sum & 127))
        return frame(6, encoded)
    }

    static func acceptStatus(_ message: [UInt8]) throws -> DeviceReply {
        let (opcode, content) = try unpack(message)
        if opcode == 0x13, content.count >= 4 {
            return .progress(Int(content[0]) * 128 + Int(content[1]),
                             Int(content[2]) * 128 + Int(content[3]))
        }
        guard opcode == 5, let status = content.first else {
            throw UpdateError("收到非预期的写入应答：\(hex(message))")
        }
        guard status == 0 else {
            throw UpdateError(String(format: "设备拒绝更新，状态 0x%02X", status))
        }
        return .accepted
    }
}

struct SysExFramer {
    private var current: [UInt8] = []
    mutating func push<S: Sequence>(_ input: S) -> [[UInt8]] where S.Element == UInt8 {
        var result: [[UInt8]] = []
        for value in input {
            if value == 0xf0 { current = [value] }
            else if current.isEmpty || value >= 0xf8 { continue }
            else if value == 0xf7 {
                current.append(value)
                result.append(current)
                current.removeAll(keepingCapacity: true)
            } else if value >= 0x80 || current.count >= 4096 {
                current.removeAll(keepingCapacity: true)
            } else { current.append(value) }
        }
        return result
    }
}

protocol UpdateTransport {
    mutating func send(_ message: [UInt8]) throws
    mutating func receive(seconds: Double) throws -> [UInt8]
}

func inspect<T: UpdateTransport>(_ transport: inout T, image: Firmware) throws -> DeviceStatus {
    try transport.send(ProtocolFrame.capabilities)
    let capabilities = try ProtocolFrame.decodeCapabilities(transport.receive(seconds: 6))
    _ = try image.packetCount(for: capabilities)
    try transport.send(ProtocolFrame.version)
    let version = try ProtocolFrame.decodeVersion(transport.receive(seconds: 6))
    return DeviceStatus(capabilities: capabilities, version: version)
}

func validateTransferImage(_ image: Firmware, recordingTrial: Bool) throws {
    let allowed = recordingTrial ? image.isSameVersionTrial : image.sha256 == Firmware.stock106SHA
    guard allowed else {
        throw UpdateError(recordingTrial ? "试刷入口仅接受已核验的测试包" : "当前仅允许写入已核验的原厂 1.06")
    }
}

func validateTransferVersion(_ image: Firmware, device: DeviceStatus, recordingTrial: Bool,
                             stockRestore: Bool = false) throws {
    if stockRestore {
        guard !recordingTrial, image.sha256 == Firmware.stock106SHA, device.version == image.version else {
            throw UpdateError("恢复入口仅将报告 1.06 的设备恢复为核验过的原厂 1.06")
        }
        return
    }
    if recordingTrial {
        guard device.version == image.version else { throw UpdateError("此测试包要求实机报告 1.06") }
    } else if device.version >= image.version {
        throw UpdateError("设备已经是 \(device.version.text)；原厂更新流程跳过同版和降级")
    }
}

func transfer<T: UpdateTransport>(_ transport: inout T, image: Firmware, device: DeviceStatus,
                                 recordingTrial: Bool = false, stockRestore: Bool = false,
                                 progress: (Int, Int) -> Void) throws {
    try validateTransferImage(image, recordingTrial: recordingTrial)
    try validateTransferVersion(image, device: device, recordingTrial: recordingTrial, stockRestore: stockRestore)
    let profile = device.capabilities
    let count = try image.packetCount(for: profile)
    let start = try ProtocolFrame.start(image, using: profile)
    try transport.send(start)
    guard try ProtocolFrame.acceptStatus(transport.receive(seconds: 30)) == .accepted else {
        throw UpdateError("启动写入未收到设备确认")
    }
    for index in 0..<count {
        let begin = index * profile.packetSize
        try transport.send(ProtocolFrame.packet(image.payload[begin..<(begin + profile.packetSize)],
                                                 index: index, using: profile))
        let limit = ProcessInfo.processInfo.systemUptime + 180
        var accepted = false
        while !accepted {
            let remaining = limit - ProcessInfo.processInfo.systemUptime
            guard remaining > 0 else { throw UpdateError("等待第 \(index + 1) 包最终应答超时") }
            do {
                switch try ProtocolFrame.acceptStatus(transport.receive(seconds: min(remaining, 45))) {
                case .accepted: accepted = true
                case .progress: continue
                }
            } catch {
                throw UpdateError("第 \(index + 1) / \(count) 包：\(error)")
            }
        }
        progress(index + 1, count)
    }
}
