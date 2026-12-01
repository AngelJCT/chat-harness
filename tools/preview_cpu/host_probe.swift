// T59a capability inspection only. This executable never starts a VM or browser.
import Foundation
import Virtualization

#if arch(arm64)
let architecture = "arm64"
#else
let architecture = "unsupported"
#endif

let record: [String: Any] = [
    "schema": 1,
    "kind": "t59a_host_capability",
    "architecture": architecture,
    "os": ProcessInfo.processInfo.operatingSystemVersionString,
    "virtualization_supported": VZVirtualMachine.isSupported,
    "physical_memory_bytes": ProcessInfo.processInfo.physicalMemory,
    "logical_cpu_count": ProcessInfo.processInfo.processorCount,
    "vm_minimum_memory_bytes": VZVirtualMachineConfiguration.minimumAllowedMemorySize,
    "vm_maximum_memory_bytes": VZVirtualMachineConfiguration.maximumAllowedMemorySize,
    "vm_minimum_cpu_count": VZVirtualMachineConfiguration.minimumAllowedCPUCount,
    "vm_maximum_cpu_count": VZVirtualMachineConfiguration.maximumAllowedCPUCount,
    "vm_started": false
]
let data = try JSONSerialization.data(withJSONObject: record, options: [.sortedKeys])
FileHandle.standardOutput.write(data)
FileHandle.standardOutput.write(Data([10]))
