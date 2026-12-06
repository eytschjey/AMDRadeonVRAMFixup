//
//  kern_start.cpp
//  AMDRadeonVRAMFixup
//

#include <Headers/plugin_start.hpp>
#include <Headers/kern_api.hpp>
#include <Headers/kern_patcher.hpp>
#include <Headers/kern_util.hpp>

static const char *bootargOff[] {
	"-amdvramfixoff"
};

static const char *bootargDebug[] {
	"-amdvramfixdbg"
};

static const char *bootargBeta[] {
	"-amdvramfixbeta"
};

static const char *pathRadeonX4000[] {
	"/System/Library/Extensions/AMDRadeonX4000.kext/Contents/MacOS/AMDRadeonX4000"
};

static KernelPatcher::KextInfo kextRadeonX4000 {
	"com.apple.kext.AMDRadeonX4000",
	pathRadeonX4000,
	arrsize(pathRadeonX4000),
	{},
	{},
	KernelPatcher::KextInfo::Unloaded
};

static void processKext(void *, KernelPatcher &patcher, size_t index, mach_vm_address_t address, size_t size) {
	if (kextRadeonX4000.loadIndex != index) {
		return;
	}

	// In AMDRadeonX4000_AMDGraphicsAccelerator::populateAccelConfig(IOAccelConfig *):
	//   orl  $0x30804200, %ecx   (81 C9 00 42 80 30)
	//   movl %ecx, 0x8(%rbx)     (89 4B 08)
	// Clearing bits 0x30000000 (0x10/0x20 at IOGraphicsAccelerator2+0xc93) disables
	// reusable VidMemory in IOAccelOrphanedVidMemoryPool, which otherwise grows unbounded
	// and causes contiguous VRAM allocation failures on 4 GB Polaris GPUs under Tahoe.
	static const uint8_t find[]    { 0x81, 0xC9, 0x00, 0x42, 0x80, 0x30, 0x89, 0x4B, 0x08 };
	static const uint8_t replace[] { 0x81, 0xC9, 0x00, 0x42, 0x80, 0x00, 0x89, 0x4B, 0x08 };

	KernelPatcher::LookupPatch patch {
		&kextRadeonX4000,
		find,
		replace,
		sizeof(find),
		1
	};

	auto fnAddr = patcher.solveSymbol(
		index,
		"__ZN37AMDRadeonX4000_AMDGraphicsAccelerator19populateAccelConfigEP13IOAccelConfig",
		address,
		size
	);

	if (fnAddr != 0) {
		patcher.applyLookupPatch(&patch, reinterpret_cast<uint8_t *>(fnAddr), 0x400);
		if (patcher.getError() == KernelPatcher::Error::NoError) {
			DBGLOG("vram", "disabled reusable VidMemory pool in AMDRadeonX4000::populateAccelConfig");
			return;
		}
		DBGLOG("vram", "scoped populateAccelConfig patch failed (%d), falling back to full kext scan", patcher.getError());
		patcher.clearError();
	} else {
		DBGLOG("vram", "failed to resolve populateAccelConfig symbol (%d), falling back to full kext scan", patcher.getError());
		patcher.clearError();
	}

	patcher.applyLookupPatch(&patch);
	if (patcher.getError() == KernelPatcher::Error::NoError) {
		DBGLOG("vram", "disabled reusable VidMemory pool in AMDRadeonX4000 via kext scan");
	} else {
		SYSLOG("vram", "failed to patch AMDRadeonX4000 populateAccelConfig (%d)", patcher.getError());
		patcher.clearError();
	}
}

static void pluginStart() {
	DBGLOG("vram", "AMDRadeonVRAMFixup starting on Darwin %d.%d", getKernelVersion(), getKernelMinorVersion());
	lilu.onKextLoadForce(&kextRadeonX4000, 1, processKext, nullptr);
}

PluginConfiguration ADDPR(config) {
	xStringify(PRODUCT_NAME),
	parseModuleVersion(xStringify(MODULE_VERSION)),
	LiluAPI::AllowNormal,
	bootargOff,
	arrsize(bootargOff),
	bootargDebug,
	arrsize(bootargDebug),
	bootargBeta,
	arrsize(bootargBeta),
	KernelVersion::Tahoe,
	KernelVersion::Tahoe,
	pluginStart
};
