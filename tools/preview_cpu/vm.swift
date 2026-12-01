// T59a test-owned VM only. Provisioning and no-NIC execution are separate modes.
import Foundation
import Virtualization
import Darwin

struct Specification: Decodable {
    let mode: String
    let disk: String
    let seed: String
    let nvram: String
    let memoryMiB: UInt64
    let cpus: Int
    let lifetimeSeconds: Double
    let diskCaching: String?
}

func report(_ value: [String: Any]) {
    if let data = try? JSONSerialization.data(withJSONObject: value, options: [.sortedKeys]) {
        FileHandle.standardError.write(data)
        FileHandle.standardError.write(Data([10]))
    }
}

final class Delegate: NSObject, VZVirtualMachineDelegate {
    func guestDidStop(_ virtualMachine: VZVirtualMachine) {
        report(["event": "guest_stopped"])
        exit(0)
    }
    func virtualMachine(_ virtualMachine: VZVirtualMachine, didStopWithError error: Error) {
        report(["event": "guest_error", "error": error.localizedDescription])
        exit(1)
    }
}

do {
    guard CommandLine.arguments.count == 2 else {
        throw NSError(domain: "T59", code: 1, userInfo: [NSLocalizedDescriptionKey: "one specification path required"])
    }
    let spec = try JSONDecoder().decode(Specification.self,
        from: Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1])))
    guard ["provision", "experiment"].contains(spec.mode),
          spec.memoryMiB >= 512, spec.memoryMiB <= 2048,
          spec.cpus >= 1, spec.cpus <= 2,
          ["runtime-default", "uncached-full"].contains(spec.diskCaching ?? "runtime-default"),
          spec.lifetimeSeconds.isFinite, spec.lifetimeSeconds > 0,
          spec.lifetimeSeconds <= 1800 else {
        throw NSError(domain: "T59", code: 2, userInfo: [NSLocalizedDescriptionKey: "invalid mode or resource policy"])
    }
    let config = VZVirtualMachineConfiguration()
    config.platform = VZGenericPlatformConfiguration()
    config.cpuCount = spec.cpus
    config.memorySize = spec.memoryMiB * 1024 * 1024
    let boot = VZEFIBootLoader()
    let nvramURL = URL(fileURLWithPath: spec.nvram)
    // Never overwrite a prior run's EFI state.
    boot.variableStore = try VZEFIVariableStore(creatingVariableStoreAt: nvramURL)
    config.bootLoader = boot
    let disk: VZDiskImageStorageDeviceAttachment
    if spec.diskCaching == "uncached-full" {
        disk = try VZDiskImageStorageDeviceAttachment(url: URL(fileURLWithPath: spec.disk),
            readOnly: false, cachingMode: .uncached, synchronizationMode: .full)
    } else {
        // Preserve the runtime's existing default behavior unless explicitly opted in.
        disk = try VZDiskImageStorageDeviceAttachment(url: URL(fileURLWithPath: spec.disk), readOnly: false)
    }
    let seed = try VZDiskImageStorageDeviceAttachment(url: URL(fileURLWithPath: spec.seed), readOnly: true)
    config.storageDevices = [VZVirtioBlockDeviceConfiguration(attachment: disk),
                             VZVirtioBlockDeviceConfiguration(attachment: seed)]
    config.entropyDevices = [VZVirtioEntropyDeviceConfiguration()]
    let console = VZVirtioConsoleDeviceSerialPortConfiguration()
    console.attachment = VZFileHandleSerialPortAttachment(fileHandleForReading: nil,
        fileHandleForWriting: spec.mode == "experiment" ? .standardError : .standardOutput)
    config.serialPorts = [console]
    if spec.mode == "experiment" {
        // UNVERIFIED: Debian must expose this second port as hvc1. Refuse in
        // the guest if absent; never fall back to the noisy diagnostic console.
        let channel = VZVirtioConsoleDeviceSerialPortConfiguration()
        channel.attachment = VZFileHandleSerialPortAttachment(fileHandleForReading: .standardInput,
                                                              fileHandleForWriting: .standardOutput)
        config.serialPorts.append(channel)
    }
    // No graphics/GPU device, host folder, socket proxy, audio, clipboard or USB.
    config.graphicsDevices = []
    config.directorySharingDevices = []
    config.socketDevices = []
    config.audioDevices = []
    config.keyboards = []
    config.pointingDevices = []
    config.networkDevices = []
    if spec.mode == "provision" {
        let network = VZVirtioNetworkDeviceConfiguration()
        network.macAddress = VZMACAddress(string: "02:59:00:00:00:01")!
        network.attachment = VZNATNetworkDeviceAttachment()
        config.networkDevices = [network]
    }
    try config.validate()
    report(["event": "configuration", "mode": spec.mode, "memory_bytes": config.memorySize,
            "cpus": config.cpuCount, "network_devices": config.networkDevices.count,
            "graphics_devices": config.graphicsDevices.count,
            "shared_directories": config.directorySharingDevices.count,
            "socket_devices": config.socketDevices.count, "validated": true])
    report(["event": "io_policy", "serial_ports": config.serialPorts.count,
            "protocol_port": spec.mode == "experiment" ? "hvc1" : "none",
            "disk_candidate": spec.diskCaching ?? "runtime-default",
            "disk_caching_mode": disk.cachingMode.rawValue,
            "disk_synchronization_mode": disk.synchronizationMode.rawValue,
            "memory_balloon_devices": config.memoryBalloonDevices.count])
    let vm = VZVirtualMachine(configuration: config)
    let delegate = Delegate()
    vm.delegate = delegate
    var stopping = false
    func stop(_ reason: String) {
        guard !stopping else { return }
        stopping = true
        report(["event": "host_stop", "reason": reason])
        // Forced VM Stop; does not depend on a cooperative guest shutdown.
        if vm.canStop {
            vm.stop { error in
                report(["event": "host_stopped", "error": error?.localizedDescription ?? ""])
                exit(error == nil ? 0 : 1)
            }
        } else {
            exit(1)
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) { exit(124) }
    }
    signal(SIGTERM, SIG_IGN)
    signal(SIGINT, SIG_IGN)
    let termination = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
    termination.setEventHandler { stop("SIGTERM") }
    termination.resume()
    let interrupt = DispatchSource.makeSignalSource(signal: SIGINT, queue: .main)
    interrupt.setEventHandler { stop("SIGINT") }
    interrupt.resume()
    DispatchQueue.main.asyncAfter(deadline: .now() + spec.lifetimeSeconds) { stop("lifetime_limit") }
    vm.start { result in
        switch result {
        case .success:
            report(["event": "started"])
        case .failure(let error):
            report(["event": "start_error", "error": error.localizedDescription])
            exit(1)
        }
    }
    withExtendedLifetime((vm, delegate, termination, interrupt)) { RunLoop.main.run() }
} catch {
    report(["event": "configuration_error", "error": error.localizedDescription])
    exit(1)
}
