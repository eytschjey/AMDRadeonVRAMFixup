PRODUCT_NAME   := AMDRadeonVRAMFixup
MODULE_VERSION := 1.0.0

SDK_15_4 := /Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk
SDK_DEF  := /Library/Developer/CommandLineTools/SDKs/MacOSX.sdk
SDK      := $(if $(wildcard $(SDK_15_4)),$(SDK_15_4),$(SDK_DEF))

LILU_VERSION ?= 1.7.2
LILU_URL     := https://github.com/acidanthera/Lilu/releases/download/$(LILU_VERSION)/Lilu-$(LILU_VERSION)-DEBUG.zip
BUILD_DIR    := build
DIST_DIR     ?= dist

LILU_ZIP     ?= $(BUILD_DIR)/Lilu-$(LILU_VERSION)-DEBUG.zip
LILU_SDK     := $(BUILD_DIR)/lilu_sdk
LILU_RES     := $(LILU_SDK)/Lilu.kext/Contents/Resources
PLUGIN_SRC   := $(LILU_RES)/Library/plugin_start.cpp

CC  := clang
CXX := clang++

COMMON_FLAGS := -arch x86_64 -mmacosx-version-min=11.0 -isysroot $(SDK) -mkernel \
	-fno-builtin -fno-common -fvisibility=hidden \
	-DKERNEL -DKERNEL_PRIVATE -DDRIVER_PRIVATE -DAPPLE -DNeXT -D__ACIDANTHERA_MAC_SDK \
	-DPRODUCT_NAME=$(PRODUCT_NAME) -DMODULE_VERSION=$(MODULE_VERSION) \
	-I$(SDK)/System/Library/Frameworks/Kernel.framework/Headers \
	-I$(SDK)/System/Library/Frameworks/Kernel.framework/PrivateHeaders \
	-I$(LILU_RES)

CFLAGS   := $(COMMON_FLAGS)
CXXFLAGS := $(COMMON_FLAGS) -fapple-kext -std=c++14 -fno-rtti -fno-exceptions -fno-use-cxa-atexit
LDFLAGS  := -arch x86_64 -mmacosx-version-min=11.0 -isysroot $(SDK) -mkernel -Xlinker -kext -nostdlib -lkmodc++ -lkmod

RELEASE_OPT := -Os -DNDEBUG
DEBUG_OPT   := -O0 -g -DDEBUG=1

RELEASE_ZIP := $(DIST_DIR)/$(PRODUCT_NAME)-v$(MODULE_VERSION)-RELEASE.zip
DEBUG_ZIP   := $(DIST_DIR)/$(PRODUCT_NAME)-v$(MODULE_VERSION)-DEBUG.zip

.PHONY: all release debug clean RELEASE DEBUG

all: RELEASE DEBUG
release: RELEASE
debug: DEBUG

$(BUILD_DIR)/Lilu-$(LILU_VERSION)-DEBUG.zip:
	@mkdir -p $(BUILD_DIR)
	curl -fSL -o $@ $(LILU_URL)

$(PLUGIN_SRC): $(LILU_ZIP)
	@mkdir -p $(LILU_SDK)
	unzip -q -o $(LILU_ZIP) "Lilu.kext/Contents/Resources/Headers/*" "Lilu.kext/Contents/Resources/Library/plugin_start.cpp" -d $(LILU_SDK)
	@touch $(PLUGIN_SRC)

define build_variant
$(1): $(BUILD_DIR)/$(1)/$(PRODUCT_NAME).kext/Contents/MacOS/$(PRODUCT_NAME) $(2)

$(BUILD_DIR)/$(1)/kern_start.o: kern_start.cpp $(PLUGIN_SRC)
	@mkdir -p $(BUILD_DIR)/$(1)
	$(CXX) $(CXXFLAGS) $(3) -c kern_start.cpp -o $$@

$(BUILD_DIR)/$(1)/plugin_start.o: $(PLUGIN_SRC)
	@mkdir -p $(BUILD_DIR)/$(1)
	$(CXX) $(CXXFLAGS) $(3) -c $(PLUGIN_SRC) -o $$@

$(BUILD_DIR)/$(1)/kmod_info.o: kmod_info.c
	@mkdir -p $(BUILD_DIR)/$(1)
	$(CC) $(CFLAGS) $(3) -c kmod_info.c -o $$@

$(BUILD_DIR)/$(1)/$(PRODUCT_NAME).kext/Contents/MacOS/$(PRODUCT_NAME): $(BUILD_DIR)/$(1)/kern_start.o $(BUILD_DIR)/$(1)/plugin_start.o $(BUILD_DIR)/$(1)/kmod_info.o Info.plist
	@mkdir -p $(BUILD_DIR)/$(1)/$(PRODUCT_NAME).kext/Contents/MacOS
	$(CXX) $(LDFLAGS) $(BUILD_DIR)/$(1)/kern_start.o $(BUILD_DIR)/$(1)/plugin_start.o $(BUILD_DIR)/$(1)/kmod_info.o -o $$@
	$(if $(4),strip -x $$@,)
	cp Info.plist $(BUILD_DIR)/$(1)/$(PRODUCT_NAME).kext/Contents/Info.plist
	chmod 755 $$@

$(2): $(BUILD_DIR)/$(1)/$(PRODUCT_NAME).kext/Contents/MacOS/$(PRODUCT_NAME)
	@mkdir -p $(DIST_DIR)
	@rm -f $(2)
	(cd $(BUILD_DIR)/$(1) && zip -r -X - $(PRODUCT_NAME).kext) > $(2)
endef

$(eval $(call build_variant,RELEASE,$(RELEASE_ZIP),$(RELEASE_OPT),1))
$(eval $(call build_variant,DEBUG,$(DEBUG_ZIP),$(DEBUG_OPT),))

clean:
	rm -rf $(BUILD_DIR) $(DIST_DIR)
