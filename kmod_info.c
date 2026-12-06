//
//  kmod_info.c
//  AMDRadeonVRAMFixup
//

#include <mach/mach_types.h>
#include <mach/kmod.h>

extern kern_return_t _start(kmod_info_t *ki, void *data);
extern kern_return_t _stop(kmod_info_t *ki, void *data);
extern kern_return_t AMDRadeonVRAMFixup_kern_start(kmod_info_t *ki, void *data);
extern kern_return_t AMDRadeonVRAMFixup_kern_stop(kmod_info_t *ki, void *data);

__attribute__((visibility("default"))) KMOD_EXPLICIT_DECL(com.eytschjey.AMDRadeonVRAMFixup, "1.0.0", _start, _stop)
__attribute__((visibility("default"))) kmod_start_func_t *_realmain = AMDRadeonVRAMFixup_kern_start;
__attribute__((visibility("default"))) kmod_stop_func_t *_antimain = AMDRadeonVRAMFixup_kern_stop;
__attribute__((visibility("default"))) int _kext_apple_cc = __APPLE_CC__;
