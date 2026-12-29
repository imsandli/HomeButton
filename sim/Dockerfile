# The ESP-IDF image plus a 32-bit host toolchain: the simulator is built with -m32 so pointers and
# structs have the panel's sizes and the memory figures are comparable.
FROM espressif/idf:v5.3.2
RUN apt-get update && apt-get install -y --no-install-recommends gcc-multilib && rm -rf /var/lib/apt/lists/*
