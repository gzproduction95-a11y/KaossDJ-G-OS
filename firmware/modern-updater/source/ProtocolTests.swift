import Foundation

@main
enum ProtocolTests {
    static func main() throws {
        let path = CommandLine.arguments[1]
        let source = try Data(contentsOf: URL(fileURLWithPath: path))
        let image = try Firmware(source)
        precondition(image.payload.count == 45_056 && image.version.text == "1.06")
        var corrupt = source
        corrupt[0x120] ^= 1
        precondition((try? Firmware(corrupt)) == nil)
        corrupt = source
        corrupt[0x29] = 0
        precondition((try? Firmware(corrupt)) == nil)
        precondition((try? Firmware(source.dropLast())) == nil)
        precondition(ProtocolFrame.capabilities == [0xF0,0x42,0x23,0,1,0x28,0,0xF7])
        precondition(ProtocolFrame.version == [0xF0,0x42,0x23,0,1,0x28,2,1,0xF7])
        let p0 = try ProtocolFrame.decodeCapabilities(ProtocolFrame.frame(1, [0,4,0,0]))
        let p1 = try ProtocolFrame.decodeCapabilities(ProtocolFrame.frame(1, [1,0,0,8,0,2]))
        precondition(p0 == Capabilities(protocolVersion: 0, packetSize: 512, supportsFill: false))
        precondition(p1 == Capabilities(protocolVersion: 1, packetSize: 1024, supportsFill: true))
        precondition((try? ProtocolFrame.decodeCapabilities(ProtocolFrame.frame(1, [1,0,0,0,0,0]))) == nil)
        precondition((try? ProtocolFrame.decodeCapabilities(ProtocolFrame.frame(1, [0,4,0]))) == nil)
        precondition((try? image.packetCount(for: Capabilities(protocolVersion: 0, packetSize: 600, supportsFill: false))) == nil)
        let start0 = try ProtocolFrame.start(image, using: p0)
        precondition(start0 == [0xF0,0x42,0x23,0,1,0x28,4,0,1,0x41,6,0xF7])
        let start1 = try ProtocolFrame.start(image, using: p1)
        precondition(start1 == [0xF0,0x42,0x23,0,1,0x28,4,0,1,0,1,0x20,0,0,2,0x60,0,0x41,6,0,0,8,0,0xF7])
        let ordinary = ProtocolFrame.packet([0x80,0x01,0xfe][...], index: 130, using: p0)
        precondition(ordinary == [0xF0,0x42,0x23,0,1,0x28,6,1,2,5,0,1,0x7e,4,0xF7])
        let fill = ProtocolFrame.packet([0xff,0xff][...], index: 1, using: p1)
        precondition(fill == [0xF0,0x42,0x23,0,1,0x28,8,0,0,0,1,15,15,0xF7])
        let ack = try ProtocolFrame.acceptStatus(ProtocolFrame.frame(5, [0]))
        precondition(ack == .accepted)
        precondition((try? ProtocolFrame.acceptStatus(ProtocolFrame.frame(5, [8]))) == nil)
        precondition((try? ProtocolFrame.acceptStatus(ProtocolFrame.frame(5, []))) == nil)
        let progress = try ProtocolFrame.acceptStatus(ProtocolFrame.frame(0x13, [0,42,0,100]))
        precondition(progress == .progress(42,100))
        var framer = SysExFramer()
        precondition(framer.push([0x90,0xF0,0x42,0xF8]) == [])
        precondition(framer.push([0x23,0,1,0x28,5,0,0xF7]) == [ProtocolFrame.frame(5, [0])])

        var mock = MockTransport(replies: [
            ProtocolFrame.frame(1, [1,0,0,8,0,0]),
            ProtocolFrame.frame(3, [1,5]),
        ])
        let device = try inspect(&mock, image: image)
        precondition(mock.sent == [ProtocolFrame.capabilities, ProtocolFrame.version])
        let total = try image.packetCount(for: device.capabilities)
        mock.replies = Array(repeating: ProtocolFrame.frame(5, [0]), count: total + 1)
        mock.replies.insert(ProtocolFrame.frame(0x13, [0,50,0,100]), at: mock.replies.count - 1)
        try transfer(&mock, image: image, device: device, progress: { _,_ in })
        precondition(mock.sent.count == 2 + 1 + total)
        precondition(mock.sent.last?[6] == 6)
        verifyPackets(Array(mock.sent.dropFirst(3)), image: image, profile: device.capabilities)
        var failure = MockTransport(replies: [ProtocolFrame.frame(5, [8])])
        do { try transfer(&failure, image: image, device: device, progress: { _,_ in }); preconditionFailure() }
        catch { precondition(failure.sent.count == 1) }
        let current = DeviceStatus(capabilities: p1, version: image.version)
        var currentTransport = MockTransport(replies: [])
        do { try transfer(&currentTransport, image: image, device: current, progress: {_,_ in}); preconditionFailure() }
        catch { precondition(currentTransport.sent.isEmpty) }

        var truncated = MockTransport(replies: [ProtocolFrame.frame(5, [0])])
        do { try transfer(&truncated, image: image, device: device, progress: {_,_ in}); preconditionFailure() }
        catch { precondition(truncated.sent.count == 2) }
        print("Protocol, full-image reconstruction, version gate and error paths passed.")

        if CommandLine.arguments.count > 2 {
            let plan = try FlashPlan(file: URL(fileURLWithPath: CommandLine.arguments[2]))
            precondition(plan.recordingTrial)
            try testRecordingTrial(plan.image, stock: image)
            try testGUI(plan, stockURL: URL(fileURLWithPath: path))
            try testStockRestore(image, trial: plan.image)
        }
    }

