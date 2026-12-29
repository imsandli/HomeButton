#!/bin/sh
# Builds the simulator inside the image from sim/Dockerfile (ESP-IDF image with a 32-bit gcc).
# Run via tools/simulate.py. 32-bit by default so memory figures match the panel; SIM_BITS=64 otherwise.
# Uses the same LVGL sources and the same sdkconfig as the V1 firmware build.
set -e
FW=/project/firmware
OUT=/project/sim/build
# a different word size needs a full rebuild
[ "$(cat $OUT/bits 2>/dev/null)" = "${SIM_BITS:-32}" ] || rm -rf $OUT/obj $OUT/sim
mkdir -p $OUT/obj
echo "${SIM_BITS:-32}" > $OUT/bits
cp $FW/build_v1/config/sdkconfig.h $OUT/sdkconfig.h
[ -n "$SIM_LV_MEM" ] && sed -i "s/^#define CONFIG_LV_MEM_SIZE .*/#define CONFIG_LV_MEM_SIZE $SIM_LV_MEM/" $OUT/sdkconfig.h
CF="-O1 -g -w -m${SIM_BITS:-32} -DESP_PLATFORM -DLV_CONF_INCLUDE_SIMPLE -D_GNU_SOURCE \
 -DOB_HAVE_FONT_7SEGMENT_24 -DOB_HAVE_FONT_7SEGMENT_64 -DOB_HAVE_FONT_MONTSERRAT_14 -DOB_HAVE_FONT_MONTSERRAT_16 \
 -DOB_HAVE_FONT_MONTSERRAT_18 -DOB_HAVE_FONT_MONTSERRAT_24 -DOB_HAVE_FONT_MONTSERRAT_28 \
 -I$OUT -I/project/sim/shim -I$FW/main/include -I$FW/main -I$IDF_PATH/components/json/cJSON \
 -I$FW/managed_components/lvgl__lvgl -I$FW/managed_components/lvgl__lvgl/src \
 -I$FW/components/hw/display_spi/include -I$FW/components/hw/i2c_mcp23008/include \
 -I$FW/components/hw/serial_provision/include -I$FW/components/hw/ws2812/include -I$FW/components/hw/sts35/include"
SRCS="$(find $FW/managed_components/lvgl__lvgl/src -name '*.c') $IDF_PATH/components/json/cJSON/cJSON.c \
 $FW/main/ob_ui.c $FW/main/ob_config.c $FW/main/ob_storage.c $FW/main/ob_fonts.c $(ls $FW/main/fonts/*.c) \
 /project/sim/shim.c /project/sim/main.c"
printf 'CF=%s\n' "$CF" > $OUT/Makefile
i=0; objs=""
for s in $SRCS; do
  i=$((i+1)); o=obj/$i.o; objs="$objs $o"
  printf '%s: %s\n\t@gcc $(CF) -c $< -o $@\n' "$o" "$s" >> $OUT/Makefile
done
printf 'sim: %s\n\t@gcc -m%s -o $@ $^ -lpthread -lm\n' "$objs" "${SIM_BITS:-32}" >> $OUT/Makefile
cd $OUT && make -s -j12 sim 2>&1 | grep -E "error|undefined|Error" | head -40
ls -la $OUT/sim
