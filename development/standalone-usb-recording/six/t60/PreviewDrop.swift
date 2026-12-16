import AppKit

// Private drag pasteboard. Does not access Finder, the user's clipboard or USB.
final class FixtureDrag: NSObject, NSDraggingInfo {
    let draggingPasteboard = NSPasteboard.withUniqueName()
    let draggingSourceOperationMask: NSDragOperation = [.copy,.move]
    var draggingDestinationWindow: NSWindow?
    var draggingLocation = NSPoint(x:600,y:400)
    var draggedImageLocation = NSPoint.zero
    var draggedImage: NSImage? { nil }
    var draggingSource: Any? { nil }
    var draggingSequenceNumber = 1
    var draggingFormation: NSDraggingFormation = .default
    var animatesToDestination = false
    var numberOfValidItemsForDrop = 0
    var springLoadingHighlight: NSSpringLoadingHighlight { .none }
    func resetSpringLoading() {}
    func slideDraggedImage(to screenPoint: NSPoint) {}
    override func namesOfPromisedFilesDropped(atDestination dropDestination: URL) -> [String]? { nil }
    func enumerateDraggingItems(options enumOpts: NSDraggingItemEnumerationOptions = [], for view: NSView?, classes classArray: [AnyClass], searchOptions: [NSPasteboard.ReadingOptionKey: Any] = [:], using block: @escaping (NSDraggingItem, Int, UnsafeMutablePointer<ObjCBool>) -> Void) {}
}
extension UpdaterGUI {
    func runPreview(_ view: NSView) {
        let folder=URL(fileURLWithPath: CommandLine.arguments[1],isDirectory:true).standardizedFileURL
        let vsb=folder.appendingPathComponent("KaossDJ-G_OS203.vsb")
        let bin=folder.appendingPathComponent("KaossDJ-G_DS203.bin")
        let invalid=folder.appendingPathComponent("Installation.md")
        let hasPair=CommandLine.arguments[2]=="adjacent"
        precondition(Bundle.main.bundleIdentifier=="local.kaossdj.droptest203" && !live.active && !busy)
        precondition(view.registeredDraggedTypes.contains(.fileURL))
        func check(_ label: String) {
            precondition(section == .update && selectedVSB==vsb && selectedBIN==bin && needsDSP && !busy && !live.active,label)
            precondition(selection?.file==vsb && !stockRestore)
            print("PASS",label,vsb.lastPathComponent,bin.lastPathComponent)
        }
        func drop(_ urls:[URL], accepted:Bool=true) {
            let info=FixtureDrag()
            defer {info.draggingPasteboard.releaseGlobally()}
            info.draggingDestinationWindow=view.window
            precondition(info.draggingPasteboard.writeObjects(urls.map{$0 as NSURL}))
            let action=view.draggingEntered(info)
            precondition(action == (accepted ? .copy : []) && hovering==accepted)
            precondition(view.performDragOperation(info)==accepted)
            precondition(!hovering)
        }
        func clear() {
            selectFirmware(nil)
            selectDSP(nil)
            navigate(.monitor)
            precondition(selectedVSB==nil && selectedBIN==nil)
        }
        if hasPair {
            check("automatic startup pair")
        } else {
            precondition(selectedVSB==nil && selectedBIN==nil && section == .monitor)
            print("PASS empty start")
        }
        clear(); drop([vsb,bin]); check("VSB + BIN together")
        clear(); drop([bin,vsb]); check("BIN + VSB together")
        clear(); drop([vsb]); check("VSB alone, matched sibling DSP")
        clear(); drop([vsb]); drop([bin]); check("VSB then BIN")
        clear(); drop([bin]); precondition(selectedBIN==bin && selectedVSB==nil)
        drop([vsb]); check("BIN then VSB")
        drop([invalid],accepted:false)
        busy=true; drop([vsb,bin],accepted:false); busy=false
        live.active=true; drop([vsb,bin],accepted:false); live.active=false
        check("invalid, busy and monitoring drops blocked")
        print("PASS AppKit file URL callbacks",hasPair ? "adjacent" : "external")
        exit(0)
    }
}
