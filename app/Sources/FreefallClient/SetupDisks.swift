import FreefallCore
import Foundation

/// "Eject all setup files" (personal build): closes the disks that opened setup files (.dmg)
/// leave on the desktop. Only disk images with an app or an installer on them: never a USB
/// drive, nor an image with the user's own files. A disk in use stays, it is never forced.
/// The .dmg files themselves stay where they are. Returns an error or nil.
struct SetupDisks {
    var images: () -> Data? = { output("/usr/bin/hdiutil", ["info", "-plist"]) }
    var eject: (String) -> Bool = { AppInstaller.tool("/usr/bin/hdiutil", ["detach", $0]) }

    func run(_ name: String?) -> String? {
        let open = OpenImage.list(images() ?? Data()).filter(isSetup)
        guard let name else {
            if open.isEmpty { return "no_disks" }
            return open.filter { !eject($0.mount) }.isEmpty ? nil : "disk_in_use"
        }
        let disks = open.map { SetupFile(path: $0.mount, date: .distantPast, kind: .volume) }
        guard let disk = SetupFile.choose(name, from: disks) else { return "no_disk" }
        return eject(disk.path) ? nil : "disk_in_use"
    }

    private func isSetup(_ image: OpenImage) -> Bool {
        let fm = FileManager.default, names = (try? fm.contentsOfDirectory(atPath: image.mount)) ?? []
        guard !image.writable || (try? fm.destinationOfSymbolicLink(atPath: image.mount + "/Applications")) != nil else { return false }
        return names.contains { ["app", "pkg", "mpkg"].contains(($0 as NSString).pathExtension.lowercased()) }
    }

    private static func output(_ path: String, _ args: [String]) -> Data? {
        let p = Process(), out = Pipe()
        p.executableURL = URL(fileURLWithPath: path)
        p.arguments = args
        p.standardOutput = out
        p.standardError = FileHandle.nullDevice
        guard (try? p.run()) != nil else { return nil }
        let data = out.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        return p.terminationStatus == 0 ? data : nil
    }
}