    static func testStockRestore(_ stock: Firmware, trial: Firmware) throws {
        let profile = Capabilities(protocolVersion: 1, packetSize: 256, supportsFill: true)
        let target = DeviceStatus(capabilities: profile, version: stock.version)
        let ack = ProtocolFrame.frame(5, [0])
        var wire = MockTransport(replies: Array(repeating: ack, count: 177))
        try transfer(&wire, image: stock, device: target, stockRestore: true, progress: { _,_ in })
        precondition(wire.replies.isEmpty)
        verifyPackets(Array(wire.sent.dropFirst()), image: stock, profile: profile)
        let earlier = DeviceStatus(capabilities: profile, version: FirmwareVersion(major: 1, minor: 5))
        for (image, device, recordingTrial) in [(trial, target, false), (trial, target, true),
                                                 (stock, earlier, false)] {
            var rejected = MockTransport(replies: [])
            do {
                try transfer(&rejected, image: image, device: device, recordingTrial: recordingTrial,
                             stockRestore: true, progress: { _,_ in })
                preconditionFailure()
            } catch {
                precondition(rejected.sent.isEmpty)
            }
        }
        print("Stock 1.06 restore reconstructs all 176 packets and rejects modified or mismatched images.")
    }

    static func testGUI(_ plan: FlashPlan, stockURL: URL) throws {
        let capabilities = ProtocolFrame.frame(1, [1,0,0,2,0,2])
        let version = ProtocolFrame.frame(3, [1,6])
        let queries = [ProtocolFrame.capabilities, ProtocolFrame.version]
        var device = MockTransport(replies: [capabilities, version])
        let expected = try plan.check(&device)
        precondition(device.sent == queries)

        var changed = MockTransport(replies: [ProtocolFrame.frame(1, [1,0,0,4,0,2]), version])
        do {
            try plan.write(&changed, expected: expected, started: { preconditionFailure() },
                           progress: { _,_ in preconditionFailure() })
            preconditionFailure()
        } catch {
            precondition(changed.sent == queries)
        }

        device.sent.removeAll()
        device.replies = [capabilities, version] + Array(repeating: ProtocolFrame.frame(5, [0]), count: 177)
        var started = false
        var lastPacket = 0
        try plan.write(&device, expected: expected) {
            started = true
        } progress: { acknowledged, total in
            precondition(started && total == 176 && acknowledged == lastPacket + 1)
            lastPacket = acknowledged
        }
        precondition(lastPacket == 176 && device.replies.isEmpty)
        precondition(device.sent.prefix(2).elementsEqual(queries))
        verifyPackets(Array(device.sent.dropFirst(3)), image: plan.image, profile: expected.capabilities)

        let stock = try FlashPlan(file: stockURL)
        precondition(!stock.recordingTrial)
        var sameVersion = MockTransport(replies: [capabilities, version])
        do { _ = try stock.check(&sameVersion); preconditionFailure() }
        catch { precondition(sameVersion.sent == queries) }

        let restore = try FlashPlan(file: stockURL, stockRestore: true)
        var restoreDevice = MockTransport(replies: [capabilities, version])
        let restoreTarget = try restore.check(&restoreDevice)
        precondition(restoreDevice.sent == queries)
        restoreDevice.sent.removeAll()
        restoreDevice.replies = [capabilities, version] + Array(repeating: ProtocolFrame.frame(5, [0]), count: 177)
        try restore.write(&restoreDevice, expected: restoreTarget, started: {}, progress: { _,_ in })
        precondition(restoreDevice.sent.prefix(2).elementsEqual(queries) && restoreDevice.replies.isEmpty)
        verifyPackets(Array(restoreDevice.sent.dropFirst(3)), image: stock.image, profile: restoreTarget.capabilities)

        let temp = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: temp) }
        var alteredHeader = try Data(contentsOf: stockURL)
        alteredHeader[0x80] ^= 1
        _ = try Firmware(alteredHeader)  // Structurally valid but absent from the allowlist.
        try alteredHeader.write(to: temp)
        precondition((try? FlashPlan(file: temp)) == nil)
        precondition((try? FlashPlan(file: temp, stockRestore: true)) == nil)
        print("GUI workflow: read-only check, changed-device rejection, 176 progress events, same-version and unknown-file rejection passed.")
    }

    static func testRecordingTrial(_ image: Firmware, stock: Firmware) throws {
        let profile = Capabilities(protocolVersion: 1, packetSize: 256, supportsFill: true)
        let target = DeviceStatus(capabilities: profile, version: stock.version)
        let ack = ProtocolFrame.frame(5, [0])
        var mock = MockTransport(replies: Array(repeating: ack, count: 177))
        try transfer(&mock, image: image, device: target, recordingTrial: true, progress: { _,_ in })
        precondition(mock.replies.isEmpty)
        let start = try ProtocolFrame.start(image, using: profile)
        precondition(mock.sent.first == start)
        verifyPackets(Array(mock.sent.dropFirst()), image: image, profile: profile)

        for (rejectedImage, rejectedTarget, trial) in [
            (image, target, false),
            (stock, target, true),
            (image, DeviceStatus(capabilities: profile, version: FirmwareVersion(major: 1, minor: 5)), true),
        ] {
            var rejected = MockTransport(replies: [ack])
            do {
                try transfer(&rejected, image: rejectedImage, device: rejectedTarget,
                             recordingTrial: trial, progress: { _,_ in })
                preconditionFailure()
            } catch {
                precondition(rejected.sent.isEmpty)
            }
        }
        print("Recording trial: 176 indexed packets reconstructed exactly. Stock and trial write rules remained separate.")
    }

    static func verifyPackets(_ frames: [[UInt8]], image: Firmware, profile: Capabilities) {
        let rebuilt = frames.enumerated().flatMap { index, frame -> [UInt8] in
            let start = 7 + profile.indexWidth
            let packetIndex = frame[7..<start].reduce(0) { ($0 << 7) | Int($1) }
            precondition(packetIndex == index)
            if frame[6] == 8 {
                precondition(profile.supportsFill && frame.count == start + 3)
                return Array(repeating: (frame[start] << 4) | frame[start + 1], count: profile.packetSize)
            }
            precondition(frame[6] == 6)
            let encoded = Array(frame[start..<(frame.count - 2)])
            precondition(encoded.reduce(0, { $0 + Int($1) }) & 127 == Int(frame[frame.count - 2]))
            var result: [UInt8] = []
            for offset in stride(from: 0, to: encoded.count, by: 8) {
                let mask = encoded[offset]
                for slot in 0..<min(7, encoded.count - offset - 1) {
                    result.append(encoded[offset + 1 + slot] | ((mask >> slot) & 1) << 7)
                }
            }
            precondition(result.count == profile.packetSize)
            return result
        }
        precondition(rebuilt == image.payload)
    }
}

struct MockTransport: UpdateTransport {
    var replies: [[UInt8]]
    var sent: [[UInt8]] = []
    mutating func send(_ message: [UInt8]) throws { sent.append(message) }
    mutating func receive(seconds: Double) throws -> [UInt8] {
        if replies.isEmpty { throw UpdateError("fixture exhausted") }
        return replies.removeFirst()
    }
}
