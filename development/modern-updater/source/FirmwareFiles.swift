import Foundation

struct FirmwareFiles {
    let vsb: [URL]
    let bin: [URL]

    init(in folder: URL, additional: [URL] = []) {
        let files = (try? FileManager.default.contentsOfDirectory(
            at: folder, includingPropertiesForKeys: [.isRegularFileKey], options: [.skipsHiddenFiles])) ?? []
        let available = Set((files + additional).map(\.standardizedFileURL)).filter(Self.isFile)
        func matching(_ ext: String) -> [URL] {
            available.filter { $0.pathExtension.lowercased() == ext }.sorted {
                let order = $0.lastPathComponent.localizedStandardCompare($1.lastPathComponent)
                return order == .orderedSame ? $0.path < $1.path : order == .orderedAscending
            }
        }
        vsb = matching("vsb")
        bin = matching("bin")
    }

    // Preserve compatibility with older releases that carry adjacent sidecars.
    // A self-contained release may keep its signed metadata in the app bundle.
    static func metadata(for vsb: URL, suffix: String) -> URL {
        let name = "." + vsb.lastPathComponent + suffix
        let adjacent = vsb.deletingLastPathComponent().appendingPathComponent(name)
        if isFile(adjacent) { return adjacent }
        guard let embedded = Bundle.main.resourceURL?
            .appendingPathComponent("ReleaseMetadata", isDirectory: true)
            .appendingPathComponent(name), isFile(embedded) else { return adjacent }
        return embedded
    }

    static func acceptsDrop(_ files: [URL]) -> Bool {
        let extensions = files.map { $0.pathExtension.lowercased() }
        return !files.isEmpty && Set(extensions).count == files.count &&
            extensions.allSatisfy { $0 == "vsb" || $0 == "bin" } && files.allSatisfy(isFile)
    }

    static func isFile(_ url: URL) -> Bool {
        url.isFileURL && (try? url.resolvingSymlinksInPath()
            .resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true
    }

    static func matchingDSP(for vsb: URL?, candidates: [URL]) -> URL? {
        guard let vsb else { return nil }
        if let name = DSPManifest.previewBIN(for: vsb) {
            let sameFolder = vsb.deletingLastPathComponent().appendingPathComponent(name)
            if isFile(sameFolder) { return sameFolder.standardizedFileURL }
            let named = candidates.filter { $0.lastPathComponent == name }
            return named.count == 1 ? named[0] : nil
        }
        let stem = vsb.deletingPathExtension().lastPathComponent
        let matching = candidates.filter { $0.deletingPathExtension().lastPathComponent == stem }
        return matching.count == 1 ? matching[0] : nil
    }
}
