import Foundation

struct FlashPlan {
    let image: Firmware
    let recordingTrial: Bool
    let stockRestore: Bool

    init(file: URL, stockRestore: Bool = false) throws {
        image = try Firmware(contentsOf: file)
        recordingTrial = image.isSameVersionTrial
        self.stockRestore = stockRestore
        if stockRestore {
            try validateTransferImage(image, recordingTrial: false)
        }
        guard recordingTrial || image.sha256 == Firmware.stock106SHA else {
            throw UpdateError("缺少这个固件的发布签名。请从交付目录中选择 VSB。")
        }
    }

    func check<T: UpdateTransport>(_ transport: inout T) throws -> DeviceStatus {
        let device = try inspect(&transport, image: image)
        try validateTransferVersion(image, device: device, recordingTrial: recordingTrial, stockRestore: stockRestore)
        return device
    }

    func write<T: UpdateTransport>(_ transport: inout T, expected: DeviceStatus,
                                   started: () -> Void, progress: (Int, Int) -> Void) throws {
        let actual = try check(&transport)
        guard actual == expected else {
            throw UpdateError("设备应答在确认期间改变，请重新检查。")
        }
        started()
        try transfer(&transport, image: image, device: actual, recordingTrial: recordingTrial,
                     stockRestore: stockRestore, progress: progress)
    }
}
