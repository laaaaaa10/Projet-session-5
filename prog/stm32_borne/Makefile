# Compilation autonome ; adaptation et intégration : Sedrick Noiseux, 2026-12-02.
# CubeIDE reste utilisable (.cproject inclus). Aucun flash automatique.
CROSS_COMPILE ?= arm-none-eabi-
BUILD ?= build
CC = $(CROSS_COMPILE)gcc
OBJCOPY = $(CROSS_COMPILE)objcopy
SIZE = $(CROSS_COMPILE)size
CPU = -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard
INCLUDES = Core/Inc Drivers/BSP/RgbLedChain Drivers/STM32F4xx_HAL_Driver/Inc \
 Drivers/STM32F4xx_HAL_Driver/Inc/Legacy Drivers/CMSIS/Device/ST/STM32F4xx/Include \
 Drivers/CMSIS/Include USB_HOST/App USB_HOST/Target \
 Middlewares/ST/STM32_USB_Host_Library/Core/Inc \
 Middlewares/ST/STM32_USB_Host_Library/Class/CDC/Inc
CPPFLAGS = -DUSE_HAL_DRIVER -DSTM32F407xx $(addprefix -I,$(INCLUDES))
CFLAGS = $(CPU) -std=gnu11 -Os -g3 -Wall -Wextra -ffunction-sections -fdata-sections -fstack-usage
LDFLAGS = $(CPU) --specs=nano.specs --specs=nosys.specs -TSTM32F407VGTX_FLASH.ld \
 -Wl,--gc-sections,-Map=$(BUILD)/stm32_borne.map,--cref
SOURCES = $(wildcard Core/Src/*.c Drivers/BSP/RgbLedChain/*.c \
 Drivers/STM32F4xx_HAL_Driver/Src/*.c USB_HOST/App/*.c USB_HOST/Target/*.c \
 Middlewares/ST/STM32_USB_Host_Library/Core/Src/*.c \
 Middlewares/ST/STM32_USB_Host_Library/Class/CDC/Src/*.c)
OBJECTS = $(addprefix $(BUILD)/,$(SOURCES:.c=.o)) $(BUILD)/startup.o
.PHONY: all clean
all: $(BUILD)/stm32_borne.elf $(BUILD)/stm32_borne.hex $(BUILD)/stm32_borne.bin
	$(SIZE) $(BUILD)/stm32_borne.elf
$(BUILD)/stm32_borne.elf: $(OBJECTS) STM32F407VGTX_FLASH.ld
	$(CC) $(OBJECTS) $(LDFLAGS) -Wl,--start-group -lc -lm -Wl,--end-group -o $@
$(BUILD)/%.o: %.c
	@mkdir -p $(dir $@)
	$(CC) $(CPPFLAGS) $(CFLAGS) -MMD -MP -c $< -o $@
$(BUILD)/startup.o: Core/Startup/startup_stm32f407vgtx.s
	@mkdir -p $(dir $@)
	$(CC) $(CPU) -c $< -o $@
$(BUILD)/%.hex: $(BUILD)/%.elf
	$(OBJCOPY) -O ihex $< $@
$(BUILD)/%.bin: $(BUILD)/%.elf
	$(OBJCOPY) -O binary $< $@
clean:
	rm -rf $(BUILD)
-include $(OBJECTS:.o=.d)
