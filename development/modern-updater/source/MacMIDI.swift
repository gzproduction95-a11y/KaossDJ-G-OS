import CoreMIDI
import Foundation

private func midiCheck(_ status: OSStatus, _ operation: String) throws {
    guard status == noErr else { throw UpdateError("\(operation)失败（CoreMIDI \(status)）") }
}

private func midiName(_ object: MIDIObjectRef) -> String {
    var name: Unmanaged<CFString>?
    guard MIDIObjectGetStringProperty(object, kMIDIPropertyName, &name) == noErr,
          let name else { return "" }
    return name.takeRetainedValue() as String
}

struct MIDIPair: Equatable {
    let device: MIDIDeviceRef
    let source: MIDIEndpointRef
    let destination: MIDIEndpointRef
    var label: String { "\(midiName(device)) / \(midiName(source)) → \(midiName(destination))" }

    static func find() throws -> MIDIPair {
        var pairs: [MIDIPair] = []
        for deviceIndex in 0..<MIDIGetNumberOfDevices() {
            let device = MIDIGetDevice(deviceIndex)
            var offline: Int32 = 0
            if MIDIObjectGetIntegerProperty(device, kMIDIPropertyOffline, &offline) == noErr, offline != 0 { continue }
            for entityIndex in 0..<MIDIDeviceGetNumberOfEntities(device) {
                let entity = MIDIDeviceGetEntity(device, entityIndex)
                guard MIDIEntityGetNumberOfSources(entity) == 1,
                      MIDIEntityGetNumberOfDestinations(entity) == 1 else { continue }
                let source = MIDIEntityGetSource(entity, 0)
                let destination = MIDIEntityGetDestination(entity, 0)
                let names = [device, entity, source, destination].map(midiName).joined(separator: " ")
                let normalized = String(names.uppercased().filter { $0.isLetter || $0.isNumber })
                if normalized.contains("KAOSSDJ") {
                    pairs.append(MIDIPair(device: device, source: source, destination: destination))
                }
            }
        }
        guard pairs.count == 1, let selected = pairs.first else {
            if pairs.isEmpty {
                throw UpdateError("未找到唯一配对的 KAOSS DJ MIDI 端口。请先按 A + B + 中央 Touch Pad Mode 插入 USB，再重新检查。")
            }
            throw UpdateError("找到多个 KAOSS DJ MIDI 端口，未发送数据。\n" +
                              pairs.map(\.label).joined(separator: "\n"))
        }
        return selected
    }

    static func list() {
        print("CoreMIDI 输入：")
        for i in 0..<MIDIGetNumberOfSources() { print("  \(midiName(MIDIGetSource(i)))") }
        print("CoreMIDI 输出：")
        for i in 0..<MIDIGetNumberOfDestinations() { print("  \(midiName(MIDIGetDestination(i)))") }
    }
}

private final class Inbox {
    private let cv = NSCondition()
    private var framer = SysExFramer()
    private var queue: [[UInt8]] = []

    func input(_ bytes: UnsafeBufferPointer<UInt8>) {
        cv.lock()
        for frame in framer.push(bytes) where ProtocolFrame.hasPrefix(frame) {
            if queue.count < 64 { queue.append(frame) }
        }
        cv.signal()
        cv.unlock()
    }

    func receive(seconds: Double) throws -> [UInt8] {
        let until = Date().addingTimeInterval(seconds)
        cv.lock()
        defer { cv.unlock() }
        while queue.isEmpty {
            if !cv.wait(until: until), queue.isEmpty {
                throw UpdateError("等待 KAOSS DJ 应答超时")
            }
        }
        return queue.removeFirst()
    }
}

private final class PendingSend {
    let buffer: UnsafeMutablePointer<UInt8>
    let done = DispatchSemaphore(value: 0)
    var sentAll = false

    init(_ bytes: [UInt8]) {
        buffer = .allocate(capacity: bytes.count)
        bytes.withUnsafeBufferPointer { data in
            buffer.initialize(from: data.baseAddress!, count: data.count)
        }
    }
    deinit { buffer.deallocate() }
}

private let completeSysEx: MIDICompletionProc = { request in
    guard let context = request.pointee.completionRefCon else { return }
    let sent = Unmanaged<PendingSend>.fromOpaque(context).takeRetainedValue()
    sent.sentAll = request.pointee.bytesToSend == 0
    request.deinitialize(count: 1)
    request.deallocate()
    sent.done.signal()
}

final class MacMIDI: UpdateTransport {
    private var client: MIDIClientRef = 0
    private var inputPort: MIDIPortRef = 0
    private let pair: MIDIPair
    private let inbox = Inbox()

    init(pair: MIDIPair) throws {
        self.pair = pair
        try midiCheck(MIDIClientCreate("KAOSS DJ Update Tool" as CFString, nil, nil, &client), "创建 MIDI 客户端")
        do {
            let inbox = self.inbox
            try midiCheck(MIDIInputPortCreateWithBlock(client, "KAOSS DJ Replies" as CFString, &inputPort) { list, _ in
                let listOffset = MemoryLayout<MIDIPacketList>.offset(of: \MIDIPacketList.packet)!
                let dataOffset = MemoryLayout<MIDIPacket>.offset(of: \MIDIPacket.data)!
                var packet = UnsafeRawPointer(list).advanced(by: listOffset).assumingMemoryBound(to: MIDIPacket.self)
                for _ in 0..<list.pointee.numPackets {
                    let begin = UnsafeRawPointer(packet).advanced(by: dataOffset).assumingMemoryBound(to: UInt8.self)
                    inbox.input(UnsafeBufferPointer(start: begin, count: Int(packet.pointee.length)))
                    packet = UnsafePointer(MIDIPacketNext(packet))
                }
            }, "创建 MIDI 输入")
            try midiCheck(MIDIPortConnectSource(inputPort, pair.source, nil), "连接 KAOSS DJ 输入")
        } catch {
            cleanup()
            throw error
        }
    }

    private func cleanup() {
        if inputPort != 0 { MIDIPortDispose(inputPort); inputPort = 0 }
        if client != 0 { MIDIClientDispose(client); client = 0 }
    }

    deinit { cleanup() }

    func send(_ message: [UInt8]) throws {
        let transfer = PendingSend(message)
        let context = Unmanaged.passRetained(transfer)
        let request = UnsafeMutablePointer<MIDISysexSendRequest>.allocate(capacity: 1)
        request.initialize(to: MIDISysexSendRequest(
            destination: pair.destination,
            data: UnsafePointer(transfer.buffer),
            bytesToSend: UInt32(message.count),
            complete: false,
            reserved: (0, 0, 0),
            completionProc: completeSysEx,
            completionRefCon: context.toOpaque()
        ))
        let status = MIDISendSysex(request)
        if status != noErr {
            context.release()
            request.deinitialize(count: 1)
            request.deallocate()
            try midiCheck(status, "发送 SysEx")
        }
        // CoreMIDI owns the request until callback, including after a timeout.
        guard transfer.done.wait(timeout: .now() + 10) == .success, transfer.sentAll else {
            throw UpdateError("SysEx 未完成发送")
        }
    }

    func receive(seconds: Double) throws -> [UInt8] {
        let message = try inbox.receive(seconds: seconds)
        if message.count <= 128 {
            print("  收到 " + ProtocolFrame.hex(message))
            fflush(stdout)
        }
        return message
    }
}
